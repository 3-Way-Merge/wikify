import pytest
from django.core.management import call_command
from django.db import transaction
from langchain_core.exceptions import OutputParserException

from wiki import llm
from wiki.compaction import hide_page
from wiki.compiler import mock
from wiki.compiler.output import LlmCompileResult
from wiki.compiler.service import compile_sources, load_sources
from wiki.errors import CitationVerificationFailed, LlmOutputInvalid
from wiki.models import WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.services import save_user_edit
from wiki.versions import create_version, current_version

DOC_IDS = ["00000002-0000-4000-8000-000000000001", "00000002-0000-4000-8000-000000000002"]
SCHEMA_ID = "00000005-0000-4000-8000-000000000001"


@pytest.fixture
def demo(db):
    call_command("loaddata", "demo", verbosity=0)


def _counts():
    return WikiPage.objects.count(), WikiVersion.objects.count(), WikiCitation.objects.count()


def _mock_output():
    return mock.compile_result(load_sources(DOC_IDS), {"sections": ["개요"]})


def _fake_llm(monkeypatch, *responses):
    """실제 LLM 경로에서 응답을 차례대로 돌려준다. 예외면 그대로 낸다."""
    monkeypatch.setattr("django.conf.settings.USE_MOCK_LLM", False)
    calls = iter(responses)

    def invoke(messages, schema):
        response = next(calls)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(llm, "invoke_structured", invoke)


def test_mock_compile_creates_cited_pages_and_reindexes_each(
    demo, django_capture_on_commit_callbacks, reindex_calls
):
    with django_capture_on_commit_callbacks(execute=True):
        summary = compile_sources(DOC_IDS, SCHEMA_ID)

    pages = WikiPage.objects.filter(pk__in=summary["wiki_page_ids"])
    assert summary["sources_read"] == 2
    assert summary["pages_created"] == 2 and summary["failed_pages"] == []
    assert summary["schema_id"] == SCHEMA_ID
    assert sorted(reindex_calls) == sorted(summary["wiki_page_ids"])
    for page in pages:
        version = WikiVersion.objects.get(wiki_page=page, version_no=1)
        assert version.author_type == "llm" and str(version.schema_id) == SCHEMA_ID
        assert [s["sentence_id"] for s in version.sentences_json] == ["s1", "s2", "s3"]
        for citation in WikiCitation.objects.filter(wiki_version=version):
            assert citation.quote_text in citation.source_chunk.body_text


def test_same_input_again_creates_no_new_version(demo):
    compile_sources(DOC_IDS, SCHEMA_ID)
    before = _counts()

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert _counts() == before
    assert summary["pages_created"] == 0 and summary["pages_updated"] == 0


def test_existing_titles_in_body_become_links(demo):
    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    bodies = WikiVersion.objects.filter(wiki_page_id__in=summary["wiki_page_ids"])
    assert any("[[" in v.body_md for v in bodies)


def test_forged_quote_fails_after_one_repair_and_keeps_wiki(demo, monkeypatch):
    forged = _mock_output()
    forged.pages[0].sentences[0].citations[
        0
    ].quote_text = "원문에 없는 위조 인용문입니다만 충분히 깁니다."
    forged.pages = forged.pages[:1]
    _fake_llm(monkeypatch, forged, forged)
    before = _counts()

    with pytest.raises(CitationVerificationFailed):
        compile_sources(DOC_IDS, SCHEMA_ID)

    assert _counts() == before


def test_compile_logs_first_pass_repaired_and_failed_counts(demo, monkeypatch, caplog):
    output = _mock_output()
    good = output.pages[1].model_copy(deep=True)
    output.pages[1].sentences[0].citations[
        0
    ].quote_text = "원문에 없는 위조 인용문입니다만 충분히 깁니다."
    _fake_llm(monkeypatch, output, LlmCompileResult(pages=[good]))

    with caplog.at_level("INFO", logger="wiki.compiler.service"):
        compile_sources(DOC_IDS, SCHEMA_ID)

    assert "Compile verification first_pass=1 repaired=1 failed=0" in caplog.text


