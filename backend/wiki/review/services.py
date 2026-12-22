"""F10 서비스: 버전 되돌리기, Proposal 수락·거절, 모닝 브리핑."""

from collections import defaultdict

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404

from collector.exceptions import SourceArchivedError
from collector.models import SourceChunk, SourceDocument
from wiki.compaction import (
    collected_versions,
    evidence_gone,
    remove_orphan_pages,
    version_before_hiding,
)
from wiki.errors import ProposalNotPending, VersionConflict, WikiJobInProgress
from wiki.jobs import SOURCE_LOCK, WIKI_WRITE_JOB_TYPES, has_active_job
from wiki.locks import advisory_xact_lock
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiVersion
from wiki.proposals import CompactionCandidate, SentencePatchCandidate, parse_candidate
from wiki.sentences import (
    append_sentence,
    build_sentences,
    next_marker_no,
    remove_sentence,
    replace_sentence,
)
from wiki.versions import create_version, current_version

STALE_PROPOSAL = "제안의 기준 버전이 최신 위키 버전과 달라 수락할 수 없습니다."


def _ro(n: int) -> str:
    """숫자 뒤 조사. 끝자리 0·3·6(영·삼·육)만 받침이 있어 '으로'(일·칠·팔은 ㄹ이라 '로')."""
    return "으로" if n % 10 in (0, 3, 6) else "로"


def rollback(page_id, version_no: int) -> WikiPage:
    """대상 버전의 내용을 복사한 새 버전을 만든다. 과거 버전은 그대로 둔다 (AGENTS.md §7.2).

    `user_edited`는 대상 버전이 사용자 작성이거나 사용자가 고친 문장을 가지면 true다.
    제목은 대상 버전 당시 제목(`_title_at`)으로 되돌린다.
    """
    with transaction.atomic():
        advisory_xact_lock(SOURCE_LOCK)
        page = get_object_or_404(WikiPage.objects.select_for_update(), pk=page_id)
        target = get_object_or_404(WikiVersion, wiki_page=page, version_no=version_no)
        if WikiCitation.objects.filter(
            wiki_version=target, source_chunk__source_version__document__archived_at__isnull=False
        ).exists():
            # 되돌리면 삭제한 원문의 문장과 인용이 현재 버전으로 돌아온다
            raise SourceArchivedError("삭제한 원문을 인용한 버전으로는 되돌릴 수 없습니다.")
        page.user_edited = target.author_type == WikiVersion.AuthorType.USER or any(
            s.get("user_edited") for s in target.sentences_json
        )
        page.title = _title_at(page, target)
        create_version(
            page,
            schema_id=target.schema_id,
            body_md=target.body_md,
            sentences=target.sentences_json,
            citations=[
                (c.sentence_id, str(c.source_chunk_id), c.quote_text)
                for c in WikiCitation.objects.filter(wiki_version=target)
            ],
            # 숨김 버전으로 되돌린 것은 사용자가 정한 것이라 고아 정리 대화상자에서 다시 묻지 않는다
            metadata={
                k: v for k, v in (target.metadata_json or {}).items() if k != "dreaming_orphan"
            },
            change_summary=f"버전 {version_no}{_ro(version_no)} 되돌리기",
            author_type=WikiVersion.AuthorType.ROLLBACK,
            # 사용자가 요청한 되돌리기는 내용이 같아도 이력과 재색인을 남긴다
            skip_unchanged=False,
        )
    return page


def _title_at(page: WikiPage, version: WikiVersion) -> str:
    """버전 당시 제목. `metadata_json["title"]`을 남기기 전 버전은 그 뒤 처음 수락한 Compaction
    제안의 `before_title`이다. 제목은 Compaction 수락(과 롤백)으로만 바뀌고, 그 제안은 기준 버전
    (= 수락 직전 버전)일 때의 제목을 남긴다. 그런 제안이 없으면 그 뒤로 제목이 바뀐 적이 없다.
    """
    title = (version.metadata_json or {}).get("title")
    if title:
        return title
    accepted = Proposal.objects.filter(
        wiki_page=page,
        reason=Proposal.Reason.COMPACTION,
        status=Proposal.Status.ACCEPTED,
        base_version__version_no__gte=version.version_no,
    ).order_by("base_version__version_no")
    for candidate in accepted.values_list("candidate_json", flat=True):
        if candidate.get("before_title"):
            return candidate["before_title"]
    return page.title


def _citing(proposals, chunk_ids: set[str], source_version_ids: set[str]) -> list:
    """`candidate_json`에는 원문 FK가 없어, 제안의 인용 청크와 출처 원문 버전을 읽어 가며 고른다."""
    found = []
    for proposal in proposals:
        candidate = proposal.candidate_json
        cited = {str(c["source_chunk_id"]) for c in candidate.get("citations") or []}
        if cited & chunk_ids or candidate.get("source_version_id") in source_version_ids:
            found.append(proposal.pk)
    return found


