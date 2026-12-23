"""F06 컴파일 서비스: 원문 → LLM(또는 Mock) → 출처 검증 → 위키 버전 저장 (docs/SPEC.md §8.1)."""

import hashlib
import json
import logging
import re
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from pydantic import ValidationError

from collector.models import SourceChunk, SourceDocument, SourceVersion
from wiki import credentials, llm
from wiki.compiler import mock, prompt
from wiki.compiler.links import link_titles, title_terms
from wiki.compiler.output import CompileOutput, LlmCompileResult
from wiki.errors import CitationVerificationFailed, LlmOutputInvalid, VersionConflict
from wiki.jobs import start_job_once
from wiki.models import Job, WikiPage, WikiSchema, WikiVersion
from wiki.sentences import build_sentences
from wiki.validator.citations import summarize_errors, uncited_lines, verify_page
from wiki.versions import create_version, current_version, visible_pages

logger = logging.getLogger(__name__)

INVALID = "LLM_OUTPUT_INVALID"
UNVERIFIED = "CITATION_VERIFICATION_FAILED"
# shortcut: 프롬프트에 넣는 기존 문서 본문 수 상한,
# 위키가 커져 토큰이 넘치면 search_wiki 상위 문서로 고른다
MAX_RELATED_BODIES = 10


def start_compile(source_document_ids, schema_id, source_version_ids=None) -> Job:
    """컴파일 Job을 시작한다. 같은 입력의 Job이 대기·실행 중이면 그 Job을 돌려준다."""
    document_ids = [str(i) for i in source_document_ids]
    schema_id = str(schema_id)
    latest = SourceVersion.objects.filter(document_id__in=document_ids).values_list("document_id")
    versions = sorted(f"{d}:{n}" for d, n in latest.annotate(n=Max("version_no")))
    expected = sorted(map(str, source_version_ids or []))
    key = [schema_id, versions, expected, *credentials.chat_identity(), settings.USE_MOCK_LLM]
    input_hash = hashlib.sha256(json.dumps(key).encode()).hexdigest()
    return start_job_once(
        Job.JobType.COMPILE,
        input_hash,
        lambda: compile_sources(document_ids, schema_id, expected),
    )


def compile_sources(source_document_ids: list[str], schema_id: str, expected=None) -> dict:
    """선택한 원문의 최신 버전을 스키마 규칙대로 컴파일해 위키 문서를 만들거나 갱신한다.

    문서 단위로 출처를 검증하고, 실패한 문서만 1회 다시 쓰게 한다. 통과한 문서가 없으면
    `CitationVerificationFailed`를 내고 위키는 그대로 둔다.
    """
    schema = WikiSchema.objects.get(pk=schema_id)
    rules = schema.rules_json
    sources = load_sources(source_document_ids)
    if (
        expected
        and sorted(str(chunks[0].source_version_id) for _, chunks in sources if chunks) != expected
    ):
        raise VersionConflict()
    chunks_flat = [c for _, chunks in sources for c in chunks]
    chunk_texts = {str(c.id): c.body_text for c in chunks_flat}
    id_to_alias, alias_to_id = prompt.chunk_aliases(chunks_flat)
    pages = list(WikiPage.objects.order_by("title", "id"))
    # LLM을 기다리는 동안 들어온 직접 편집을 덮어쓰지 않도록 호출 전 버전을 기억한다
    snapshot = {p.slug: p.current_version_no for p in pages}
    messages = prompt.build_messages(
        rules, sources, pages, _related_bodies(pages, chunk_texts), id_to_alias=id_to_alias
    )

    passed: dict[str, CompileOutput] = {}
    failed = check_pages(
        _generate(messages, sources, rules),
        chunk_texts,
        passed,
        alias_to_id=alias_to_id,
        id_to_alias=id_to_alias,
    )
    first_pass = len(passed)
    retry = {slug: (raw, errors) for slug, raw, errors, _ in failed if slug not in passed}
    if retry:
        logger.info(
            "Compile verification failed on first pass, repairing slugs=%d reasons=%s",
            len(retry),
            summarize_errors([e for _, errs in retry.values() for e in errs]),
        )
        repair = prompt.build_repair_messages(messages, list(retry.values()))
        try:
            # 수리는 1번만 부른다. 실패해도 이미 통과한 문서는 저장한다
            repaired = _generate(repair, sources, rules, retry=False)
        except LlmOutputInvalid:
            repaired = LlmCompileResult(pages=[])
        repaired.pages = [raw for raw in repaired.pages if raw.slug in retry]
        repaired.invalid_pages = []
        failed += check_pages(
            repaired,
            chunk_texts,
            passed,
            alias_to_id=alias_to_id,
            id_to_alias=id_to_alias,
        )
    codes: dict[str, str] = {}
    unresolved_errors: dict[str, list[str]] = {}
    for slug, _, errors, code in failed:
        if slug not in passed:
            codes[slug] = code
            unresolved_errors[slug] = errors
    for slug, code in codes.items():
        logger.warning(
            "Compile verification failed slug=%s code=%s reasons=%s",
            slug,
            code,
            summarize_errors(unresolved_errors[slug]),
        )
    if not passed:
        raise CitationVerificationFailed()
    summary = save_pages(passed, snapshot, schema, codes)
    logger.info(
        "Compile verification first_pass=%d repaired=%d failed=%d",
        first_pass,
        len(passed) - first_pass,
        len(summary["failed_pages"]),
    )
    return {"sources_read": len(sources), **summary}


