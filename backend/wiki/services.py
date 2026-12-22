"""wiki 서비스 함수: 직접 편집 저장(F08), 야간 Dreaming(F09).

뷰·내부 엔드포인트·테스트가 같은 함수를 쓴다.
"""

import hashlib
import logging
import re

from django.conf import settings
from django.db import transaction
from django.db.models import F, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404

from collector.models import SourceChunk, SourceVersion
from search_rag import contracts
from wiki import llm
from wiki.compaction import (
    compact_page,
    hide_dreaming_orphan,
    linked_source_chunks,
    needs_compaction,
    orphans_with_returned_evidence,
)
from wiki.compiler import mock, prompt
from wiki.compiler.output import (
    LlmCompileResult,
    LlmDreamingOp,
    LlmDreamingResult,
    LlmDreamingUpdate,
)
from wiki.compiler.service import check_pages, save_pages
from wiki.errors import CitationVerificationFailed, LlmOutputInvalid, VersionConflict
from wiki.jobs import start_job_once
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.proposals import ProposalCitation, SentencePatchCandidate
from wiki.sentences import (
    MARKER,
    append_sentence,
    build_sentences,
    carry_sentences,
    next_marker_no,
    sentence_text,
)
from wiki.validator.citations import match_quote, summarize_errors
from wiki.versions import create_version, current_version, visible_pages

logger = logging.getLogger(__name__)

CANDIDATE_PAGES = 3
MAX_DREAMING_CANDIDATES = 8
# Dreaming은 입력과 상관없이 한 번에 하나만 돌도록 고정 키를 쓴다
DREAMING_HASH = hashlib.sha256(b"dreaming").hexdigest()


def save_user_edit(
    page_id, base_version_no: int, body_md: str, change_summary: str | None = None
) -> WikiPage:
    """웹 에디터 저장. 기준 버전이 현재와 다르면 409, 같은 본문이면 새 버전을 만들지 않는다.

    LLM을 부르지 않는다. 남은 마커의 문장은 출처를 이어받고, 지운 마커의 문장·출처는 버린다.
    관계와 category는 직전 버전에서 이어받는다 (docs/SPEC.md §8.1).
    """
    with transaction.atomic():
        page = get_object_or_404(WikiPage.objects.select_for_update(), pk=page_id)
        current = current_version(page)
        if base_version_no != page.current_version_no:
            raise VersionConflict(
                {
                    "current_version_no": current.version_no,
                    "latest_version_id": str(current.id),
                    "latest_body_md": current.body_md,
                }
            )
        sentences = carry_sentences(current.sentences_json, body_md)
        kept = {s["sentence_id"] for s in sentences}
        citations = [
            (c.sentence_id, str(c.source_chunk_id), c.quote_text)
            for c in WikiCitation.objects.filter(wiki_version=current)
            if c.sentence_id in kept
        ]
        page.user_edited = True
        version = create_version(
            page,
            schema_id=current.schema_id,
            body_md=body_md,
            sentences=sentences,
            citations=citations,
            # 숨긴 고아에 다시 쓴 글은 보이는 문서다. 표시를 물려주면 고아 목록에 남는다
            metadata={k: v for k, v in current.metadata_json.items() if k != "dreaming_orphan"},
            change_summary=change_summary,
            author_type=WikiVersion.AuthorType.USER,
        )
        if version is None:
            page.refresh_from_db()
    return page


def start_dreaming() -> Job:
    """Dreaming Job을 시작한다. 대기·실행 중인 Dreaming이 있으면 그 Job을 돌려준다."""
    return start_job_once(Job.JobType.DREAMING, DREAMING_HASH, run_dreaming)


