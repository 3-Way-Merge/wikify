"""문서 다듬기·재구성 (Re-compile / Compaction) 서비스 (docs/SPEC.md §8.2).

일상 Dreaming의 문장 단위 패치가 누적되어 문서가 길어지거나 일관성이 떨어졌을 때,
연결된 원문 청크들을 바탕으로 문서 하나를 한 번에 재구성하되 자동 반영하지 않고
출처 코드 검증 + Diff 비교용 `Proposal(reason="compaction", op="compact")`로 만든다.
"""

import hashlib
import json
import logging
import re
from difflib import SequenceMatcher
from functools import partial

from django.conf import settings
from django.db import models, transaction
from django.shortcuts import get_object_or_404

from collector.models import SourceChunk, SourceDocument, SourceVersion
from config.exceptions import ApiError
from search_rag.models import ChatLog
from wiki import credentials, llm
from wiki.compiler import mock, prompt
from wiki.compiler.links import LINK
from wiki.compiler.output import CompileOutput, LlmCompileResult
from wiki.compiler.service import _final_bodies, check_pages
from wiki.errors import (
    CitationVerificationFailed,
    CompactionNotReady,
    LlmOutputInvalid,
    VersionConflict,
)
from wiki.jobs import start_job_once
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.proposals import CompactionCandidate
from wiki.sentences import FENCE, HEADING, build_sentences, mask_code, parse_markers
from wiki.validator.citations import SKIPPED_LINE, match_quote, summarize_errors
from wiki.versions import _reindex, citations_of, create_version, current_version

logger = logging.getLogger(__name__)

# 인용 문단이 원문 새 버전에서 사라졌을 때, 단어 단위로 이만큼 비슷한 새 문단을 고친 판으로 본다
SUCCESSOR_RATIO = 0.5


def linked_source_chunks(
    version: WikiVersion, processed: set[str] = frozenset()
) -> list[tuple[SourceDocument, list[SourceChunk]]]:
    """현재 위키 버전의 `WikiCitation`에 연결된 원문 청크를 원문 문서별로 모아 돌려준다.

    삭제해 숨긴 원문(`archived_at`)의 청크는 뺀다. 재구성 결과가 그 원문을 다시 인용하지 않게 한다.
    원문의 이전 버전 청크는 Dreaming이 처리한 가장 새 버전의 청크로 바꾼다(`_newest_chunks`).
    `processed`는 아직 Job에 기록되지 않은 이번 Dreaming 실행의 처리 원문 버전 ID다.
    """
    chunk_ids = list(
        WikiCitation.objects.filter(wiki_version=version)
        .values_list("source_chunk_id", flat=True)
        .distinct()
    )
    if not chunk_ids:
        return []
    chunks = (
        SourceChunk.objects.filter(
            pk__in=chunk_ids, source_version__document__archived_at__isnull=True
        )
        .select_related("source_version__document")
        .order_by("source_version__document__collected_at", "source_version__version_no", "ordinal")
    )
    grouped: dict[str, tuple[SourceDocument, list[SourceChunk]]] = {}
    for chunk in chunks:
        doc = chunk.source_version.document
        key = str(doc.id)
        if key not in grouped:
            grouped[key] = (doc, [])
        grouped[key][1].append(chunk)
    # services가 이 모듈을 불러 오므로 순환 import를 피해 여기서 부른다
    from wiki.services import processed_source_versions

    done = processed_source_versions() | set(processed)
    return [
        (doc, chunks)
        for doc, cited in grouped.values()
        if (chunks := _newest_chunks(doc, cited, done))
    ]