def test_one_bad_page_is_reported_and_good_page_is_saved(demo, monkeypatch):
    output = _mock_output()
    output.pages[1].slug = "Bad Slug"
    _fake_llm(monkeypatch, output, LlmCompileResult(pages=[output.pages[1]]))

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 1
    assert summary["failed_pages"] == [{"slug": "Bad Slug", "error_code": "LLM_OUTPUT_INVALID"}]


def test_duplicate_slug_after_failed_copy_is_not_saved(demo, monkeypatch):
    # SPEC §8.1: 같은 응답의 같은 slug는 둘째부터 실패다. 첫째가 실패했다고 둘째로 대신하지 않는다
    output = _mock_output()
    duplicate = output.pages[0].model_copy(deep=True)
    forged = "원문에 없는 위조 인용문입니다만 충분히 깁니다."
    output.pages[0].sentences[0].citations[0].quote_text = forged
    output.pages.insert(1, duplicate)
    _fake_llm(monkeypatch, output, LlmCompileResult(pages=[]))

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 1
    assert summary["failed_pages"] == [
        {"slug": duplicate.slug, "error_code": "CITATION_VERIFICATION_FAILED"}
    ]
    assert not WikiPage.objects.filter(slug=duplicate.slug).exists()


def test_broken_second_copy_of_a_slug_does_not_drop_the_first(demo, monkeypatch):
    output = _mock_output()
    first, other = (p.model_dump() for p in output.pages)
    broken = {"slug": first["slug"], "title": first["title"]}
    # 수리 응답을 주지 않으므로 수리를 부르면 테스트가 실패한다
    _fake_llm(monkeypatch, LlmCompileResult.model_validate({"pages": [first, broken, other]}))

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 2
    assert summary["failed_pages"] == []


def test_broken_llm_output_twice_fails_and_keeps_wiki(demo, monkeypatch):
    class _BrokenModel:
        def with_structured_output(self, schema, method):
            assert method == "json_schema"  # 도구 강제를 못 받는 모델에서도 구조화 출력
            return self

        def invoke(self, messages):
            raise OutputParserException("not json")

    monkeypatch.setattr("django.conf.settings.USE_MOCK_LLM", False)
    monkeypatch.setattr(llm, "init_chat_model", lambda *a, **k: _BrokenModel())
    before = _counts()

    with pytest.raises(LlmOutputInvalid):
        compile_sources(DOC_IDS, SCHEMA_ID)

    assert _counts() == before


def test_page_edited_while_llm_runs_is_skipped_as_version_conflict(demo, monkeypatch):
    output = _mock_output()
    output.pages[0].slug = "rag"

    def edit_then_answer(messages, schema):
        WikiPage.objects.filter(slug="rag").update(current_version_no=2)
        return output

    monkeypatch.setattr("django.conf.settings.USE_MOCK_LLM", False)
    monkeypatch.setattr(llm, "invoke_structured", edit_then_answer)

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert {"slug": "rag", "error_code": "VERSION_CONFLICT"} in summary["failed_pages"]
    assert not WikiVersion.objects.filter(wiki_page__slug="rag", version_no=3).exists()