def run_dreaming() -> dict:
    """새 원문마다 관련 위키와 대조해 보강은 자동 반영하고, 충돌·삭제·보호 문서는 Proposal로 만든다.

    원문 하나를 트랜잭션 하나로 처리한다. 실패한 원문은 흔적 없이 남아 다음 실행에서 다시 고른다.
    성공한 원문이 하나도 없을 때만 첫 예외를 다시 낸다 (docs/SPEC.md §8.2).
    """
    # collector.services가 wiki 모듈들을 불러오므로 순환 import를 피해 여기서 부른다
    from collector.services import refresh_tracked_sources

    refresh_tracked_sources(include_urls=not settings.USE_MOCK_LLM)
    schema = new_page_schema()
    done = processed_source_versions()
    versions = select_sources(done)
    summary = {
        "sources_read": 0,
        "pages_created": 0,
        "pages_updated": 0,
        "proposals_created": 0,
        "source_version_ids": [],
        "failed_source_version_ids": [],
        "wiki_version_ids": [],
        "schema_id": str(schema.id),
    }
    first_error = None
    for version in versions:
        try:
            stats = _dream_one(version, schema, done)
        except Exception as exc:
            logger.error("Dreaming failed for source %s with %s", version.id, type(exc).__name__)
            summary["failed_source_version_ids"].append(str(version.id))
            first_error = first_error or exc
            continue
        summary["source_version_ids"].append(str(version.id))
        for key, value in stats.items():
            summary[key] += value
    summary["sources_read"] = len(summary["source_version_ids"])
    # 원문 변경 재구성이 먼저다. 그 문서는 대기 중인 compaction 제안이 있어 누적 재구성이 건너뛴다
    _recompact_changed_citations(versions, summary)
    # 새 원문이 모두 실패해도 위에서 지난 실행이 못 끝낸 숨김·재구성은 마친 뒤에 실패로 끝낸다
    if first_error is not None and not summary["source_version_ids"]:
        raise first_error
    _trigger_auto_compaction(summary)
    return summary


def _stale_citing_pages(done: set[str], already: set[str]) -> dict[str, tuple[str, set[str]]]:
    """이전 실행 실패나 선행 컴파일로 구버전 원문을 인용 중인 위키 문서(재구성 제안 없음)."""
    from collector.models import SourceDocument

    recovered: dict[str, tuple[str, set[str]]] = {}
    doc_ids = (
        SourceVersion.objects.filter(
            id__in=done, version_no__gt=1, document__archived_at__isnull=True
        )
        .values_list("document_id", flat=True)
        .distinct()
    )
    for document in SourceDocument.objects.filter(pk__in=doc_ids).order_by("collected_at", "id"):
        latest_done = (
            SourceVersion.objects.filter(document=document, id__in=done)
            .order_by("-version_no")
            .first()
        )
        if latest_done is None or latest_done.version_no <= 1:
            continue
        for page_id, changed in _citing_pages(latest_done).items():
            if not changed or page_id in already or page_id in recovered:
                continue
            # 대기 중이거나, 문서의 현재 버전에서 이미 만든(거절 포함) 재구성 제안이 있으면 건너뛴다
            if Proposal.objects.filter(
                Q(status=Proposal.Status.PENDING)
                | Q(base_version__version_no=F("wiki_page__current_version_no")),
                wiki_page_id=page_id,
                reason=Proposal.Reason.COMPACTION,
            ).exists():
                continue
            recovered[page_id] = (document.title, {str(latest_done.id)})
    return recovered