def _newest_chunks(
    document: SourceDocument, cited: list[SourceChunk], done: set[str]
) -> list[SourceChunk]:
    """인용한 청크를 Dreaming이 처리한 가장 새 원문 버전(`done`)의 같은 본문 청크로 바꾼다.

    처리 전 버전으로 바꾸면, 제안을 수락해 생긴 인용이 그 버전을 처리됨으로 만들어 Dreaming이 그
    버전을 건너뛴다. 인용한 문단이 그 버전에 없으면, 새로 생긴 문단 중 단어 단위로 가장 비슷한
    문단(`SUCCESSOR_RATIO` 이상)을 그 문단의 고친 판으로 보고 대신 넣는다. 비슷한 문단이 없으면 지운
    문단이라 뺀다.
    """
    versions = SourceVersion.objects.filter(document=document).order_by("-version_no")
    # 인용한 버전은 늘 처리됨(`done`)이라 반드시 찾고, 그보다 오래된 버전을 고르지 않는다
    target = next(v for v in versions if str(v.id) in done)
    if all(c.source_version_id == target.id for c in cited):
        return cited

    def norm(text: str) -> str:
        return " ".join(text.split())

    cited_texts = {norm(c.body_text) for c in cited}
    old_texts = {
        norm(text)
        for text in SourceChunk.objects.filter(
            source_version_id__in={c.source_version_id for c in cited} - {target.id}
        ).values_list("body_text", flat=True)
    }
    chunks = list(SourceChunk.objects.filter(source_version=target).order_by("ordinal"))
    added = [c for c in chunks if norm(c.body_text) not in old_texts]
    successors = set()
    for gone in cited_texts - {norm(c.body_text) for c in chunks}:
        # 글자 단위로 재면 짧은 문단은 "참고:" 같은 공통 머리만으로도 비슷해 보인다
        ratio, pk = max(
            (
                (
                    SequenceMatcher(
                        None, gone.split(), c.body_text.split(), autojunk=False
                    ).ratio(),
                    c.pk,
                )
                for c in added
            ),
            default=(0.0, None),
        )
        if ratio >= SUCCESSOR_RATIO:
            successors.add(pk)
    return [c for c in chunks if norm(c.body_text) in cited_texts or c.pk in successors]


def versions_since_compaction(page: WikiPage, current: WikiVersion | None = None) -> int:
    """마지막 Compaction 수락 버전(없으면 v1) 이후 누적된 버전 수."""
    version = current if current is not None else current_version(page)
    if version is None:
        return 0
    baseline = int((version.metadata_json or {}).get("compacted_version") or 1)
    return max(0, version.version_no - baseline)


def needs_compaction(page: WikiPage, current: WikiVersion | None = None) -> bool:
    """누적 버전 수 또는 본문 길이가 임계값 이상이고, 대기 중인 compaction 제안이 없는지."""
    version = current if current is not None else current_version(page)
    if version is None:
        return False
    over_versions = (
        versions_since_compaction(page, version) >= settings.WIKI_COMPACTION_VERSION_THRESHOLD
    )
    over_chars = len(version.body_md) >= settings.WIKI_COMPACTION_CHAR_THRESHOLD
    if not (over_versions or over_chars):
        return False
    if Proposal.objects.filter(
        wiki_page=page, status=Proposal.Status.PENDING, reason=Proposal.Reason.COMPACTION
    ).exists():
        return False
    return WikiCitation.objects.filter(wiki_version=version).exists()


def _resolve_schema_id(current: WikiVersion, schema_id=None):
    """지정이 없으면 현재 버전 스키마와 같은 이름의 최신 revision을 쓴다(스키마 편집 반영)."""
    if schema_id or current.schema_id is None:
        return schema_id or current.schema_id
    return (
        WikiSchema.objects.filter(name=current.schema.name)
        .order_by("-revision")
        .values_list("id", flat=True)
        .first()
    )