def test_user_edited_page_is_not_overwritten_until_it_is_hidden(demo, monkeypatch):
    output = _mock_output()
    output.pages[0].slug = "rag"
    monkeypatch.setattr("django.conf.settings.USE_MOCK_LLM", False)
    monkeypatch.setattr(llm, "invoke_structured", lambda messages, schema: output)
    page = WikiPage.objects.get(slug="rag")
    memo = "직접 적은 메모"
    save_user_edit(page.pk, 1, f"{current_version(page).body_md}\n\n{memo}")

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert {"slug": "rag", "error_code": "USER_EDITED"} in summary["failed_pages"]
    page.refresh_from_db()
    assert page.current_version_no == 2 and memo in current_version(page).body_md

    # 숨긴(본문이 빈) 문서는 지킬 본문이 없으므로 새 버전으로 다시 보인다 (docs/SPEC.md §4.4-4)
    with transaction.atomic():
        hide_page(page, current_version(page), change_summary="숨김", author_type="user")
    compile_sources(DOC_IDS, SCHEMA_ID)
    page.refresh_from_db()
    assert page.current_version_no == 4 and current_version(page).body_md
    # 되살린 본문은 LLM이 썼으므로 다음 컴파일이 다시 고칠 수 있다
    assert not page.user_edited
    assert compile_sources(DOC_IDS, SCHEMA_ID)["failed_pages"] == []


def test_prompt_contains_selected_schema_sections(demo, monkeypatch):
    seen = {}

    def capture(messages, schema):
        seen["text"] = "\n".join(content for _, content in messages)
        return _mock_output()

    monkeypatch.setattr("django.conf.settings.USE_MOCK_LLM", False)
    monkeypatch.setattr(llm, "invoke_structured", capture)

    compile_sources(DOC_IDS, SCHEMA_ID)

    assert "핵심 원리" in seen["text"]
    assert "[chunk c1]" in seen["text"]
    assert "00000004-0000-4000-8000-000001000002" not in seen["text"]


def test_compile_resolves_short_chunk_alias_and_logs_safe_reasons(demo, monkeypatch, caplog):
    sources = load_sources(DOC_IDS)
    chunks_flat = [c for _, chunks in sources for c in chunks]
    id_to_alias = {str(c.id): f"c{i}" for i, c in enumerate(chunks_flat, 1)}
    output = _mock_output()
    output.pages = output.pages[:1]
    for sentence in output.pages[0].sentences:
        for cite in sentence.citations:
            cite.source_chunk_id = id_to_alias[cite.source_chunk_id]
    _fake_llm(monkeypatch, output)

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 1
    page = WikiPage.objects.get(pk=summary["wiki_page_ids"][0])
    assert WikiCitation.objects.filter(wiki_version__wiki_page=page).exists()

    # 알 수 없는 별칭은 CITATION_VERIFICATION_FAILED로 분류되고 수리 프롬프트는 c1을 유지한다
    bad = output.model_copy(deep=True)
    bad.pages[0].sentences[0].citations[0].source_chunk_id = "c99"
    seen = []

    def capture_repair(messages, schema):
        seen.append(messages[-1][1])
        return bad

    monkeypatch.setattr("django.conf.settings.USE_MOCK_LLM", False)
    monkeypatch.setattr(llm, "invoke_structured", capture_repair)
    with (
        caplog.at_level("WARNING", logger="wiki.compiler.service"),
        pytest.raises(CitationVerificationFailed),
    ):
        compile_sources(DOC_IDS, SCHEMA_ID)

    assert "unknown_chunk" in caplog.text
    assert "c1" in seen[0] and "c99" in seen[1]

    # 위조 인용문 원문은 경고 로그에 남지 않는다
    secret_quote = "비밀원문문장이절대로로그에남으면안된다."
    forged = output.model_copy(deep=True)
    forged.pages[0].sentences[0].citations[0].quote_text = secret_quote
    caplog.clear()
    _fake_llm(monkeypatch, forged, forged)
    with (
        caplog.at_level("WARNING", logger="wiki.compiler.service"),
        pytest.raises(CitationVerificationFailed),
    ):
        compile_sources(DOC_IDS, SCHEMA_ID)

    assert "quote_mismatch" in caplog.text
    assert secret_quote not in caplog.text