def _recompact_changed_citations(versions: list[SourceVersion], summary: dict) -> None:
    """v2 이상 원문이 인용 문단을 바꾸거나 지운 위키 문서마다 최신 원문 기준
    재구성 Proposal(reason="compaction")을 만든다.

    모든 add를 반영한 뒤 문서당 한 번 만들고, 이전 실행에서 실패하거나 선행 컴파일로 처리됨 표시만
    남은 구버전 인용 문서도 자동 복구한다. 같은 원문 버전에서 생긴 중복 문장 패치 제안은 닫는다.
    인용할 원문 청크가 하나도 남지 않은 문서는 제안 대신 바로 숨긴다(`hide_dreaming_orphan`).
    숨긴 뒤 인용 근거가 원문에 다시 나타난 문서는 남은 근거로 다시 구성한 제안을 만든다. 자동으로
    되살리지 않는다: 근거가 일부만 돌아오면 숨기기 전 본문에 근거 없는 문장이 섞인다.
    """
    run_version_ids = set(summary["source_version_ids"])
    done = processed_source_versions() | run_version_ids
    targets: dict[str, tuple[str, set[str]]] = {}
    for version in versions:
        if str(version.id) not in run_version_ids:
            continue
        for page_id, changed in _citing_pages(version).items():
            if changed:
                entry = targets.setdefault(page_id, (version.document.title, set()))
                entry[1].add(str(version.id))
    targets.update(_stale_citing_pages(done, set(targets)))
    for page_id, (title, trigger_ids) in targets.items():
        try:
            # 새 문단으로 고치자는 제안이 있으면 근거를 잃은 것이 아니다. 숨기거나 빈 본문 제안을
            # 만들면 그 제안이 닫혀 새 내용이 사라진다
            if Proposal.objects.filter(
                wiki_page_id=page_id,
                status=Proposal.Status.PENDING,
                candidate_json__op="replace",
                candidate_json__source_version_id__in=list(trigger_ids),
            ).exists() and not linked_source_chunks(
                current_version(WikiPage.objects.get(pk=page_id)), run_version_ids
            ):
                continue
            # 인용 문단이 모두 지워져 근거가 0건이면 빈 본문 제안 대신 바로 숨긴다(§4.2-6)
            if hide_dreaming_orphan(page_id, title, run_version_ids):
                continue
            created = compact_page(
                page_id,
                change_summary=f"원문 「{title}」에서 인용한 문단이 바뀌어 최신 버전으로 다시 구성",
                processed=run_version_ids,
            )["proposal_id"]
        except Exception as exc:
            logger.warning(
                "Recompaction after source change failed for page %s with %s",
                page_id,
                type(exc).__name__,
            )
            continue
        if created:
            dups = Proposal.objects.filter(
                wiki_page_id=page_id,
                status=Proposal.Status.PENDING,
            ).exclude(reason=Proposal.Reason.COMPACTION)
            dup_ids = [
                p.pk
                for p in dups
                if str((p.candidate_json or {}).get("source_version_id") or "") in trigger_ids
            ]
            closed_this_run = 0
            if dup_ids:
                for p in dups.filter(pk__in=dup_ids):
                    if (
                        str((p.candidate_json or {}).get("source_version_id") or "")
                        in run_version_ids
                    ):
                        closed_this_run += 1
                Proposal.objects.filter(pk__in=dup_ids).update(status=Proposal.Status.REJECTED)
            summary["proposals_created"] = max(
                0, summary["proposals_created"] + 1 - closed_this_run
            )
    # 숨긴 뒤 근거가 돌아온 문서. 실패해도 다음 실행이 숨김 버전 기준 제안이 없어 다시 시도한다
    for page_id, before, title in orphans_with_returned_evidence(run_version_ids):
        try:
            created = compact_page(
                page_id,
                change_summary=f"원문 「{title}」에 인용 근거가 다시 생겨 숨긴 문서를 다시 구성",
                processed=run_version_ids,
                evidence=before,
            )["proposal_id"]
        except Exception as exc:
            logger.warning(
                "Restore proposal after source change failed for page %s with %s",
                page_id,
                type(exc).__name__,
            )
            continue
        if created:
            summary["proposals_created"] += 1


def _trigger_auto_compaction(summary: dict) -> None:
    """이번 Dreaming으로 갱신된 문서 중 패치 누적이 임계값을 넘으면 Compaction 제안을 만든다.

    자동 반영하지 않고 Proposal(reason="compaction")로만 남기며, 실패해도 이미 커밋된
    Dreaming 갱신은 되돌리지 않는다.
    """
    version_ids = summary.get("wiki_version_ids") or []
    if not version_ids:
        return
    page_ids = list(
        WikiVersion.objects.filter(pk__in=version_ids)
        .values_list("wiki_page_id", flat=True)
        .distinct()
    )
    for page in WikiPage.objects.filter(pk__in=page_ids):
        if not needs_compaction(page):
            continue
        try:
            compacted = compact_page(page.id, processed=set(summary["source_version_ids"]))
        except Exception as exc:
            logger.warning(
                "Auto compaction failed for page %s with %s", page.id, type(exc).__name__
            )
            continue
        if compacted.get("proposal_id"):
            summary["proposals_created"] += 1