def start_compaction(page_id, schema_id=None) -> Job:
    """문서 다듬기(Compaction) 비동기 Job을 시작한다. 같은 기준 버전의 활성 Job은 재사용한다."""
    page = get_object_or_404(WikiPage, pk=page_id)
    current = current_version(page)
    # 인용한 원문이 모두 삭제(숨김)된 문서도 받는다. compact_page가 빈 본문 제안을 만든다
    if not WikiCitation.objects.filter(wiki_version=current).exists():
        raise CompactionNotReady()
    resolved_schema_id = str(_resolve_schema_id(current, schema_id))
    key = [
        str(page.id),
        current.version_no,
        resolved_schema_id,
        *credentials.chat_identity(),
        settings.USE_MOCK_LLM,
    ]
    input_hash = hashlib.sha256(json.dumps(key).encode()).hexdigest()
    return start_job_once(
        Job.JobType.COMPACT,
        input_hash,
        lambda: compact_page(str(page.id), resolved_schema_id),
    )


def _generate(
    messages, page, current, sources, rules: dict, protected: list[dict], retry: bool = True
) -> LlmCompileResult:
    if settings.USE_MOCK_LLM:
        return mock.compaction_result(page, current, sources, rules, protected)
    try:
        return llm.invoke_structured(messages, LlmCompileResult)
    except LlmOutputInvalid:
        if not retry:
            raise
        return llm.invoke_structured(messages, LlmCompileResult)


def _plain(text: str) -> str:
    """보존 비교용 문장. 위키 링크는 표시제목만 남기고 공백을 하나로 줄인다.

    `_final_bodies`가 제목 첫 등장을 `[[slug|제목]]`으로 바꾸므로 링크 표기만 다르면 같은 문장이다.
    """
    return " ".join(LINK.sub(lambda m: m.group(2) or m.group(1), text).split())


_TABLE_SEP = re.compile(r"\s*\|?(?:\s*:?-{1,}:?\s*\|)+\s*(?::?-{1,}:?\s*\|?)?\s*")


def _extract_user_blocks(current: WikiVersion) -> list[tuple[str | None, str]]:
    """직전 비-사용자 버전 이후 남은 미인용 사용자 메모·코드 블록을 소제목별로 뽑는다."""
    user_ver = (
        WikiVersion.objects.filter(
            wiki_page=current.wiki_page,
            version_no__lte=current.version_no,
            author_type=WikiVersion.AuthorType.USER,
        )
        .order_by("-version_no")
        .first()
    )
    if user_ver is None:
        return []
    base = (
        WikiVersion.objects.filter(wiki_page=current.wiki_page, version_no__lt=user_ver.version_no)
        .exclude(author_type=WikiVersion.AuthorType.USER)
        .order_by("-version_no")
        .first()
    )
    base_fences = {m.group().strip() for m in FENCE.finditer(base.body_md)} if base else set()
    body = current.body_md
    masked = mask_code(body)
    known_ids = {s["sentence_id"] for s in current.sentences_json}
    ends = {end for n, _, _, end in parse_markers(body) if f"s{n}" in known_ids}
    fences = list(FENCE.finditer(body))
    fence_start_line = {body.count("\n", 0, m.start()): m for m in fences}
    fence_lines: set[int] = set()
    for line_no, m in fence_start_line.items():
        fence_lines.update(range(line_no, body.count("\n", 0, m.end()) + 1))

    blocks: list[tuple[str | None, str]] = []
    section: str | None = None
    buf: list[str] = []

    def flush() -> None:
        if buf:
            blocks.append((section, "\n".join(buf).strip()))
            buf.clear()

    lines = masked.split("\n")
    offset = 0
    for idx, line in enumerate(lines):
        raw_line = body[offset : offset + len(line)]
        heading = HEADING.match(line)
        if heading and len(heading.group(1)) in (2, 3):
            flush()
            section = (HEADING.match(raw_line) or heading).group(2).strip()
        elif idx in fence_lines:
            fence = fence_start_line.get(idx)
            if fence is not None:
                flush()
                text = fence.group().strip()
                if text not in base_fences:
                    blocks.append((section, text))
        else:
            content_end = offset + len(line.rstrip(" \t|"))
            is_table_header = (
                "|" in line and idx + 1 < len(lines) and bool(_TABLE_SEP.fullmatch(lines[idx + 1]))
            )
            if SKIPPED_LINE.fullmatch(line) or is_table_header or content_end in ends:
                flush()
            else:
                buf.append(raw_line.rstrip())
        offset += len(line) + 1
    flush()
    return [(sec, text) for sec, text in blocks if text]