def load_sources(document_ids) -> list[tuple[SourceDocument, list[SourceChunk]]]:
    """원문 문서마다 최신 SourceVersion의 청크. 버전이 없거나 삭제해 숨긴 문서는 뺀다."""
    result = []
    for document in SourceDocument.objects.filter(
        pk__in=document_ids, archived_at__isnull=True
    ).order_by("collected_at", "id"):
        version = SourceVersion.objects.filter(document=document).order_by("-version_no").first()
        if version is not None:
            chunks = SourceChunk.objects.filter(source_version=version).order_by("ordinal")
            result.append((document, list(chunks)))
    return result


def _related_bodies(pages: list[WikiPage], chunk_texts: dict[str, str]) -> dict[str, str]:
    text = "\n".join(chunk_texts.values())
    related = {}
    for page in pages:
        if len(related) >= MAX_RELATED_BODIES:
            break
        if any(term in text for term in title_terms(page.title)):
            related[page.slug] = current_version(page).body_md
    return related


def _generate(messages, sources, rules: dict, retry: bool = True) -> LlmCompileResult:
    if settings.USE_MOCK_LLM:
        return mock.compile_result(sources, rules)
    try:
        return llm.invoke_structured(messages, LlmCompileResult)
    except LlmOutputInvalid:
        if not retry:
            raise
        return llm.invoke_structured(messages, LlmCompileResult)


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def check_pages(
    result: LlmCompileResult,
    chunk_texts,
    passed,
    alias_to_id: dict[str, str] | None = None,
    id_to_alias: dict[str, str] | None = None,
) -> list[tuple]:
    """통과한 문서는 `passed`에 넣는다. 실패한 문서는 (slug, 원본, 오류 목록, 에러 코드)로 낸다."""
    failed = []
    seen = set()
    for i, (raw, errors) in enumerate(result.invalid_pages):
        slug = raw.get("slug") if isinstance(raw, dict) else None
        slug = slug if isinstance(slug, str) else f"pages[{i}]"
        seen.add(slug)
        failed.append((slug, raw, errors, INVALID))
    for raw in result.pages:
        if raw.slug in seen or raw.slug in passed:
            # 같은 slug는 둘째부터 실패다. 첫째가 실패했으면 그 오류로 수리하므로 더 적지 않는다
            if raw.slug in passed:
                errors = ["같은 응답 안에서 slug가 중복됩니다."]
                failed.append((raw.slug, raw.model_dump(), errors, INVALID))
            continue
        seen.add(raw.slug)
        payload = raw.model_dump()
        unknown_errors = []
        for sentence in payload.get("sentences") or []:
            for citation in sentence.get("citations") or []:
                raw_cid = str(citation.get("source_chunk_id", ""))
                resolved = prompt.resolve_chunk_id(raw_cid, alias_to_id)
                if resolved in chunk_texts:
                    citation["source_chunk_id"] = resolved
                elif not _is_uuid(resolved):
                    unknown_errors.append(
                        f"{sentence.get('sentence_id')}: 입력 원문에 없는 source_chunk_id {raw_cid}"
                    )
        if unknown_errors:
            failed.append((raw.slug, raw.model_dump(), unknown_errors, UNVERIFIED))
            continue
        try:
            page = CompileOutput.model_validate(payload)
        except ValidationError as exc:
            errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
            failed.append((raw.slug, raw.model_dump(), errors, INVALID))
            continue
        errors = verify_page(page, chunk_texts, id_to_alias=id_to_alias)
        if errors:
            failed.append((raw.slug, raw.model_dump(), errors, UNVERIFIED))
        else:
            passed[page.slug] = page
    return failed