def processed_source_versions() -> set[str]:
    """이미 처리한 원문 버전 ID.

    위키에 인용됐거나, 그 원문으로 만든 Proposal이 있거나(원문별 트랜잭션 안에서 기록되므로
    Job이 끝나기 전에 워커가 죽어도 남는다), 성공한 Dreaming의 처리 목록에 있는 버전이다.
    """
    done = set()
    for summary in Job.objects.filter(
        job_type=Job.JobType.DREAMING, status=Job.Status.SUCCEEDED
    ).values_list("result_summary", flat=True):
        done.update((summary or {}).get("source_version_ids", []))
    done.update(
        str(pk)
        for pk in WikiCitation.objects.values_list("source_chunk__source_version_id", flat=True)
    )
    done.update(
        Proposal.objects.exclude(candidate_json__source_version_id=None).values_list(
            "candidate_json__source_version_id", flat=True
        )
    )
    return done


def select_sources(done: set[str] | None = None) -> list[SourceVersion]:
    """아직 처리하지 않은 원문 최신 버전 (`processed_source_versions`에 없는 것).

    `local_file` 문서는 위키가 인용한 것(사용자가 컴파일한 문서)만 포함해, 컴파일하지 않은
    로컬 파일을 외부 LLM으로 보내지 않는다. 삭제해 숨긴 문서(`archived_at`)도 뺀다.
    """
    done = processed_source_versions() if done is None else done
    # DISTINCT ON은 PostgreSQL 전용이라 SQLite·PG 공용 상관 서브쿼리로 문서별 최신 버전을 고른다
    newest = SourceVersion.objects.filter(document_id=OuterRef("document_id")).order_by(
        "-version_no"
    )
    latest = (
        SourceVersion.objects.select_related("document")
        .filter(document__archived_at__isnull=True)
        .exclude(
            Q(document__source_type="local_file")
            & ~Q(
                document_id__in=WikiCitation.objects.values(
                    "source_chunk__source_version__document_id"
                )
            )
        )
        .filter(version_no=Subquery(newest.values("version_no")[:1]))
    )
    return sorted((v for v in latest if str(v.id) not in done), key=lambda v: v.created_at)


def new_page_schema() -> WikiSchema:
    """Dreaming이 새 문서에 쓸 스키마: 최근 성공한 컴파일의 스키마, 없으면 프리셋 `개념 위키`.

    직접 편집·롤백 버전의 스키마를 따르지 않아야 사용자가 고른 스키마로 되돌아가지 않는다.
    """
    summary = (
        Job.objects.filter(
            job_type=Job.JobType.COMPILE,
            status=Job.Status.SUCCEEDED,
            result_summary__has_key="schema_id",
        )
        .order_by("-finished_at")
        .values_list("result_summary", flat=True)
        .first()
    )
    schema = WikiSchema.objects.filter(pk=(summary or {}).get("schema_id")).first()
    return schema or preset_schema()


def preset_schema() -> WikiSchema | None:
    """프리셋 `개념 위키`. 같은 이름의 개정판이 생겨도 시드(가장 낮은 revision)를 쓴다."""
    presets = WikiSchema.objects.filter(mode=WikiSchema.Mode.PRESET, name="개념 위키")
    return presets.order_by("revision").first()


def _new_chunks(version: SourceVersion, done: set[str]) -> list[SourceChunk]:
    """이미 처리한 이전 버전에 같은 문단이 있던 청크는 뺀다. 원문 v2에서 바뀐 부분만 대조한다."""
    seen = {
        " ".join(text.split())
        for text in SourceChunk.objects.filter(
            source_version__document_id=version.document_id,
            source_version__version_no__lt=version.version_no,
            source_version_id__in=done,
        ).values_list("body_text", flat=True)
    }
    chunks = SourceChunk.objects.filter(source_version=version).order_by("ordinal")
    return [c for c in chunks if " ".join(c.body_text.split()) not in seen]


def _citing_pages(version: SourceVersion) -> dict[str, bool]:
    """현재 버전이 이 원문의 이전 버전 청크를 인용 중인 위키 문서와, 인용한 문단이 이 버전에서
    바뀌었거나 지워졌는지(`{page_id: changed}`). v1이면 빈 dict다."""
    if version.version_no <= 1:
        return {}
    texts = {
        " ".join(text.split())
        for text in SourceChunk.objects.filter(source_version=version).values_list(
            "body_text", flat=True
        )
    }
    changed: dict[str, bool] = {}
    for page_id, text in WikiCitation.objects.filter(
        wiki_version__version_no=F("wiki_version__wiki_page__current_version_no"),
        source_chunk__source_version__document_id=version.document_id,
        source_chunk__source_version__version_no__lt=version.version_no,
    ).values_list("wiki_version__wiki_page_id", "source_chunk__body_text"):
        key = str(page_id)
        changed[key] = changed.get(key, False) or " ".join(text.split()) not in texts
    return changed