def _merge_user_blocks(body: str, blocks: list[tuple[str | None, str]]) -> str:
    """출처 검증이 끝난 본문에 미인용 사용자 메모·커스텀 소제목을 결정론적으로 다시 붙인다."""
    for section_title, block_text in blocks:
        if block_text.strip() in body:
            continue
        title = " ".join((section_title or "").split())
        if title:
            masked = mask_code(body)
            headings = list(HEADING.finditer(masked))
            inserted = False
            for i, h in enumerate(headings):
                if len(h.group(1)) > 3:
                    continue
                h_title = (HEADING.match(body, h.start()) or h).group(2).strip()
                if " ".join(h_title.split()) != title:
                    continue
                level = len(h.group(1))
                end = next(
                    (n.start() for n in headings[i + 1 :] if len(n.group(1)) <= level), len(body)
                )
                cut = h.end() + len(body[h.end() : end].rstrip())
                body = f"{body[:cut]}\n\n{block_text}{body[cut:]}"
                inserted = True
                break
            if not inserted:
                body = f"{body.rstrip()}\n\n## {title}\n{block_text}\n"
        else:
            first_h = next(
                (h for h in HEADING.finditer(mask_code(body)) if len(h.group(1)) in (2, 3)),
                None,
            )
            if first_h is not None and first_h.start() > 0:
                head = body[: first_h.start()].rstrip()
                tail = body[first_h.start() :]
                body = f"{head}\n\n{block_text}\n\n{tail}" if head else f"{block_text}\n\n{tail}"
            elif first_h is not None:
                body = f"{block_text}\n\n{body}"
            else:
                body = f"{body.rstrip()}\n\n{block_text}\n"
    return body


def _protected_sentences(current: WikiVersion, sources) -> list[dict]:
    """재구성 결과에 그대로 남아야 하는 사용자 수정 문장(`user_edited=True`)과 그 출처.

    출처는 같은 원문의 입력 청크 중 `quote_text`가 그대로 있는 청크로 옮긴다. 인용 구간이 바뀌었거나
    지워졌거나 숨긴 원문이라 옮길 청크가 없으면, 출처를 검증할 수 없으므로 보존 대상에서 뺀다.
    """
    edited = {s["sentence_id"]: s["text"] for s in current.sentences_json if s.get("user_edited")}
    if not edited:
        return []
    chunks_of = {doc.id: chunks for doc, chunks in sources}
    kept: dict[str, list[dict]] = {}
    for c in WikiCitation.objects.filter(
        wiki_version=current, sentence_id__in=edited
    ).select_related("source_chunk__source_version"):
        same_source = chunks_of.get(c.source_chunk.source_version.document_id, [])
        chunk = next((x for x in same_source if match_quote(c.quote_text, x.body_text)), None)
        if chunk is not None:
            kept.setdefault(c.sentence_id, []).append(
                {"source_chunk_id": str(chunk.id), "quote_text": c.quote_text}
            )
    return [{"text": text, "citations": kept[sid]} for sid, text in edited.items() if sid in kept]


