"""문서 다듬기·재구성 (Re-compile / Compaction) 서비스 (docs/SPEC.md §8.2).

일상 Dreaming의 문장 단위 패치가 누적되어 문서가 길어지거나 일관성이 떨어졌을 때,
연결된 원문 청크들을 바탕으로 문서 하나를 한 번에 재구성하되 자동 반영하지 않고
출처 코드 검증 + Diff 비교용 `Proposal(reason="compaction", op="compact")`로 만든다.
"""

import hashlib
import json
import logging
from difflib import SequenceMatcher

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404

from collector.models import SourceChunk, SourceDocument, SourceVersion
from config.exceptions import ApiError
from wiki import credentials, llm
from wiki.compiler import mock, prompt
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
from wiki.sentences import build_sentences
from wiki.versions import citations_of, current_version

logger = logging.getLogger(__name__)

# 인용 문단이 원문 새 버전에서 사라졌을 때, 이만큼 비슷한 새 문단을 그 문단을 고친 판으로 본다
SUCCESSOR_RATIO = 0.5


def linked_source_chunks(version: WikiVersion) -> list[tuple[SourceDocument, list[SourceChunk]]]:
    """현재 위키 버전의 `WikiCitation`에 연결된 원문 청크를 원문 문서별로 모아 돌려준다.

    삭제해 숨긴 원문(`archived_at`)의 청크는 뺀다. 재구성 결과가 그 원문을 다시 인용하지 않게 한다.
    원문의 이전 버전 청크는 최신 버전 청크로 바꾼다(`_latest_chunks`).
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
    return [
        (doc, chunks) for doc, cited in grouped.values() if (chunks := _latest_chunks(doc, cited))
    ]


def _latest_chunks(document: SourceDocument, cited: list[SourceChunk]) -> list[SourceChunk]:
    """인용한 청크를 원문 최신 버전의 같은 본문 청크로 바꾼다.

    인용한 문단이 최신 버전에 없으면, 새로 생긴 문단 중 가장 비슷한 문단(`SUCCESSOR_RATIO` 이상)을
    그 문단의 고친 판으로 보고 대신 넣는다. 비슷한 문단이 없으면 지운 문단이라 뺀다. `local_file`은
    사용자가 시작한 컴파일로만 LLM에 보내므로(ADR 0004) 컴파일하지 않은 새 버전으로 바꾸지 않는다.
    """
    latest = SourceVersion.objects.filter(document=document).order_by("-version_no").first()
    if document.source_type == "local_file" or all(c.source_version_id == latest.id for c in cited):
        return cited

    def norm(text: str) -> str:
        return " ".join(text.split())

    cited_texts = {norm(c.body_text) for c in cited}
    old_texts = {
        norm(text)
        for text in SourceChunk.objects.filter(
            source_version_id__in={c.source_version_id for c in cited} - {latest.id}
        ).values_list("body_text", flat=True)
    }
    chunks = list(SourceChunk.objects.filter(source_version=latest).order_by("ordinal"))
    added = [c for c in chunks if norm(c.body_text) not in old_texts]
    successors = set()
    for gone in cited_texts - {norm(c.body_text) for c in chunks}:
        ratio, pk = max(
            (
                (SequenceMatcher(None, gone, norm(c.body_text), autojunk=False).ratio(), c.pk)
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


def _protected_sentences(current: WikiVersion, chunk_texts: dict[str, str]) -> list[dict]:
    """재구성 결과에 글자 그대로 남아야 하는 사용자 수정 문장(`user_edited=True`)과 그 출처.

    출처는 같은 본문의 입력 청크로 옮긴다. 인용 문단이 최신 원문에서 바뀌었거나 지워졌거나
    숨긴 원문이라 옮길 청크가 없으면, 출처를 검증할 수 없으므로 보존 대상에서 뺀다.
    """
    edited = {s["sentence_id"]: s["text"] for s in current.sentences_json if s.get("user_edited")}
    if not edited:
        return []
    by_text = {" ".join(text.split()): cid for cid, text in chunk_texts.items()}
    kept: dict[str, list[dict]] = {}
    for c in WikiCitation.objects.filter(
        wiki_version=current, sentence_id__in=edited
    ).select_related("source_chunk"):
        chunk_id = by_text.get(" ".join(c.source_chunk.body_text.split()))
        if chunk_id:
            kept.setdefault(c.sentence_id, []).append(
                {"source_chunk_id": chunk_id, "quote_text": c.quote_text}
            )
    return [{"text": text, "citations": kept[sid]} for sid, text in edited.items() if sid in kept]


def _validate_single(
    result: LlmCompileResult,
    target_slug: str,
    chunk_texts: dict[str, str],
    protected: list[dict],
) -> tuple[CompileOutput | None, list[tuple[dict, list[str]]]]:
    """대상 문서 1개에 대해 구조·slug 일치·출처 무결성·사용자 수정 문장 보존을 코드로 검증한다."""
    passed: dict[str, CompileOutput] = {}
    failed = check_pages(result, chunk_texts, passed)
    if target_slug in passed:
        compiled = passed[target_slug]
        texts = {" ".join(s["text"].split()) for s in build_sentences(compiled.body_md)}
        missing = [p["text"] for p in protected if " ".join(p["text"].split()) not in texts]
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


def compact_page(page_id, schema_id=None, change_summary: str | None = None) -> dict:
    """연결된 원문 청크로 문서 하나를 재구성하고 출처 검증 뒤 compaction Proposal을 만든다.

    `change_summary`를 주면 LLM이 쓴 요약 대신 제안에 싣는다(원문 삭제에 따른 재구성 사유).
    인용한 원문이 모두 삭제(숨김)되어 남은 청크가 없으면 LLM 없이 빈 본문 제안을 만든다.
    """
    page = get_object_or_404(WikiPage, pk=page_id)
    current = current_version(page)
    sources = linked_source_chunks(current)
    if not sources:
        if not WikiCitation.objects.filter(wiki_version=current).exists():
            raise CompactionNotReady()
        return _propose_empty_page(
            page, current, change_summary or "인용한 원문이 모두 삭제되어 본문을 비움"
        )
    schema = WikiSchema.objects.get(pk=_resolve_schema_id(current, schema_id))
    rules = schema.rules_json
    chunk_texts = {str(c.id): c.body_text for _, chunks in sources for c in chunks}
    protected = _protected_sentences(current, chunk_texts)
    all_pages = list(WikiPage.objects.order_by("title", "id"))
    messages = prompt.build_compaction_messages(rules, page, current, sources, all_pages, protected)

    result = _generate(messages, page, current, sources, rules, protected)
    compiled, repair_items = _validate_single(result, page.slug, chunk_texts, protected)
    if compiled is None:
        repair = prompt.build_repair_messages(messages, repair_items, prompt.COMPACT_REPAIR)
        try:
            repaired = _generate(repair, page, current, sources, rules, protected, retry=False)
        except LlmOutputInvalid:
            repaired = LlmCompileResult(pages=[])
        compiled, _ = _validate_single(repaired, page.slug, chunk_texts, protected)
    if compiled is None:
        raise CitationVerificationFailed()

    bodies = _final_bodies({page.slug: compiled}, {})
    if page.slug not in bodies:
        raise CitationVerificationFailed()
    final_body = bodies[page.slug]
    # 문장 번호는 새로 매겨지므로 사용자 수정 표시는 텍스트로 이어받는다
    kept_texts = {" ".join(p["text"].split()) for p in protected}
    sentences = [
        {**s, "user_edited": " ".join(s["text"].split()) in kept_texts}
        for s in build_sentences(final_body)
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