def _candidates(
    version: SourceVersion, chunks
) -> tuple[list[tuple[WikiPage, WikiVersion]], dict[str, list[str]]]:
    """원문과 관련된 위키 문서, 현재 버전, 그리고 매칭된 소제목 목록.

    인용 중인 문서(미변경 우선, 변경 문서는 별도 재구성 대상)와 검색 상위 3건을
    `MAX_DREAMING_CANDIDATES`개까지 넣는다.
    """
    document = version.document
    query = " ".join([document.title, *(c.body_text for c in chunks[:3])])
    hits = contracts.search_wiki(query, top_k=CANDIDATE_PAGES * 3)
    searched = list(dict.fromkeys(str(hit["wiki_page_id"]) for hit in hits))[:CANDIDATE_PAGES]
    citing = _citing_pages(version)
    ordered_citing = sorted(citing, key=lambda pid: citing[pid])
    ids = list(dict.fromkeys([*ordered_citing, *searched]))[:MAX_DREAMING_CANDIDATES]
    matched_sections: dict[str, list[str]] = {}
    for hit in hits:
        pid = str(hit["wiki_page_id"])
        section = hit.get("section_title")
        if pid in ids and section:
            matched_sections.setdefault(pid, []).append(section)
    pages = {str(p.pk): p for p in WikiPage.objects.filter(pk__in=ids)}
    return [(pages[i], current_version(pages[i])) for i in ids if i in pages], matched_sections


def _generate_dreaming(messages, document, chunks, candidates) -> LlmDreamingResult:
    if settings.USE_MOCK_LLM:
        pages = [page for page, _ in candidates]
        return mock.dreaming_result(document, chunks, pages)
    try:
        return llm.invoke_structured(messages, LlmDreamingResult)
    except LlmOutputInvalid:
        return llm.invoke_structured(messages, LlmDreamingResult)


def _dream_one(version: SourceVersion, schema: WikiSchema, done: set[str]) -> dict:
    stats = {"pages_created": 0, "pages_updated": 0, "proposals_created": 0, "wiki_version_ids": []}
    chunks = _new_chunks(version, done)
    if not chunks:
        return stats
    chunk_texts = {str(c.id): c.body_text for c in chunks}
    id_to_alias, alias_to_id = prompt.chunk_aliases(chunks)
    candidates, matched_sections = _candidates(version, chunks)
    pages = list(visible_pages().order_by("title", "id"))
    messages = prompt.build_dreaming_messages(
        schema.rules_json,
        version.document,
        chunks,
        candidates,
        pages,
        matched_sections=matched_sections,
        max_candidate_chars=settings.WIKI_DREAMING_MAX_CANDIDATE_CHARS,
        id_to_alias=id_to_alias,
    )
    result = _generate_dreaming(messages, version.document, chunks, candidates)
    raw_dump = result.model_dump()
    errors, new_pages = _check_dreaming(
        result, candidates, chunk_texts, alias_to_id=alias_to_id, id_to_alias=id_to_alias
    )
    if errors:
        logger.info(
            "Dreaming verification failed on first pass, repairing source_version=%s reasons=%s",
            version.id,
            summarize_errors(errors),
        )
        repair = prompt.build_repair_messages(
            messages, [(raw_dump, errors)], prompt.DREAMING_REPAIR
        )
        result = _generate_dreaming(repair, version.document, chunks, candidates)
        errors, new_pages = _check_dreaming(
            result, candidates, chunk_texts, alias_to_id=alias_to_id, id_to_alias=id_to_alias
        )
        if errors:
            logger.warning(
                "Dreaming citation verification failed source_version=%s reasons=%s",
                version.id,
                summarize_errors(errors),
            )
            raise CitationVerificationFailed()
    if not result.relevant:
        return stats
    snapshots = {page.slug: page for page, _ in candidates}
    with transaction.atomic():
        for update in result.updates:
            _apply_update(update, snapshots[update.slug], stats, str(version.id))
        if new_pages:
            # 숨긴 문서와 slug가 같으면 컴파일처럼 새 버전을 붙여 다시 보이게 한다(§4.4-4)
            hidden = WikiPage.objects.filter(slug__in=new_pages).exclude(pk__in=visible_pages())
            snapshot = dict(hidden.values_list("slug", "current_version_no"))
            saved = save_pages(new_pages, snapshot, schema, {})
            if saved["failed_pages"]:
                logger.warning(
                    "Dreaming new_pages verification failed source_version=%s codes=%s",
                    version.id,
                    [f["error_code"] for f in saved["failed_pages"]],
                )
                # 최종 마커 검증·버전 충돌로 빠진 새 문서가 있으면 이 원문을 다시 처리한다
                raise CitationVerificationFailed()
            stats["pages_created"] += saved["pages_created"]
            stats["pages_updated"] += saved["pages_updated"]
            stats["wiki_version_ids"] += [
                str(current_version(page).id)
                for page in WikiPage.objects.filter(pk__in=saved["wiki_page_ids"])
            ]
    return stats