def _validate_single(
    result: LlmCompileResult,
    target_slug: str,
    chunk_texts: dict[str, str],
    protected: list[dict],
    alias_to_id: dict[str, str] | None = None,
    id_to_alias: dict[str, str] | None = None,
) -> tuple[CompileOutput | None, list[tuple[dict, list[str]]]]:
    """대상 문서 1개에 대해 구조·slug 일치·출처 무결성·사용자 수정 문장 보존을 코드로 검증한다."""
    passed: dict[str, CompileOutput] = {}
    failed = check_pages(
        result, chunk_texts, passed, alias_to_id=alias_to_id, id_to_alias=id_to_alias
    )
    if target_slug in passed:
        compiled = passed[target_slug]
        texts = {_plain(s["text"]) for s in build_sentences(compiled.body_md)}
        missing = [p["text"] for p in protected if _plain(p["text"]) not in texts]
        if not missing:
            return compiled, []
        errors = [f"사용자가 고친 문장을 글자 그대로 남기지 않았습니다: {t}" for t in missing]
        return None, [(compiled.model_dump(mode="json"), errors)]
    errors_for_repair: list[tuple[dict, list[str]]] = [
        (raw if isinstance(raw, dict) else {"slug": slug}, errs)
        for slug, raw, errs, _ in failed
        if slug == target_slug
    ]
    if not errors_for_repair:
        wrong_slugs = [p.slug for p in result.pages]
        errors_for_repair = [
            (
                {"slug": target_slug, "returned_slugs": wrong_slugs},
                [f"대상 문서 slug '{target_slug}' 1개만 출력해야 합니다."],
            )
        ]
    return None, errors_for_repair


def compact_page(
    page_id, schema_id=None, change_summary: str | None = None, processed: set[str] = frozenset()
) -> dict:
    """연결된 원문 청크로 문서 하나를 재구성하고 출처 검증 뒤 compaction Proposal을 만든다.

    `change_summary`를 주면 LLM이 쓴 요약 대신 제안에 싣는다(원문 삭제에 따른 재구성 사유).
    인용한 원문이 모두 삭제(숨김)되어 남은 청크가 없으면 LLM 없이 빈 본문 제안을 만든다.
    `processed`는 Dreaming이 넘기는 이번 실행의 처리 원문 버전 ID다(`linked_source_chunks`).
    """
    page = get_object_or_404(WikiPage, pk=page_id)
    current = current_version(page)
    sources = linked_source_chunks(current, processed)
    if not sources:
        if not WikiCitation.objects.filter(wiki_version=current).exists():
            raise CompactionNotReady()
        return _propose_empty_page(
            page, current, change_summary or "인용한 원문이 모두 삭제되어 본문을 비움"
        )
    schema = WikiSchema.objects.get(pk=_resolve_schema_id(current, schema_id))
    rules = schema.rules_json
    chunks_flat = [c for _, chunks in sources for c in chunks]
    chunk_texts = {str(c.id): c.body_text for c in chunks_flat}
    id_to_alias, alias_to_id = prompt.chunk_aliases(chunks_flat)
    protected = _protected_sentences(current, sources)
    all_pages = list(WikiPage.objects.order_by("title", "id"))
    messages = prompt.build_compaction_messages(
        rules, page, current, sources, all_pages, protected, id_to_alias=id_to_alias
    )

    result = _generate(messages, page, current, sources, rules, protected)
    compiled, repair_items = _validate_single(
        result, page.slug, chunk_texts, protected, alias_to_id=alias_to_id, id_to_alias=id_to_alias
    )
    if compiled is None:
        logger.info(
            "Compaction verification failed on first pass, repairing slug=%s reasons=%s",
            page.slug,
            summarize_errors([e for _, errs in repair_items for e in errs]),
        )
        repair = prompt.build_repair_messages(messages, repair_items, prompt.COMPACT_REPAIR)
        try:
            repaired = _generate(repair, page, current, sources, rules, protected, retry=False)
        except LlmOutputInvalid:
            repaired = LlmCompileResult(pages=[])
        compiled, repair_items = _validate_single(
            repaired,
            page.slug,
            chunk_texts,
            protected,
            alias_to_id=alias_to_id,
            id_to_alias=id_to_alias,
        )
    if compiled is None:
        logger.warning(
            "Compaction verification failed slug=%s reasons=%s",
            page.slug,
            summarize_errors([e for _, errs in repair_items for e in errs]),
        )
        raise CitationVerificationFailed()

    bodies = _final_bodies({page.slug: compiled}, {})
    if page.slug not in bodies:
        logger.warning(
            "Compaction post-link verification failed slug=%s reason=post_link_marker_broken",
            page.slug,
        )
        raise CitationVerificationFailed()
    verified_body = bodies[page.slug]
    # 문장 번호는 새로 매겨지므로 사용자 수정 표시는 텍스트로 이어받는다.
    # 메모에 `[99]` 같은 글자가 있어도 키 오류가 나지 않게 검증 본문에서만 문장·출처를 만든다.
    kept_texts = {_plain(p["text"]) for p in protected}
    sentences = [
        {**s, "user_edited": _plain(s["text"]) in kept_texts}
        for s in build_sentences(verified_body)
    ]
    cited_map = {s.sentence_id: s.citations for s in compiled.sentences}
    citations = [
        {
            "sentence_id": s["sentence_id"],
            "source_chunk_id": str(c.source_chunk_id),
            "quote_text": c.quote_text,
        }
        for s in sentences
        for c in cited_map[s["sentence_id"]]
    ]
    final_body = _merge_user_blocks(verified_body, _extract_user_blocks(current))
    category_names = {c["name"] for c in rules.get("categories", [])}
    metadata = {"category": compiled.category} if compiled.category in category_names else {}

    with transaction.atomic():
        locked = WikiPage.objects.select_for_update().get(pk=page.pk)
        latest = current_version(locked)
        if latest.id != current.id:
            raise VersionConflict()
        same_citations = citations_of(latest) == {
            (c["sentence_id"], c["source_chunk_id"], c["quote_text"]) for c in citations
        }
        existing_category = (latest.metadata_json or {}).get("category")
        if (
            latest.body_md == final_body
            and same_citations
            and existing_category == metadata.get("category")
        ):
            return {
                "wiki_page_id": str(locked.id),
                "base_version_no": latest.version_no,
                "proposal_id": None,
                "chunks_used": len(chunk_texts),
                "unchanged": True,
            }
        proposal = _replace_pending_proposal(
            locked,
            latest,
            after_body_md=final_body,
            sentences=sentences,
            citations=citations,
            metadata=metadata,
            schema_id=str(schema.id),
            change_summary=change_summary
            or compiled.change_summary
            or f"{locked.title} 문서 다듬기",
        )
    return {
        "wiki_page_id": str(page.id),
        "base_version_no": current.version_no,
        "proposal_id": str(proposal.id),
        "chunks_used": len(chunk_texts),
        "unchanged": False,
    }