def test_page_missing_keys_does_not_block_valid_page(demo, monkeypatch):
    good = _mock_output().pages[0].model_dump()
    broken = {"title": "깨진 문서", "slug": "broken", "change_summary": "x", "body_md": "x"}
    response = LlmCompileResult.model_validate({"pages": [good, broken]})
    _fake_llm(monkeypatch, response, LlmOutputInvalid())

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 1
    assert summary["failed_pages"] == [{"slug": "broken", "error_code": "LLM_OUTPUT_INVALID"}]


def test_failed_repair_keeps_pages_that_already_passed(demo, monkeypatch):
    output = _mock_output()
    output.pages[1].sentences[0].citations[0].quote_text = "원문 어디에도 없는 위조 인용문입니다."
    _fake_llm(monkeypatch, output, LlmOutputInvalid())

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 1
    assert summary["failed_pages"][0]["error_code"] == "CITATION_VERIFICATION_FAILED"


def test_link_flattening_that_creates_a_marker_fails_the_page(demo, monkeypatch):
    output = _mock_output()
    output.pages = output.pages[:1]
    page = output.pages[0]
    # 마지막 문장 안에 없는 slug 링크를 한 번 더 감싸 두면, 표시제목으로 풀 때 [^7]이 생긴다
    page.body_md = page.body_md.replace("[^3]", " [[[ghost|^7]]] 덧붙임.[^3]")
    _fake_llm(monkeypatch, output, output)

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 0
    assert summary["failed_pages"] == [
        {"slug": page.slug, "error_code": "CITATION_VERIFICATION_FAILED"}
    ]
    assert not WikiPage.objects.filter(slug=page.slug).exists()


def test_link_flattening_failure_does_not_abort_valid_sibling_page(demo, monkeypatch):
    output = _mock_output()
    bad, good = output.pages[0], output.pages[1]
    bad.body_md = bad.body_md.replace("[^3]", " [[[ghost|^7]]] 덧붙임.[^3]")
    _fake_llm(monkeypatch, output, output)

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 1
    assert summary["failed_pages"] == [
        {"slug": bad.slug, "error_code": "CITATION_VERIFICATION_FAILED"}
    ]
    assert not WikiPage.objects.filter(slug=bad.slug).exists()
    assert WikiPage.objects.filter(slug=good.slug).exists()


def test_same_body_with_different_citation_creates_new_version(demo):
    page = WikiPage.objects.get(slug="rag")
    v1 = current_version(page)
    citations = [
        (c.sentence_id, str(c.source_chunk_id), c.quote_text)
        for c in WikiCitation.objects.filter(wiki_version=v1)
    ]
    sid, chunk_id, _quote = citations[0]
    other = WikiCitation.objects.exclude(source_chunk_id=chunk_id).first()
    changed = [(sid, str(other.source_chunk_id), other.quote_text), *citations[1:]]
    common = {
        "schema_id": v1.schema_id,
        "body_md": v1.body_md,
        "sentences": v1.sentences_json,
        "metadata": v1.metadata_json,
        "change_summary": "출처 교체",
        "author_type": "proposal_accept",
    }

    assert create_version(page, citations=citations, **common) is None
    assert create_version(page, citations=changed, **common).version_no == 2


def test_category_outside_schema_is_dropped_on_save(demo, monkeypatch):
    output = _mock_output()
    first, second = output.pages
    first.category, second.category = "검색", "스키마에 없는 분류"
    _fake_llm(monkeypatch, output)

    compile_sources(DOC_IDS, SCHEMA_ID)

    pages = {p.slug: p for p in WikiPage.objects.filter(slug__in=[first.slug, second.slug])}
    assert current_version(pages[first.slug]).metadata_json == {
        "category": "검색",
        "title": first.title,
    }
    assert current_version(pages[second.slug]).metadata_json == {"title": second.title}
    assert WikiSchema.objects.filter(pk=SCHEMA_ID).exists()