def reject_proposals_citing(chunk_ids: set[str], source_version_ids: set[str]) -> int:
    """삭제하는 원문에서 나온 대기 제안을 거절로 닫는다. 수락되면 그 원문을 다시 인용하게 된다."""
    pending = Proposal.objects.select_for_update().filter(status=Proposal.Status.PENDING)
    stale = _citing(pending, chunk_ids, source_version_ids)
    return Proposal.objects.filter(pk__in=stale).update(status=Proposal.Status.REJECTED)


def delete_proposals_citing(chunk_ids: set[str], source_version_ids: set[str]) -> None:
    """완전 삭제하는 원문에서 나온 제안을 상태와 관계없이 지운다. 거절된 제안에도 문장이 남는다."""
    Proposal.objects.filter(
        pk__in=_citing(Proposal.objects.all(), chunk_ids, source_version_ids)
    ).delete()


def decide_proposal(proposal_id, decision: str) -> tuple[Proposal, int | None]:
    """제안을 수락(새 버전 + 재색인)하거나 거절한다. 돌려주는 값은 (제안, 새 버전 번호).

    수락은 문장 단위로 다시 확인한다: 기준 버전이 달라도 대상 문장 `s{n}`의 텍스트가 제안 당시와
    같으면 수락한다. 그래야 한 문서의 제안 여러 건을 차례로 수락할 수 있다.
    """
    with transaction.atomic():
        advisory_xact_lock(SOURCE_LOCK)
        proposal = get_object_or_404(Proposal.objects.select_for_update(), pk=proposal_id)
        page = WikiPage.objects.select_for_update().get(pk=proposal.wiki_page_id)
        if proposal.status != Proposal.Status.PENDING:
            raise ProposalNotPending()
        if decision == "reject":
            proposal.status = Proposal.Status.REJECTED
            proposal.save(update_fields=["status"])
            return proposal, None
        ids = {c["source_chunk_id"] for c in proposal.candidate_json.get("citations", [])}
        if SourceChunk.objects.filter(
            pk__in=ids, source_version__document__archived_at__isnull=True
        ).count() != len(ids):
            raise SourceArchivedError("삭제한 원문을 인용한 제안은 수락할 수 없습니다.")
        _accept(proposal, page)
        proposal.status = Proposal.Status.ACCEPTED
        proposal.save(update_fields=["status"])
        return proposal, page.current_version_no


def _accept(proposal: Proposal, page: WikiPage) -> None:
    current = current_version(page)
    candidate = parse_candidate(proposal.candidate_json)
    if isinstance(candidate, CompactionCandidate):
        _accept_compaction(proposal, page, current, candidate)
        return
    _accept_patch(proposal, page, current, candidate)


def _accept_patch(
    proposal: Proposal,
    page: WikiPage,
    current: WikiVersion,
    candidate: SentencePatchCandidate,
) -> None:
    op = candidate.op
    texts = {s["sentence_id"]: s["text"] for s in current.sentences_json}
    sid = candidate.sentence_id
    # 공백까지 그대로 비교한다. 인라인 코드의 공백만 바꾼 직접 편집도 다른 문장이다
    if op != "add" and (sid not in texts or texts[sid] != candidate.before_text):
        raise VersionConflict(STALE_PROPOSAL)
    citations = [
        (c.sentence_id, str(c.source_chunk_id), c.quote_text)
        for c in WikiCitation.objects.filter(wiki_version=current)
        if c.sentence_id != sid
    ]
    if op == "add":
        n = next_marker_no(current.body_md, texts)
        sid = f"s{n}"
        body = append_sentence(current.body_md, candidate.section_title, candidate.after_text, n)
    elif op == "replace":
        body = replace_sentence(current.body_md, int(sid[1:]), candidate.after_text)
    else:
        body = remove_sentence(current.body_md, int(sid[1:]))
    if op != "delete":
        citations += [(sid, c.source_chunk_id, c.quote_text) for c in candidate.citations]
    old = {s["sentence_id"]: s for s in current.sentences_json}
    # 제안으로 바뀐 문장은 LLM 문장이라 user_edited=false, 나머지는 이전 값을 지킨다
    sentences = [
        {
            **s,
            "user_edited": s["sentence_id"] != sid
            and old[s["sentence_id"]].get("user_edited", False),
        }
        for s in build_sentences(body)
        # delete 뒤에도 같은 번호의 중복 마커가 남아 있으면 그 번호는 되살리지 않는다
        if (s["sentence_id"] in old or s["sentence_id"] == sid)
        and not (op == "delete" and s["sentence_id"] == sid)
    ]
    create_version(
        page,
        schema_id=current.schema_id,
        body_md=body,
        sentences=sentences,
        citations=citations,
        metadata=current.metadata_json,
        change_summary=candidate.change_summary or f"제안 수락: {proposal.reason}",
        author_type=WikiVersion.AuthorType.PROPOSAL_ACCEPT,
    )