def _replace_pending_proposal(page: WikiPage, base: WikiVersion, **candidate) -> Proposal:
    """compaction 제안을 만든다. 같은 문서의 대기 중인 이전 compaction 제안은 거절로 대체한다."""
    Proposal.objects.filter(
        wiki_page=page,
        status=Proposal.Status.PENDING,
        reason=Proposal.Reason.COMPACTION,
    ).update(status=Proposal.Status.REJECTED)
    return Proposal.objects.create(
        wiki_page=page,
        base_version=base,
        reason=Proposal.Reason.COMPACTION,
        candidate_json=CompactionCandidate(
            before_body_md=base.body_md,
            versions_since_compaction=versions_since_compaction(page, base),
            **candidate,
        ).model_dump(),
    )


def recompact_without_archived_sources(page_ids: list[str], source_title: str) -> dict:
    """원문 삭제로 근거가 줄어든 문서마다 남은 원문 청크로 재구성 제안을 만든다 (docs/SPEC.md §4.4).

    남은 청크가 없는 문서는 LLM 없이 빈 본문 제안을 만든다. 자동 반영하지 않으므로 위키와 검색은
    사용자가 제안을 수락할 때 바뀐다. 실패한 문서는 `failed_pages`에 남기고 나머지는 계속한다.
    """
    change_summary = f"삭제한 원문 「{source_title}」을 빼고 남은 원문으로 다시 구성"
    summary = {"wiki_page_ids": [], "proposals_created": 0, "failed_pages": []}
    for page in WikiPage.objects.filter(pk__in=page_ids).order_by("title", "id"):
        try:
            created = compact_page(page.id, change_summary=change_summary)["proposal_id"]
        except Exception as exc:
            logger.warning(
                "Recompaction after source delete failed for page %s with %s",
                page.id,
                type(exc).__name__,
            )
            code = exc.default_code if isinstance(exc, ApiError) else "internal_error"
            summary["failed_pages"].append({"slug": page.slug, "error_code": code.upper()})
            continue
        if created:
            summary["wiki_page_ids"].append(str(page.id))
            summary["proposals_created"] += 1
    return summary