def test_onboarding_requires_collected_versions(demo):
    from wiki.errors import VersionConflict

    with pytest.raises(VersionConflict):
        compile_sources(DOC_IDS, SCHEMA_ID, ["stale"])


def _set_depth(depth):
    schema = WikiSchema.objects.get(pk=SCHEMA_ID)
    WikiSchema.objects.filter(pk=SCHEMA_ID).update(
        rules_json={**schema.rules_json, "summary_depth": depth}
    )


def test_enriched_saves_supplement_apart_from_cited_body(demo, settings):
    from rest_framework.test import APIClient

    from search_rag.contracts import _page_sections

    settings.DEV_BYPASS_AUTH = True
    _set_depth("enriched")

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    page = WikiPage.objects.get(pk=summary["wiki_page_ids"][0])
    version = current_version(page)
    assert "모의 보충 설명" in version.metadata_json["supplement_md"]
    assert "보충" not in version.body_md
    body = APIClient().get(f"/api/wiki/pages/{page.id}/").json()
    assert body["version"]["metadata_json"] == version.metadata_json
    sections = _page_sections(str(page.id))
    assert sections and not any("보충" in s["content"] for s in sections)


def test_enriched_still_fails_on_uncited_body_line(demo, monkeypatch):
    _set_depth("enriched")
    output = LlmCompileResult(pages=_mock_output().pages[:1])
    output.pages[0].body_md += "\n원문에 없는 출처 없는 줄"
    output.pages[0].supplement_md = "보충"
    _fake_llm(monkeypatch, output, output)
    before = _counts()

    with pytest.raises(CitationVerificationFailed):
        compile_sources(DOC_IDS, SCHEMA_ID)

    assert _counts() == before


def test_enriched_supplement_drops_every_marker(demo, monkeypatch):
    _set_depth("enriched")
    output = _mock_output()
    texts = ["BM25는 순위 함수다.[^1][^2]", "[공식 문서 [^1]](https://example.com)"]
    for p, text in zip(output.pages, texts, strict=True):
        p.supplement_md = text
    _fake_llm(monkeypatch, output)

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    saved = {
        current_version(p).metadata_json["supplement_md"]
        for p in WikiPage.objects.filter(pk__in=summary["wiki_page_ids"])
    }
    assert saved == {"BM25는 순위 함수다.", "[공식 문서 ](https://example.com)"}


def test_supplement_is_dropped_unless_enriched(demo, monkeypatch):
    output = _mock_output()
    for p in output.pages:
        p.supplement_md = "균형 모드에서 LLM이 보낸 보충"
    _fake_llm(monkeypatch, output)

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    for page in WikiPage.objects.filter(pk__in=summary["wiki_page_ids"]):
        assert "supplement_md" not in current_version(page).metadata_json


def test_supplement_key_is_required_in_schema_but_may_be_missing():
    from wiki.compiler.output import LlmPage

    assert "supplement_md" in LlmPage.model_json_schema()["required"]
    page = {"title": "t", "slug": "t", "change_summary": "", "body_md": "", "sentences": []}
    assert LlmPage.model_validate({**page, "category": None}).supplement_md == ""


def test_supplement_carries_over_edit_and_rollback_but_not_hidden(demo):
    from wiki.review.services import rollback

    _set_depth("enriched")
    page = WikiPage.objects.get(pk=compile_sources(DOC_IDS, SCHEMA_ID)["wiki_page_ids"][0])
    supplement = current_version(page).metadata_json["supplement_md"]

    page = save_user_edit(page.id, 1, current_version(page).body_md + "\n\n사용자 메모")
    assert current_version(page).metadata_json["supplement_md"] == supplement
    with transaction.atomic():
        hide_page(page, current_version(page), change_summary="숨김", author_type="user")
    page.refresh_from_db()
    assert "supplement_md" not in current_version(page).metadata_json

    page = rollback(page.id, 2)
    assert current_version(page).metadata_json["supplement_md"] == supplement
