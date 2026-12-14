"""문서 다듬기·재구성 (Re-compile / Compaction) 서비스 (docs/SPEC.md §8.2).

일상 Dreaming의 문장 단위 패치가 누적되어 문서가 길어지거나 일관성이 떨어졌을 때,
연결된 원문 청크들을 바탕으로 문서 하나를 한 번에 재구성하되 자동 반영하지 않고
출처 코드 검증 + Diff 비교용 `Proposal(reason="compaction", op="compact")`로 만든다.
"""

import hashlib
import json

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404

from collector.models import SourceChunk, SourceDocument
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
from wiki.sentences import build_sentences
from wiki.versions import citations_of, current_version, relations_of


def linked_source_chunks(version: WikiVersion) -> list[tuple[SourceDocument, list[SourceChunk]]]:
    """현재 위키 버전의 `WikiCitation`에 연결된 원문 청크를 원문 문서별로 모아 돌려준다."""
    chunk_ids = list(
        WikiCitation.objects.filter(wiki_version=version)
        .values_list("source_chunk_id", flat=True)
        .distinct()
    )
    if not chunk_ids:
        return []
    chunks = (
        SourceChunk.objects.filter(pk__in=chunk_ids)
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
    return list(grouped.values())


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


def start_compaction(page_id, schema_id=None) -> Job:
    """문서 다듬기(Compaction) 비동기 Job을 시작한다. 같은 기준 버전의 활성 Job은 재사용한다."""
    page = get_object_or_404(WikiPage, pk=page_id)
    current = current_version(page)
    if not linked_source_chunks(current):
        raise CompactionNotReady()
    resolved_schema_id = str(schema_id or current.schema_id)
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
    messages, page, current, sources, rules: dict, retry: bool = True
) -> LlmCompileResult:
    if settings.USE_MOCK_LLM:
        return mock.compaction_result(page, current, sources, rules)
    try:
        return llm.invoke_structured(messages, LlmCompileResult)
    except LlmOutputInvalid:
        if not retry:
            raise
        return llm.invoke_structured(messages, LlmCompileResult)


def _validate_single(
    result: LlmCompileResult, target_slug: str, chunk_texts: dict[str, str]
) -> tuple[CompileOutput | None, list[tuple[dict, list[str]]]]:
    """대상 문서 1개에 대해 구조·slug 일치·출처 무결성을 코드로 검증한다."""
    passed: dict[str, CompileOutput] = {}
    failed = check_pages(result, chunk_texts, passed)
    if target_slug in passed:
        return passed[target_slug], []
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


def compact_page(page_id, schema_id=None) -> dict:
    """연결된 원문 청크로 문서 하나를 재구성하고 출처 검증 뒤 compaction Proposal을 만든다."""
    page = get_object_or_404(WikiPage, pk=page_id)
    current = current_version(page)
    sources = linked_source_chunks(current)
    if not sources:
        raise CompactionNotReady()
    schema = WikiSchema.objects.get(pk=schema_id or current.schema_id)
    rules = schema.rules_json
    chunk_texts = {str(c.id): c.body_text for _, chunks in sources for c in chunks}
    all_pages = list(WikiPage.objects.order_by("title", "id"))
    messages = prompt.build_compaction_messages(rules, page, current, sources, all_pages)

    result = _generate(messages, page, current, sources, rules)
    compiled, repair_items = _validate_single(result, page.slug, chunk_texts)
    if compiled is None:
        repair = prompt.build_repair_messages(messages, repair_items, prompt.COMPACT_REPAIR)
        try:
            repaired = _generate(repair, page, current, sources, rules, retry=False)
        except LlmOutputInvalid:
            repaired = LlmCompileResult(pages=[])
        compiled, _ = _validate_single(repaired, page.slug, chunk_texts)
    if compiled is None:
        raise CitationVerificationFailed()

    codes: dict[str, str] = {}
    bodies = _final_bodies({page.slug: compiled}, codes)
    if page.slug not in bodies:
        raise CitationVerificationFailed()
    final_body = bodies[page.slug]
    sentences = build_sentences(final_body)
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
    relation_types = {r["type"] for r in rules.get("relation_types", [])}
    page_ids = {slug: str(pk) for slug, pk in WikiPage.objects.values_list("slug", "id")}
    relations = [
        {"target_page_id": page_ids[r.target_slug], "relation_type": r.relation_type}
        for r in compiled.relations
        if r.relation_type in relation_types
        and r.target_slug in page_ids
        and r.target_slug != page.slug
    ]
    metadata = {"category": compiled.category} if compiled.category in category_names else {}

    with transaction.atomic():
        locked = WikiPage.objects.select_for_update().get(pk=page.pk)
        latest = current_version(locked)
        if latest.id != current.id:
            raise VersionConflict()
        same_citations = citations_of(latest) == {
            (c["sentence_id"], c["source_chunk_id"], c["quote_text"]) for c in citations
        }
        same_relations = relations_of(latest) == {
            (r["target_page_id"], r["relation_type"]) for r in relations
        }
        existing_category = (latest.metadata_json or {}).get("category")
        if (
            latest.body_md == final_body
            and same_citations
            and same_relations
            and existing_category == metadata.get("category")
        ):
            return {
                "wiki_page_id": str(locked.id),
                "base_version_no": latest.version_no,
                "proposal_id": None,
                "chunks_used": len(chunk_texts),
                "unchanged": True,
            }
        # 같은 문서에 대기 중인 이전 compaction 제안이 있으면 최신 재구성으로 대체한다
        Proposal.objects.filter(
            wiki_page=locked,
            status=Proposal.Status.PENDING,
            reason=Proposal.Reason.COMPACTION,
        ).update(status=Proposal.Status.REJECTED)
        proposal = Proposal.objects.create(
            wiki_page=locked,
            base_version=latest,
            reason=Proposal.Reason.COMPACTION,
            candidate_json={
                "op": "compact",
                "before_text": latest.body_md,
                "after_text": final_body,
                "before_body_md": latest.body_md,
                "after_body_md": final_body,
                "sentences": sentences,
                "citations": citations,
                "relations": relations,
                "metadata": metadata,
                "schema_id": str(schema.id),
                "change_summary": compiled.change_summary or f"{locked.title} 문서 다듬기",
                "versions_since_compaction": versions_since_compaction(locked, latest),
            },
        )
    return {
        "wiki_page_id": str(page.id),
        "base_version_no": current.version_no,
        "proposal_id": str(proposal.id),
        "chunks_used": len(chunk_texts),
        "unchanged": False,
    }