def remove_orphan_pages(page_ids: list[str], mode: str, source_title: str) -> None:
    """원문 삭제로 인용할 원문이 하나도 남지 않은 문서를 정리한다 (docs/SPEC.md §4.4-4).

    `hide`는 이력을 남기고 빈 버전을 만들어 목록에서 뺀다. `purge`는 문서와 그 이력
    (버전·인용·제안)과 그 문서를 인용한 챗 기록까지 지운다. `delete_source` 트랜잭션 안에서 부른다.
    """
    pages = WikiPage.objects.select_for_update().filter(pk__in=page_ids)
    if mode == "purge":
        for page in pages:
            Proposal.objects.filter(wiki_page=page).delete()
            # 완전 삭제만 위키 이력 불변(ImmutableQuerySet)을 비켜 간다 (AGENTS.md §6.2 예외)
            models.QuerySet.delete(WikiCitation.objects.filter(wiki_version__wiki_page=page))
            models.QuerySet.delete(WikiVersion.objects.filter(wiki_page=page))
            # 색인에서 섹션을 지운다. 문서가 없으면 `_page_sections`가 빈 목록을 돌려준다
            transaction.on_commit(partial(_reindex, page.pk))
            page.delete()
        purged = {str(pk) for pk in page_ids}
        ChatLog.objects.filter(
            pk__in=[
                log.pk
                for log in ChatLog.objects.exclude(citations_json=None).only("citations_json")
                if any(str(c.get("wiki_page_id")) in purged for c in log.citations_json)
            ]
        ).delete()
        return
    for page in pages:
        current = current_version(page)
        # 남겨 두면 숨긴 문서를 수락으로 다시 채운다
        Proposal.objects.filter(wiki_page=page, status=Proposal.Status.PENDING).update(
            status=Proposal.Status.REJECTED
        )
        category = (current.metadata_json or {}).get("category")
        create_version(
            page,
            schema_id=current.schema_id,
            # 목록은 본문이 빈 문서를 숨긴다. 직접 편집은 빈 본문을 받지 않는다(400)
            body_md="",
            sentences=[],
            citations=[],
            metadata={"category": category} if category else {},
            change_summary=f"삭제한 원문 「{source_title}」 말고는 인용한 원문이 없어 문서를 비움",
            author_type=WikiVersion.AuthorType.USER,
            skip_unchanged=False,
        )


def _propose_empty_page(page: WikiPage, current: WikiVersion, change_summary: str) -> dict:
    """남은 근거가 없는 문서를 빈 본문으로 바꾸는 compaction 제안. 수락 경로는 다른 제안과 같다."""
    with transaction.atomic():
        locked = WikiPage.objects.select_for_update().get(pk=page.pk)
        if current_version(locked).id != current.id:
            raise VersionConflict()
        category = (current.metadata_json or {}).get("category")
        proposal = _replace_pending_proposal(
            locked,
            current,
            # 본문에는 H1을 쓰지 않는다. 제목은 WikiPage.title이 따로 갖는다
            after_body_md="",
            sentences=[],
            citations=[],
            metadata={"category": category} if category else {},
            schema_id=str(current.schema_id),
            change_summary=change_summary,
        )
    return {
        "wiki_page_id": str(page.id),
        "base_version_no": current.version_no,
        "proposal_id": str(proposal.id),
        "chunks_used": 0,
        "unchanged": False,
    }