def _accept_compaction(
    proposal: Proposal, page: WikiPage, current: WikiVersion, candidate: CompactionCandidate
) -> None:
    """문서 다듬기(Compaction) 제안 수락: 기준 버전 일치 검증 후 전체 본문 새 버전 생성.

    제안에 바뀐 제목(`after_title`)이 있으면 `WikiPage.title`도 바꾼다. `slug`는 그대로다.
    """
    if proposal.base_version_id != current.id:
        raise VersionConflict(STALE_PROPOSAL)
    page.title = candidate.after_title or page.title
    body = candidate.after_body_md
    citations = [
        (c["sentence_id"], str(c["source_chunk_id"]), c["quote_text"]) for c in candidate.citations
    ]
    metadata = {
        **candidate.metadata,
        "compacted_version": page.current_version_no + 1,
    }
    create_version(
        page,
        schema_id=candidate.schema_id or current.schema_id,
        body_md=body,
        # 제안이 본문에서 만든 문장 목록이다. 보존한 사용자 수정 문장의 user_edited 표시가 실려 있다
        sentences=candidate.sentences,
        citations=citations,
        metadata=metadata,
        change_summary=candidate.change_summary or "문서 다듬기(Compaction) 수락",
        author_type=WikiVersion.AuthorType.PROPOSAL_ACCEPT,
        skip_unchanged=False,
    )


def dreaming_orphans() -> list[dict]:
    """Dreaming이 숨긴 뒤 사용자가 아직 정하지 않은 고아 문서와 숨기기 전 본문 (§4.2-6).

    근거가 돌아와 숨김 버전을 기준으로 한 복원(재구성) 제안이 대기 중인 문서는 제안 화면에서
    정하므로 뺀다. 그 제안을 거절하면 다시 나온다.
    """
    hidden = (
        WikiVersion.objects.filter(
            version_no=F("wiki_page__current_version_no"), metadata_json__dreaming_orphan=True
        )
        .exclude(
            pk__in=Proposal.objects.filter(
                status=Proposal.Status.PENDING, reason=Proposal.Reason.COMPACTION
            ).values("base_version_id")
        )
        .select_related("wiki_page")
        .order_by("created_at", "id")
    )
    items = []
    for version in hidden:
        before = version_before_hiding(version.wiki_page_id, version.version_no)
        items.append(
            {
                "wiki_page_id": str(version.wiki_page_id),
                "slug": version.wiki_page.slug,
                "title": version.wiki_page.title,
                "source_title": version.metadata_json.get("source_title") or "",
                "version_no": version.version_no,
                "hidden_at": version.created_at,
                "before_version_no": before.version_no if before else None,
                "before_body_md": before.body_md if before else "",
            }
        )
    return items


