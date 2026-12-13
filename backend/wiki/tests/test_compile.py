import pytest
from django.core.management import call_command
from langchain_core.exceptions import OutputParserException

from wiki import llm
from wiki.compiler import mock
from wiki.compiler.output import CompiledRelation, LlmCompileResult
from wiki.compiler.service import compile_sources, load_sources
from wiki.errors import CitationVerificationFailed, LlmOutputInvalid
from wiki.models import WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.versions import create_version, current_version, relations_of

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


def test_prompt_contains_selected_schema_sections(demo, monkeypatch):
    seen = {}

    def capture(messages, schema):
        seen["text"] = "\n".join(content for _, content in messages)
        return _mock_output()

    monkeypatch.setattr("django.conf.settings.USE_MOCK_LLM", False)
    monkeypatch.setattr(llm, "invoke_structured", capture)

    compile_sources(DOC_IDS, SCHEMA_ID)

    assert "핵심 원리" in seen["text"] and "00000004-0000-4000-8000-000001000002" in seen["text"]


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
    # 마지막 문장 안에 없는 slug 링크를 한 번 더 감싸 두면, 표시제목으로 풀 때 [7]이 생긴다
    page.body_md = page.body_md.replace("[3]", " [[[ghost|7]]] 덧붙임.[3]")
    _fake_llm(monkeypatch, output, output)

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 0
    assert summary["failed_pages"] == [
        {"slug": page.slug, "error_code": "CITATION_VERIFICATION_FAILED"}
    ]
    assert not WikiPage.objects.filter(slug=page.slug).exists()


def test_same_body_with_different_citation_creates_new_version(demo):
    page = WikiPage.objects.get(slug="rag")
    v1 = current_version(page)
    citations = [
        (c.sentence_id, str(c.source_chunk_id), c.quote_text)
        for c in WikiCitation.objects.filter(wiki_version=v1)
    ]
    sid, chunk_id, quote = citations[0]
    other = WikiCitation.objects.exclude(source_chunk_id=chunk_id).first()
    changed = [(sid, str(other.source_chunk_id), other.quote_text), *citations[1:]]
    common = dict(
        schema_id=v1.schema_id,
        body_md=v1.body_md,
        sentences=v1.sentences_json,
        relations=set(),
        metadata=v1.metadata_json,
        change_summary="출처 교체",
        author_type="proposal_accept",
    )

    assert create_version(page, citations=citations, **common) is None
    assert create_version(page, citations=changed, **common).version_no == 2


def test_relations_and_category_outside_schema_are_dropped_on_save(demo, monkeypatch):
    # 고정 3종이 아니라 스키마의 relation_types와 대조하는지 보려고 contrasts를 뺀다
    schema = WikiSchema.objects.get(pk=SCHEMA_ID)
    rules = schema.rules_json
    rules["relation_types"] = [r for r in rules["relation_types"] if r["type"] != "contrasts"]
    schema.save()
    output = _mock_output()
    first, second = output.pages
    first.category, second.category = "검색", "스키마에 없는 분류"
    first.relations = [
        CompiledRelation(target_slug=second.slug, relation_type="prerequisite"),  # 같은 Job
        CompiledRelation(target_slug="rag", relation_type="broader"),
        CompiledRelation(target_slug="rag", relation_type="contrasts"),  # 스키마에 없는 유형
        CompiledRelation(target_slug="ghost", relation_type="broader"),  # 없는 문서
        CompiledRelation(target_slug=first.slug, relation_type="prerequisite"),  # 자기 자신
    ]
    _fake_llm(monkeypatch, output)

    compile_sources(DOC_IDS, SCHEMA_ID)

    pages = {p.slug: p for p in WikiPage.objects.filter(slug__in=[first.slug, second.slug, "rag"])}
    saved = current_version(pages[first.slug])
    assert relations_of(saved) == {
        (str(pages[second.slug].id), "prerequisite"),
        (str(pages["rag"].id), "broader"),
    }
    assert saved.metadata_json == {"category": "검색"}
    assert current_version(pages[second.slug]).metadata_json == {}