def _check_dreaming(
    result: LlmDreamingResult,
    candidates,
    chunk_texts,
    alias_to_id: dict[str, str] | None = None,
    id_to_alias: dict[str, str] | None = None,
) -> tuple[list[str], dict]:
    """출처·대상 문장 오류 목록과, 검증을 통과한 새 문서({slug: CompileOutput})."""
    if not result.relevant:
        return [], {}
    errors = []
    sentence_ids = {
        page.slug: {s["sentence_id"] for s in version.sentences_json}
        for page, version in candidates
    }
    for update in result.updates:
        if update.slug not in sentence_ids:
            errors.append(f"{update.slug}: 후보 문서가 아닙니다.")
            continue
        for i, op in enumerate(update.ops):
            for error in _check_op(
                op,
                sentence_ids[update.slug],
                chunk_texts,
                alias_to_id=alias_to_id,
                id_to_alias=id_to_alias,
            ):
                errors.append(f"{update.slug} ops[{i}]: {error}")
    # 보이는 slug의 새 문서는 만들지 않는다 (기존 문서 갱신은 updates로만 한다)
    existing = set(visible_pages().values_list("slug", flat=True))
    passed = {}
    fresh = LlmCompileResult(pages=[p for p in result.new_pages if p.slug not in existing])
    for slug, _, page_errors, _ in check_pages(
        fresh, chunk_texts, passed, alias_to_id=alias_to_id, id_to_alias=id_to_alias
    ):
        errors += [f"새 문서 {slug}: {e}" for e in page_errors]
    return errors, passed


def _check_op(
    op: LlmDreamingOp,
    sentence_ids: set[str],
    chunk_texts,
    alias_to_id: dict[str, str] | None = None,
    id_to_alias: dict[str, str] | None = None,
) -> list[str]:
    """op를 검사하고 통과한 인용문은 원문 구간으로 바꾼다. text·section_title은 한 줄로 만든다."""
    if op.op not in ("add", "replace", "delete"):
        return [f"op {op.op}는 add·replace·delete 중 하나가 아닙니다."]
    text = op.text
    # [^1][^2]처럼 붙은 마커는 한 번에 다 지워지지 않으므로 바뀌지 않을 때까지 지운다
    while (stripped := MARKER.sub("", text)) != text:
        text = stripped
    op.text = " ".join(text.split()).lstrip("# ")
    op.section_title = " ".join(re.sub(r"^#+", "", (op.section_title or "").strip()).split())
    op.section_title = op.section_title or None
    errors = []
    if op.op != "delete" and op.text.endswith(("]", "\\")):
        errors.append("text가 ]나 \\로 끝나면 출처 마커가 인식되지 않습니다.")
    if op.op == "add":
        op.sentence_id = None
    elif op.sentence_id not in sentence_ids:
        errors.append(f"후보 문서에 없는 sentence_id {op.sentence_id}")
    if op.op != "delete" and not op.text:
        errors.append("text가 비었습니다.")
    if op.op != "delete" and not op.citations:
        errors.append("citations가 없습니다.")
    for citation in op.citations:
        raw_cid = str(citation.source_chunk_id)
        resolved = prompt.resolve_chunk_id(raw_cid, alias_to_id)
        if resolved not in chunk_texts:
            errors.append(f"입력 원문에 없는 source_chunk_id {raw_cid}")
            continue
        citation.source_chunk_id = resolved
        span = match_quote(citation.quote_text, chunk_texts[resolved])
        if span is None:
            label = id_to_alias.get(resolved, resolved) if id_to_alias else resolved
            errors.append(f"quote_text가 청크 {label} 본문과 다릅니다.")
        else:
            citation.quote_text = span
    return errors