def decide_orphans(page_ids: list[str], action: str) -> list[str]:
    """Dreaming이 숨긴 고아 문서를 DB에서 완전 삭제(`purge`)하거나 숨긴 채 둔다(`keep_hidden`).

    현재 버전이 아직 Dreaming 숨김 버전인 문서만 처리하고 그 id를 돌려준다. 그 사이 되살렸거나
    다시 컴파일돼 보이게 된 문서는 건드리지 않는다. `purge`는 숨긴 뒤 수집한 원문 새 버전(Dreaming
    전 포함)에 인용 근거가 다시 생겼거나 그 버전이 수집 오류로 보이는 문서도 지우지 않는다(버전
    기록에서 되살리거나 숨긴 채 둔다). 지우는 문서는 원문 삭제의 완전 삭제와
    같이 이력·제안·챗 기록을 지우고, 그 이력만 인용하던 숨긴 원문(`archived_at`)의 행도 지운 뒤
    커밋 뒤 DB 파일을 정리한다.
    """
    with transaction.atomic():
        advisory_xact_lock(SOURCE_LOCK)
        if action == "purge" and has_active_job(WIKI_WRITE_JOB_TYPES):
            # 실행 중인 작업이 지울 문서에 새 버전을 쓰거나 지울 원문 청크를 인용할 수 있다
            raise WikiJobInProgress()
        pages = [
            page
            for page in WikiPage.objects.select_for_update()
            .filter(pk__in=page_ids)
            .order_by("title", "id")
            if (current_version(page).metadata_json or {}).get("dreaming_orphan")
        ]
        ids = [str(page.pk) for page in pages]
        if action == "keep_hidden":
            for page in pages:
                current = current_version(page)
                # 대화상자를 연 뒤 근거가 돌아와 생긴 복원 제안은 숨김 유지로 정했으니 닫는다
                Proposal.objects.filter(wiki_page=page, status=Proposal.Status.PENDING).update(
                    status=Proposal.Status.REJECTED
                )
                create_version(
                    page,
                    schema_id=current.schema_id,
                    body_md="",
                    sentences=[],
                    citations=[],
                    # 확인한 문서는 다시 묻지 않는다. 빈 본문이라 목록·검색에서는 계속 빠진다
                    metadata={
                        k: v for k, v in current.metadata_json.items() if k != "dreaming_orphan"
                    },
                    change_summary="원문 근거가 사라진 문서를 숨긴 채 두기로 확인",
                    author_type=WikiVersion.AuthorType.USER,
                    skip_unchanged=False,
                )
            return ids
        pages = [
            page
            for page in pages
            # 숨긴 뒤 아직 Dreaming 전인 새 수집 버전에 근거가 돌아왔거나 수집 오류로 보이면 남긴다.
            # 사용자가 쓴 버전은 숨기기에서 이미 막지만, 완전 삭제는 되돌릴 수 없어 한 번 더 본다
            if (before := version_before_hiding(page.pk, page.current_version_no))
            and evidence_gone(before, collected_versions(before))
            and not WikiVersion.objects.filter(
                wiki_page=page, author_type=WikiVersion.AuthorType.USER
            ).exists()
        ]
        ids = [str(page.pk) for page in pages]
        held = set(
            WikiCitation.objects.filter(
                wiki_version__wiki_page_id__in=ids,
                source_chunk__source_version__document__archived_at__isnull=False,
            ).values_list("source_chunk__source_version__document_id", flat=True)
        )
        # collector.services가 이 모듈을 불러 오므로 순환 import를 피해 여기서 부른다.
        # 원문 행 삭제는 원문 삭제의 완전 삭제(§4.4-4)와 같은 함수를 써서 규칙을 하나로 둔다
        from collector.services import _drop_rows, compact_database

        remove_orphan_pages(ids, "purge", "")
        for document in SourceDocument.objects.filter(pk__in=held):
            if not WikiCitation.objects.filter(
                source_chunk__source_version__document=document
            ).exists():
                _drop_rows(document, purge=True)
        if ids:
            transaction.on_commit(compact_database)
    return ids


def latest_briefing() -> dict:
    """가장 최근에 성공한 Dreaming의 요약. 이력이 없으면 값이 빈 카드를 돌려준다."""
    job = (
        Job.objects.filter(job_type=Job.JobType.DREAMING, status=Job.Status.SUCCEEDED)
        .order_by("-finished_at")
        .first()
    )
    pending = Proposal.objects.filter(status=Proposal.Status.PENDING).count()
    if job is None:
        return {
            "job_id": None,
            "finished_at": None,
            "result_summary": None,
            "updated_pages": [],
            "pending_proposal_count": pending,
        }
    summary = job.result_summary or {}
    versions = WikiVersion.objects.filter(id__in=summary.get("wiki_version_ids", []))
    return {
        "job_id": str(job.id),
        "finished_at": job.finished_at,
        "result_summary": {
            key: summary.get(key, 0)
            for key in ("sources_read", "pages_updated", "proposals_created")
        },
        "updated_pages": [
            {
                "wiki_page_id": str(v.wiki_page_id),
                "title": v.wiki_page.title,
                "change_summary": v.change_summary,
            }
            for v in versions.select_related("wiki_page").order_by("wiki_page__title")
        ],
        "pending_proposal_count": pending,
    }


def timeline_sources(page: WikiPage) -> dict:
    """버전마다 직전 버전에 없던 인용 원문 버전 목록 ({wiki_version_id: [...]}, FR-16).

    같은 문서라도 새 원문 버전(v2)을 인용하면 새 근거로 본다. 수집 날짜순으로 담는다.
    """
    rows = (
        WikiCitation.objects.filter(wiki_version__wiki_page=page)
        .values_list(
            "wiki_version_id",
            "wiki_version__version_no",
            "source_chunk__source_version_id",
            "source_chunk__source_version__created_at",
            "source_chunk__source_version__document_id",
            "source_chunk__source_version__document__title",
            "source_chunk__source_version__document__original_url",
        )
        .distinct()
    )
    version_ids, cited = {}, defaultdict(dict)
    for version_id, no, source_id, collected_at, document_id, title, url in rows:
        version_ids[no] = version_id
        cited[no][source_id] = {
            "document_id": str(document_id),
            "title": title,
            "original_url": url,
            "collected_at": collected_at,
        }
    return {
        version_ids[no]: sorted(
            (item for sid, item in sources.items() if sid not in cited.get(no - 1, {})),
            key=lambda item: item["collected_at"],
        )
        for no, sources in cited.items()
    }