def _final_bodies(passed: dict[str, CompileOutput], codes: dict) -> dict[str, str]:
    """내부 링크를 넣은 최종 본문. 링크를 풀면서 출처 마커가 바뀐 문서는 실패로 뺀다.

    예: 없는 slug 링크 `[[[ghost|^7]]]`를 표시제목으로 풀면 검증하지 않은 마커 `[^7]`이 생긴다.
    """
    keep = dict(passed)
    # 원문 삭제로 비운 문서에는 새 링크를 걸지 않는다(목록에 없어 열 수 없다)
    existing = dict(visible_pages().values_list("slug", "title"))
    while True:
        titles = {**{slug: out.title for slug, out in keep.items()}, **existing}
        bodies = {slug: link_titles(out.body_md, titles, slug) for slug, out in keep.items()}
        broken = [
            slug
            for slug, body in bodies.items()
            if {s["sentence_id"] for s in build_sentences(body)}
            != {s.sentence_id for s in keep[slug].sentences}
            or bool(uncited_lines(body))
        ]
        if not broken:
            return bodies
        for slug in broken:
            logger.warning(
                "Post-link verification failed slug=%s reason=post_link_marker_broken", slug
            )
            codes[slug] = UNVERIFIED
            del keep[slug]


def save_pages(passed: dict[str, CompileOutput], snapshot, schema: WikiSchema, codes) -> dict:
    rules = schema.rules_json
    category_names = {c["name"] for c in rules.get("categories", [])}
    created, updated = 0, 0
    bodies = _final_bodies(passed, codes)
    with transaction.atomic():
        locked, new_slugs = {}, set()
        for slug in bodies:
            out = passed[slug]
            page = WikiPage.objects.select_for_update().filter(slug=slug).first()
            if page is None and slug not in snapshot:
                page = WikiPage.objects.create(slug=slug, title=out.title, current_version_no=0)
                new_slugs.add(slug)
            elif page is None or page.current_version_no != snapshot.get(slug):
                codes[slug] = "VERSION_CONFLICT"
                continue
            elif page.user_edited and current_version(page).body_md:
                # 직접 편집한 본문은 덮어쓰지 않는다(AGENTS.md §6.4). 숨긴 문서는 본문이 비어 있다
                codes[slug] = "USER_EDITED"
                continue
            locked[slug] = page
        for slug, page in locked.items():
            out = passed[slug]
            body = bodies[slug]
            sentences = build_sentences(body)
            cited = {s.sentence_id: s.citations for s in out.sentences}
            page.user_edited = False  # 되살린 문서의 새 본문은 LLM이 썼다
            metadata = {"category": out.category} if out.category in category_names else {}
            # 보충은 enriched에서만 받는다. 마커는 지워 출처가 있는 문장처럼 보이지 않게 한다
            supplement = re.sub(r"\[\^\d+\]", "", out.supplement_md).strip()
            if supplement and rules.get("summary_depth") == "enriched":
                metadata["supplement_md"] = supplement
            version = create_version(
                page,
                schema_id=schema.id,
                body_md=body,
                sentences=sentences,
                citations=[
                    (s["sentence_id"], str(c.source_chunk_id), c.quote_text)
                    for s in sentences
                    for c in cited[s["sentence_id"]]
                ],
                metadata=metadata,
                change_summary=out.change_summary,
                author_type=WikiVersion.AuthorType.LLM,
            )
            if slug in new_slugs:
                created += 1
            elif version is not None:
                updated += 1
    return {
        "pages_created": created,
        "pages_updated": updated,
        "wiki_page_ids": [str(page.id) for page in locked.values()],
        "failed_pages": [{"slug": slug, "error_code": code} for slug, code in codes.items()],
        "schema_id": str(schema.id),
    }