def _apply_update(
    update: LlmDreamingUpdate, snapshot: WikiPage, stats: dict, source_version_id: str
) -> None:
    """기존 문장을 건드리지 않는 add는 `user_edited` 문서여도 자동 반영하고, replace·delete는
    Proposal로 만든다.

    사용자가 고친 문장(`user_edited=True`)을 겨눈 op는 `user_edited`, 나머지는 `conflict`·`delete`
    제안이다. 문장 플래그는 잠근 뒤의 현재 버전에서 읽는다. 자동 버전을 먼저 만든 뒤 Proposal을
    만들어 제안의 기준 버전이 새 현재 버전이 되게 한다.
    """
    page = WikiPage.objects.select_for_update().get(pk=snapshot.pk)
    current = current_version(page)
    auto = [op for op in update.ops if op.op == "add"]
    if auto:
        old = {s["sentence_id"]: s for s in current.sentences_json}
        body, added = current.body_md, []
        for op in auto:
            n = next_marker_no(body, old)
            body = append_sentence(body, op.section_title, op.text, n)
            if sentence_text(body, n) != op.text:
                # 사람 검토 없이 반영되므로, 붙인 문장이 마커로 읽히지 않으면 이 원문을 실패시킨다
                raise ValueError(f"appended sentence s{n} is not parsed back")
            added += [(f"s{n}", c.source_chunk_id, c.quote_text) for c in op.citations]
        new_ids = {sid for sid, _, _ in added}
        version = create_version(
            page,
            schema_id=current.schema_id,
            body_md=body,
            sentences=[
                {**s, "user_edited": old.get(s["sentence_id"], {}).get("user_edited", False)}
                for s in build_sentences(body)
                if s["sentence_id"] in old or s["sentence_id"] in new_ids
            ],
            citations=[
                (c.sentence_id, str(c.source_chunk_id), c.quote_text)
                for c in WikiCitation.objects.filter(wiki_version=current)
            ]
            + added,
            metadata=current.metadata_json,
            change_summary=update.change_summary,
            author_type=WikiVersion.AuthorType.LLM,
        )
        stats["pages_updated"] += 1
        stats["wiki_version_ids"].append(str(version.id))
    base = current_version(page)
    targets = {s["sentence_id"]: s for s in base.sentences_json}
    for op in update.ops:
        if op.op == "add":
            continue
        target = targets.get(op.sentence_id)
        if target is None:
            # LLM을 기다리는 동안 직접 편집으로 대상 문장이 사라졌다. 조용히 건너뛰면 처리 완료로
            # 기록되므로, 이 원문을 실패시켜 다음 실행에서 현재 본문 기준으로 다시 대조한다
            raise ValueError(f"target sentence {op.sentence_id} vanished before applying")
        if target.get("user_edited"):
            reason = Proposal.Reason.USER_EDITED
        else:
            reason = Proposal.Reason.CONFLICT if op.op == "replace" else Proposal.Reason.DELETE
        candidate = SentencePatchCandidate(
            op=op.op,
            before_text=target["text"],
            after_text="" if op.op == "delete" else op.text,
            citations=[
                ProposalCitation(source_chunk_id=c.source_chunk_id, quote_text=c.quote_text)
                for c in op.citations
            ],
            sentence_id=op.sentence_id,
            section_title=op.section_title,
            change_summary=update.change_summary,
            source_version_id=source_version_id,
        )
        Proposal.objects.create(
            wiki_page=page,
            base_version=base,
            reason=reason,
            candidate_json=candidate.model_dump(),
        )
        stats["proposals_created"] += 1
