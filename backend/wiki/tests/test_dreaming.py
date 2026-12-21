import hashlib
import pathlib
import re
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from collector.models import SourceChunk, SourceDocument, SourceVersion, Topic
from search_rag import contracts
from wiki import llm
from wiki.compaction import compact_page, linked_source_chunks
from wiki.compiler import mock
from wiki.compiler.output import (
    LlmCitation,
    LlmDreamingOp,
    LlmDreamingResult,
    LlmDreamingUpdate,
)
from wiki.errors import CitationVerificationFailed
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.review.services import decide_proposal
from wiki.services import (
    _check_op,
    _new_chunks,
    run_dreaming,
    save_user_edit,
    select_sources,
)
from wiki.versions import citations_of, current_version

SOURCES = pathlib.Path(__file__).resolve().parents[2] / "seeds" / "sources"
PAGE_IDS = {
    "rag": "00000006-0000-4000-8000-000000000001",
    "hybrid-search": "00000006-0000-4000-8000-000000000004",
    "chunking": "00000006-0000-4000-8000-000000000005",
}
NOT_RELEVANT = LlmDreamingResult(relevant=False, updates=[], new_pages=[])


@pytest.fixture
def demo(db):
    call_command("loaddata", "demo", verbosity=0)


def _add_source(name):
    """시드 원문 파일을 수집기처럼 문단 단위 청크로 적재한다."""
    text = (SOURCES / name).read_text(encoding="utf-8")
    title = text.splitlines()[0].lstrip("# ")
    document = SourceDocument.objects.create(source_type="text", external_id=name, title=title)
    version = SourceVersion.objects.create(
        document=document,
        version_no=1,
        content_hash=hashlib.sha256(text.encode()).hexdigest(),
        body_md=text,
    )
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    for i, paragraph in enumerate(paragraphs, 1):
        SourceChunk.objects.create(
            source_version=version, locator=f"p{i}", body_text=paragraph, ordinal=i
        )
    return version


def _chunk(version, ordinal=2):
    return SourceChunk.objects.get(source_version=version, ordinal=ordinal)


def _sentence(text):
    return text.split(". ")[0].rstrip(".") + "."


def _op(op, version, sentence_id=None, section_title=None):
    chunk = _chunk(version)
    quote = _sentence(chunk.body_text)
    return LlmDreamingOp(
        op=op,
        sentence_id=sentence_id,
        section_title=section_title,
        text="" if op == "delete" else quote,
        citations=[LlmCitation(source_chunk_id=str(chunk.id), quote_text=quote)],
    )


def _update(slug, *ops):
    return LlmDreamingResult(
        relevant=True,
        updates=[LlmDreamingUpdate(slug=slug, change_summary=f"{slug} 갱신", ops=list(ops))],
        new_pages=[],
    )


def _fake(monkeypatch, settings, responses):
    """원문 제목별 LLM 응답. 후보 검색은 응답이 가리키는 문서를 돌려준다."""
    settings.USE_MOCK_LLM = False

    def search(query, top_k=5, mode="hybrid"):
        for title, response in responses.items():
            if title in query and response.relevant:
                return [{"wiki_page_id": PAGE_IDS[u.slug]} for u in response.updates]
        return []

    def invoke(messages, schema):
        title = re.search(r"^## 새 원문: (.*)$", messages[1][1], re.M).group(1)
        return next(r for key, r in responses.items() if key in title)

    monkeypatch.setattr(contracts, "search_wiki", search)
    monkeypatch.setattr(llm, "invoke_structured", invoke)


def test_select_skips_cited_and_processed_sources(demo):
    reinforce = _add_source("03-reinforce-hybrid-rrf.md")

    assert [v.id for v in select_sources()] == [reinforce.id]

    Job.objects.create(
        job_type="dreaming",
        input_hash="x",
        status="succeeded",
        result_summary={"source_version_ids": [str(reinforce.id)]},
    )
    assert select_sources() == []


def test_select_picks_only_latest_version_of_each_document(demo):
    """문서별 최신 버전만 고른다(PG 전용 DISTINCT ON을 대신한 공용 서브쿼리, SQLite 회귀)."""
    v1 = _add_source("03-reinforce-hybrid-rrf.md")
    v2 = SourceVersion.objects.create(
        document=v1.document, version_no=2, content_hash="b" * 64, body_md=v1.body_md
    )
    other = _add_source("05-noise-cafe-review.md")

    assert {v.id for v in select_sources()} == {v2.id, other.id}


def test_add_is_applied_and_replace_becomes_conflict_proposal(
    demo, monkeypatch, settings, django_capture_on_commit_callbacks, reindex_calls
):
    reinforce = _add_source("03-reinforce-hybrid-rrf.md")
    conflict = _add_source("04-conflict-chunk-size.md")
    _add_source("05-noise-cafe-review.md")
    _fake(
        monkeypatch,
        settings,
        {
            "RRF": _update("hybrid-search", _op("add", reinforce, section_title="개요")),
            "청크 크기": _update("chunking", _op("replace", conflict, sentence_id="s1")),
            "카페": NOT_RELEVANT,
        },
    )

    with django_capture_on_commit_callbacks(execute=True):
        summary = run_dreaming()

    hybrid = WikiPage.objects.get(slug="hybrid-search")
    v2 = WikiVersion.objects.get(wiki_page=hybrid, version_no=2)
    proposal = Proposal.objects.get()
    assert summary["sources_read"] == 3
    assert (summary["pages_updated"], summary["proposals_created"]) == (1, 1)
    assert summary["wiki_version_ids"] == [str(v2.id)]
    v1 = WikiVersion.objects.get(wiki_page=hybrid, version_no=1)
    assert v2.author_type == "llm"
    assert v2.sentences_json[:-1] == v1.sentences_json
    assert v2.sentences_json[-1]["sentence_id"] == f"s{len(v1.sentences_json) + 1}"
    assert reindex_calls == [PAGE_IDS["hybrid-search"]]
    assert proposal.reason == "conflict" and proposal.status == "pending"
    assert proposal.wiki_page.slug == "chunking" and proposal.base_version.version_no == 1
    assert proposal.candidate_json["before_text"] == proposal.base_version.sentences_json[0]["text"]
    assert {"op", "sentence_id", "section_title", "change_summary"} <= set(proposal.candidate_json)


def test_add_with_delete_on_one_page_applies_add_first_and_bases_proposal_on_it(
    demo, monkeypatch, settings
):
    reinforce = _add_source("03-reinforce-hybrid-rrf.md")
    _fake(
        monkeypatch,
        settings,
        {"RRF": _update("hybrid-search", _op("add", reinforce), _op("delete", reinforce, "s1"))},
    )

    run_dreaming()

    v2 = WikiVersion.objects.get(wiki_page__slug="hybrid-search", version_no=2)
    proposal = Proposal.objects.get()
    assert v2.author_type == "llm"
    assert proposal.reason == "delete" and proposal.base_version == v2
    assert proposal.candidate_json["before_text"] == v2.sentences_json[0]["text"]
    assert proposal.candidate_json["after_text"] == ""


def test_user_edited_page_auto_applies_add_and_routes_patches_by_sentence(
    demo, monkeypatch, settings
):
    """직접 편집한 문서도 add는 자동 반영하고, 고친 문장을 겨눈 패치만 user_edited 제안이다."""
    page = WikiPage.objects.get(slug="hybrid-search")
    v1 = WikiVersion.objects.get(wiki_page=page, version_no=1)
    edited = "사용자가 직접 고친 하이브리드 검색 설명 문장이다."
    save_user_edit(page.id, 1, v1.body_md.replace(v1.sentences_json[2]["text"], edited))
    v2 = WikiVersion.objects.get(wiki_page=page, version_no=2)
    reinforce = _add_source("03-reinforce-hybrid-rrf.md")
    _fake(
        monkeypatch,
        settings,
        {
            "RRF": _update(
                "hybrid-search",
                _op("add", reinforce, section_title="개념"),
                _op("replace", reinforce, sentence_id="s3"),
                _op("replace", reinforce, sentence_id="s5"),
                _op("delete", reinforce, sentence_id="s6"),
            )
        },
    )

    summary = run_dreaming()

    v3 = WikiVersion.objects.get(wiki_page=page, version_no=3)
    assert summary["pages_updated"] == 1 and v3.author_type == "llm"
    # 고친 문장과 그 출처는 글자·플래그 그대로 남고, 새 문장 하나만 붙는다
    before = {s["sentence_id"]: s for s in v2.sentences_json}
    after = {s["sentence_id"]: s for s in v3.sentences_json}
    assert before["s3"] == {"sentence_id": "s3", "text": edited, "user_edited": True}
    assert {sid: after[sid] for sid in before} == before
    assert set(after) - set(before) == {"s8"} and after["s8"]["user_edited"] is False
    assert citations_of(v2) <= citations_of(v3)
    reasons = {
        p.candidate_json["sentence_id"]: p.reason for p in Proposal.objects.filter(wiki_page=page)
    }
    assert reasons == {"s3": "user_edited", "s5": "conflict", "s6": "delete"}
    assert set(Proposal.objects.values_list("base_version", flat=True)) == {v3.id}


def test_forged_source_is_left_for_next_run(demo, monkeypatch, settings):
    reinforce = _add_source("03-reinforce-hybrid-rrf.md")
    conflict = _add_source("04-conflict-chunk-size.md")
    forged = _op("add", conflict)
    forged.citations[0].quote_text = "원문 어디에도 없는 위조된 인용문입니다."
    _fake(
        monkeypatch,
        settings,
        {
            "RRF": _update("hybrid-search", _op("add", reinforce)),
            "청크 크기": _update("chunking", forged),
        },
    )

    summary = run_dreaming()

    assert summary["source_version_ids"] == [str(reinforce.id)]
    assert summary["failed_source_version_ids"] == [str(conflict.id)]
    assert WikiPage.objects.get(slug="chunking").current_version_no == 1
    Job.objects.create(
        job_type="dreaming", input_hash="x", status="succeeded", result_summary=summary
    )
    assert [v.id for v in select_sources()] == [conflict.id]


def test_all_sources_failing_raises_domain_error(demo, monkeypatch, settings):
    conflict = _add_source("04-conflict-chunk-size.md")
    forged = _op("add", conflict)
    forged.citations[0].quote_text = "원문 어디에도 없는 위조된 인용문입니다."
    _fake(monkeypatch, settings, {"청크 크기": _update("chunking", forged)})

    with pytest.raises(CitationVerificationFailed):
        run_dreaming()


def test_mock_dreaming_adds_first_sentence_to_top_candidate(demo, monkeypatch):
    _add_source("03-reinforce-hybrid-rrf.md")
    hits = [{"wiki_page_id": PAGE_IDS["hybrid-search"]}]
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": hits)

    summary = run_dreaming()

    assert summary["pages_updated"] == 1
    assert WikiPage.objects.get(slug="hybrid-search").current_version_no == 2


@pytest.mark.parametrize("bypass", [True, False])
def test_dreaming_endpoint_requires_internal_token(db, settings, bypass):
    settings.DEV_BYPASS_AUTH = bypass
    settings.INTERNAL_API_TOKEN = "internal-test-token"

    missing = APIClient().post("/api/internal/dreaming/run/")
    wrong = APIClient().post("/api/internal/dreaming/run/", HTTP_X_INTERNAL_TOKEN="틀린-토큰")

    for response in (missing, wrong):
        assert response.status_code == 401
        assert response.json() == {
            "error_code": "UNAUTHORIZED",
            "message": "유효한 내부 인증 토큰이 필요합니다.",
            "detail": {},
        }


def test_dreaming_endpoint_starts_once_and_job_is_readable_with_token(db, settings):
    settings.DEV_BYPASS_AUTH = False
    settings.INTERNAL_API_TOKEN = "internal-test-token"
    client = APIClient(HTTP_X_INTERNAL_TOKEN="internal-test-token")

    first = client.post("/api/internal/dreaming/run/")
    second = client.post("/api/internal/dreaming/run/")
    job = client.get(f"/api/jobs/{first.json()['job_id']}/")

    assert first.status_code == 202 and first.json()["job_type"] == "dreaming"
    assert second.json()["job_id"] == first.json()["job_id"]
    assert job.status_code == 200
    assert APIClient().get(f"/api/jobs/{first.json()['job_id']}/").status_code == 401


def test_ui_dreaming_endpoint_starts_with_authenticated_user(db, settings):
    settings.DEV_BYPASS_AUTH = True
    response = APIClient().post("/api/wiki/dreaming/run/")
    assert response.status_code == 202 and response.json()["job_type"] == "dreaming"


def test_op_text_with_adjacent_markers_is_cleaned_and_bracket_ending_is_rejected():
    chunk_texts = {"c1": "RRF는 순위만으로 두 검색 결과를 결합한다."}
    citation = [LlmCitation(source_chunk_id="c1", quote_text="RRF는 순위만으로 두 검색 결과를")]
    adjacent = LlmDreamingOp(
        op="add",
        sentence_id=None,
        section_title="## C# 기초",
        text="RRF는 순위만으로 결합한다[^1][^2].",
        citations=citation,
    )
    bracket = LlmDreamingOp(
        op="add",
        sentence_id=None,
        section_title=None,
        text="자세한 원리는 [[rag|RAG]]",
        citations=citation,
    )

    assert _check_op(adjacent, set(), chunk_texts) == []
    assert adjacent.text == "RRF는 순위만으로 결합한다." and adjacent.section_title == "C# 기초"
    assert _check_op(bracket, set(), chunk_texts) != []


def test_proposal_records_its_source_so_a_crashed_run_does_not_repeat_it(
    demo, monkeypatch, settings
):
    conflict = _add_source("04-conflict-chunk-size.md")
    _fake(
        monkeypatch,
        settings,
        {"청크 크기": _update("chunking", _op("replace", conflict, sentence_id="s1"))},
    )

    run_dreaming()

    assert Proposal.objects.get().candidate_json["source_version_id"] == str(conflict.id)
    assert select_sources() == []


def test_unprocessed_earlier_version_does_not_hide_paragraphs(demo):
    v1 = _add_source("03-reinforce-hybrid-rrf.md")
    v2 = SourceVersion.objects.create(
        document=v1.document, version_no=2, content_hash="b" * 64, body_md=v1.body_md
    )
    for chunk in SourceChunk.objects.filter(source_version=v1):
        SourceChunk.objects.create(
            source_version=v2,
            locator=chunk.locator,
            body_text=chunk.body_text,
            ordinal=chunk.ordinal,
        )

    assert len(_new_chunks(v2, set())) == SourceChunk.objects.filter(source_version=v1).count()
    assert _new_chunks(v2, {str(v1.id)}) == []


def test_topic_collected_source_is_dreamed_like_any_other(demo, monkeypatch, settings):
    topic = Topic.objects.create(keyword="하이브리드 검색", channel="news")
    version = _add_source("03-reinforce-hybrid-rrf.md")
    SourceDocument.objects.filter(pk=version.document_id).update(
        topic=topic, source_type="topic_auto"
    )
    hits = [{"wiki_page_id": PAGE_IDS["hybrid-search"]}]
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": hits)

    summary = run_dreaming()

    hybrid = WikiPage.objects.get(slug="hybrid-search")
    assert summary["source_version_ids"] == [str(version.id)]
    settings.DEV_BYPASS_AUTH = True
    latest = APIClient().get(f"/api/wiki/pages/{hybrid.id}/versions/").json()["results"]
    assert latest[0]["version_no"] == 2
    assert [s["title"] for s in latest[0]["sources"]] == [version.document.title]


def test_target_sentence_removed_during_llm_call_leaves_source_for_next_run(
    demo, monkeypatch, settings
):
    conflict = _add_source("04-conflict-chunk-size.md")
    responses = {"청크 크기": _update("chunking", _op("replace", conflict, sentence_id="s1"))}
    _fake(monkeypatch, settings, responses)
    answer = llm.invoke_structured

    def edit_then_answer(messages, schema):
        # 사용자가 LLM 응답을 기다리는 동안 s1을 지운다
        page = WikiPage.objects.get(slug="chunking")
        v1 = WikiVersion.objects.get(wiki_page=page, version_no=1)
        body = v1.body_md.replace(v1.sentences_json[0]["text"] + "[^1]", "")
        save_user_edit(page.pk, 1, body)
        return answer(messages, schema)

    monkeypatch.setattr(llm, "invoke_structured", edit_then_answer)

    with pytest.raises(ValueError):
        run_dreaming()

    assert Proposal.objects.count() == 0
    assert [v.id for v in select_sources()] == [conflict.id]


def test_new_pages_use_latest_succeeded_compile_schema_else_concept_preset(demo):
    # pk가 시드보다 앞서고 revision이 높은 같은 이름의 개정판이 있어도 시드 프리셋을 쓴다
    WikiSchema.objects.create(
        id="00000005-0000-4000-8000-000000000000",
        name="개념 위키",
        mode="preset",
        revision=2,
        rules_json={},
    )
    assert run_dreaming()["schema_id"] == "00000005-0000-4000-8000-000000000001"

    now = timezone.now()
    jobs = (
        ("compile", 2, "succeeded", 3),
        ("compile", 3, "succeeded", 2),
        ("compile", 1, "failed", 1),
        ("dreaming", 2, "succeeded", 0),  # Dreaming 요약에도 schema_id가 있다
    )
    for job_type, schema_no, status, ago in jobs:
        Job.objects.create(
            job_type=job_type,
            input_hash=str(schema_no),
            status=status,
            result_summary={"schema_id": f"00000005-0000-4000-8000-00000000000{schema_no}"},
            finished_at=now - timedelta(minutes=ago),
        )

    assert run_dreaming()["schema_id"] == "00000005-0000-4000-8000-000000000003"


RAG_NOTE_DOC = "00000002-0000-4000-8000-000000000001"  # rag·chunking·embedding이 인용


def _note_v2(edit):
    """시드 원문 「RAG 스터디 노트」 v1을 문단마다 `edit`으로 고쳐 v2를 만든다. None이면 지운다."""
    v1 = SourceVersion.objects.get(document_id=RAG_NOTE_DOC, version_no=1)
    paragraphs = [
        text
        for chunk in SourceChunk.objects.filter(source_version=v1).order_by("ordinal")
        if (text := edit(chunk.ordinal, chunk.body_text)) is not None
    ]
    body = "\n\n".join(paragraphs)
    v2 = SourceVersion.objects.create(
        document_id=RAG_NOTE_DOC,
        version_no=2,
        content_hash=hashlib.sha256(body.encode()).hexdigest(),
        body_md=body,
    )
    for i, paragraph in enumerate(paragraphs, 1):
        SourceChunk.objects.create(
            source_version=v2, locator=f"p{i}", body_text=paragraph, ordinal=i
        )
    return v2


def _linked_texts(slug, processed=frozenset()):
    page = WikiPage.objects.get(slug=slug)
    sources = linked_source_chunks(current_version(page), processed)
    return {chunk.body_text for _, chunks in sources for chunk in chunks}


def test_source_v2_edit_and_delete_reach_every_citing_page(demo, monkeypatch):
    """v2에서 고치고 지운 문단을 인용한 문서는 검색에 안 걸려도 빠짐없이 재구성 제안을 받는다."""
    v1_texts = dict(
        SourceChunk.objects.filter(source_version__document_id=RAG_NOTE_DOC).values_list(
            "ordinal", "body_text"
        )
    )

    def edit(ordinal, text):
        if ordinal == 5:  # embedding만 인용
            return None
        return text.replace("500토큰", "300토큰") if ordinal == 7 else text  # chunking만 인용

    v2 = _note_v2(edit)
    candidates = []

    def dreaming(document, chunks, pages):
        candidates.extend(page.slug for page in pages)
        return NOT_RELEVANT

    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": [])
    monkeypatch.setattr(mock, "dreaming_result", dreaming)

    summary = run_dreaming()

    # 검색이 아무것도 못 찾아도 v1을 인용 중인 문서는 모두 Dreaming 후보다
    assert set(candidates) == {"rag", "chunking", "embedding"}
    proposals = {p.wiki_page.slug: p for p in Proposal.objects.all()}
    # rag는 인용한 문단이 그대로라 재구성하지 않는다
    assert set(proposals) == {"chunking", "embedding"}
    assert summary["proposals_created"] == 2 and summary["pages_updated"] == 0
    v2_ids = {
        str(pk) for pk in SourceChunk.objects.filter(source_version=v2).values_list("pk", flat=True)
    }
    for proposal in proposals.values():
        cited = {c["source_chunk_id"] for c in proposal.candidate_json["citations"]}
        assert proposal.reason == "compaction" and proposal.status == "pending"
        assert cited and cited <= v2_ids
        assert proposal.base_version.version_no == proposal.wiki_page.current_version_no
        assert "RAG 스터디 노트" in proposal.candidate_json["change_summary"]
    # 고친 문단은 고친 판으로 이어지고, 지운 문단은 어디에도 남지 않으며 다른 문서로 새지 않는다
    edited = v1_texts[7].replace("500토큰", "300토큰")
    # (직접 부른 run_dreaming은 Job에 처리 목록을 남기지 않으므로 이번 실행분을 넘긴다)
    done = {str(v2.id)}
    chunking = _linked_texts("chunking", done)
    assert edited in chunking and v1_texts[7] not in chunking
    assert edited not in _linked_texts("embedding", done)
    assert all(v1_texts[5] not in _linked_texts(s, done) for s in ("rag", "chunking", "embedding"))


def test_source_v2_that_only_deletes_a_paragraph_still_proposes_recompaction(demo, monkeypatch):
    v2 = _note_v2(lambda ordinal, text: None if ordinal == 5 else text)
    calls = []
    monkeypatch.setattr(mock, "dreaming_result", lambda *args: calls.append(args))

    summary = run_dreaming()

    # 새 문단이 없어 Dreaming LLM은 부르지 않지만, 지운 문단을 인용한 문서는 재구성 제안을 받는다
    assert calls == [] and summary["source_version_ids"] == [str(v2.id)]
    proposal = Proposal.objects.get()
    assert (proposal.wiki_page.slug, proposal.reason) == ("embedding", "compaction")
    v2_ids = {
        str(pk) for pk in SourceChunk.objects.filter(source_version=v2).values_list("pk", flat=True)
    }
    assert {c["source_chunk_id"] for c in proposal.candidate_json["citations"]} <= v2_ids


def test_user_edit_citing_a_deleted_paragraph_is_left_to_review(demo, monkeypatch):
    """출처를 다시 검증할 수 있는 사용자 문장만 보존한다(출처 무결성 우선). 나머지는 Diff로 본다."""
    page = WikiPage.objects.get(slug="embedding")
    v1 = current_version(page)
    texts = {s["sentence_id"]: s["text"] for s in v1.sentences_json}
    kept, lost = "직접 고친 임베딩 정의 문장이다.", "직접 고친 거리 측정 문장이다."
    body = v1.body_md.replace(texts["s1"], kept).replace(texts["s4"], lost)  # s4만 5번 문단 인용
    save_user_edit(page.id, 1, body)
    _note_v2(lambda ordinal, text: None if ordinal == 5 else text)

    run_dreaming()

    after = Proposal.objects.get(wiki_page=page).candidate_json
    assert kept in after["after_body_md"] and lost not in after["after_body_md"]
    assert [s["text"] for s in after["sentences"] if s["user_edited"]] == [kept]


def test_compaction_before_dreaming_does_not_consume_the_unprocessed_v2(demo):
    """Dreaming 전 다듬기는 처리 전 v2로 인용을 옮기지 않아, 수락해도 v2가 Dreaming 대상이다."""
    v2 = _note_v2(lambda ordinal, text: text.replace("500토큰", "300토큰"))
    proposal_id = compact_page(PAGE_IDS["rag"])["proposal_id"]

    cited = {
        c["source_chunk_id"]
        for c in Proposal.objects.get(pk=proposal_id).candidate_json["citations"]
    }
    assert not cited & {
        str(pk) for pk in SourceChunk.objects.filter(source_version=v2).values_list("pk", flat=True)
    }
    decide_proposal(proposal_id, "accept")
    assert [v.id for v in select_sources()] == [v2.id]


def test_user_edit_citing_an_edited_paragraph_stays_protected(demo, monkeypatch):
    """인용 문단이 고쳐져도 인용 구간이 고친 판에 그대로 있으면 사용자 문장은 보존된다."""
    page = WikiPage.objects.get(slug="chunking")
    v1 = current_version(page)
    citation = next(
        c
        for c in WikiCitation.objects.filter(wiki_version=v1, source_chunk__ordinal=7)
        if "500" not in c.quote_text
    )
    original = next(
        s["text"] for s in v1.sentences_json if s["sentence_id"] == citation.sentence_id
    )
    edited = "직접 고친 청크 겹침 설명 문장이다."
    save_user_edit(page.id, 1, v1.body_md.replace(original, edited))
    _note_v2(lambda ordinal, text: text.replace("500토큰", "300토큰"))
    monkeypatch.setattr(mock, "dreaming_result", lambda *args: NOT_RELEVANT)

    run_dreaming()

    after = Proposal.objects.get(wiki_page=page).candidate_json
    assert edited in after["after_body_md"]
    assert [s["text"] for s in after["sentences"] if s["user_edited"]] == [edited]


def test_dreaming_resolves_short_aliases_for_updates_and_new_pages(demo, monkeypatch, settings):
    from wiki.compiler.output import LlmPage, LlmSentence

    link_body = "자세한 내용은 [공식 문서](https://example.com)를 참고하세요."
    text = f"# 링크 노트\n\n{link_body}\n\n짧은 메모"
    document = SourceDocument.objects.create(
        source_type="text", external_id="alias.md", title="링크 노트"
    )
    version = SourceVersion.objects.create(
        document=document,
        version_no=1,
        content_hash=hashlib.sha256(text.encode()).hexdigest(),
        body_md=text,
    )
    c1 = SourceChunk.objects.create(
        source_version=version, locator="p1", body_text=link_body, ordinal=1
    )
    SourceChunk.objects.create(
        source_version=version, locator="p2", body_text="짧은 메모", ordinal=2
    )
    settings.USE_MOCK_LLM = False
    seen = {}

    def search(query, top_k=5, mode="hybrid"):
        return [{"wiki_page_id": PAGE_IDS["hybrid-search"]}]

    def invoke(messages, schema):
        seen["prompt"] = messages[1][1]
        return LlmDreamingResult(
            relevant=True,
            updates=[
                LlmDreamingUpdate(
                    slug="hybrid-search",
                    change_summary="링크 보강",
                    ops=[
                        LlmDreamingOp(
                            op="add",
                            sentence_id=None,
                            section_title="개요",
                            text="공식 문서를 참고한다.",
                            citations=[
                                LlmCitation(
                                    source_chunk_id="c1",
                                    quote_text="자세한 내용은 공식 문서를 참고하세요.",
                                )
                            ],
                        )
                    ],
                )
            ],
            new_pages=[
                LlmPage(
                    title="짧은 노트",
                    slug="short-note",
                    change_summary="생성",
                    body_md="## 개요\n짧은 메모다.[^1]",
                    sentences=[
                        LlmSentence(
                            sentence_id="s1",
                            text="짧은 메모다.",
                            citations=[LlmCitation(source_chunk_id="c2", quote_text="짧은 메모")],
                        )
                    ],
                    category=None,
                )
            ],
        )

    monkeypatch.setattr(contracts, "search_wiki", search)
    monkeypatch.setattr(llm, "invoke_structured", invoke)

    summary = run_dreaming()

    assert "[chunk c1]" in seen["prompt"] and "[chunk c2]" in seen["prompt"]
    assert str(c1.id) not in seen["prompt"]
    assert summary["pages_updated"] == 1 and summary["pages_created"] == 1
    assert WikiPage.objects.get(slug="short-note").current_version_no == 1


def test_dreaming_repair_keeps_alias_and_logs_safe_rule_codes(demo, monkeypatch, settings, caplog):
    conflict = _add_source("04-conflict-chunk-size.md")
    secret_quote = "비밀원문청크인용은절대로로그에남으면안된다."
    bad_op = LlmDreamingOp(
        op="add",
        sentence_id=None,
        section_title="개요",
        text="잘못된 인용 문장이다.",
        citations=[LlmCitation(source_chunk_id="c1", quote_text=secret_quote)],
    )
    bad = LlmDreamingResult(
        relevant=True,
        updates=[
            LlmDreamingUpdate(slug="chunking", change_summary="갱신", ops=[bad_op]),
            LlmDreamingUpdate(slug="not-a-candidate", change_summary="오류", ops=[]),
        ],
        new_pages=[],
    )
    settings.USE_MOCK_LLM = False
    repair_prompts = []

    def search(query, top_k=5, mode="hybrid"):
        return [{"wiki_page_id": PAGE_IDS["chunking"]}]

    def invoke(messages, schema):
        if len(messages) > 2:
            repair_prompts.append(messages[-1][1])
        return bad

    monkeypatch.setattr(contracts, "search_wiki", search)
    monkeypatch.setattr(llm, "invoke_structured", invoke)

    with (
        caplog.at_level("WARNING", logger="wiki.services"),
        pytest.raises(CitationVerificationFailed),
    ):
        run_dreaming()

    assert repair_prompts and '"source_chunk_id": "c1"' in repair_prompts[0]
    assert "quote_mismatch" in caplog.text and "non_candidate_slug" in caplog.text
    assert secret_quote not in caplog.text
    assert str(conflict.id) in caplog.text


def test_refresh_tracked_sources_updates_changed_url_and_isolates_errors(demo, monkeypatch):
    from collector import services as collector_services
    from collector.ingest.extractors import extract_text_source

    ok_doc = SourceDocument.objects.create(
        source_type="url",
        external_id="url:https://example.com/ok",
        title="OK",
        original_url="https://example.com/ok",
    )
    SourceVersion.objects.create(
        document=ok_doc, version_no=1, content_hash="0" * 64, body_md="기존 내용"
    )
    bad_doc = SourceDocument.objects.create(
        source_type="url",
        external_id="url:https://example.com/bad",
        title="BAD",
        original_url="https://example.com/bad",
    )
    SourceVersion.objects.create(
        document=bad_doc, version_no=1, content_hash="1" * 64, body_md="실패 문서"
    )

    def fake_extract(url, title=None):
        from dataclasses import replace

        if "bad" in url:
            raise RuntimeError("network down")
        draft = extract_text_source(title=title, text="새로 바뀐 충분한 원문 문장이다.")
        return replace(
            draft,
            source_type=SourceDocument.SourceType.URL,
            external_id=ok_doc.external_id,
            original_url=url,
        )

    monkeypatch.setattr(collector_services, "extract_url_source", fake_extract)

    first = collector_services.refresh_tracked_sources(include_urls=True)
    second = collector_services.refresh_tracked_sources(include_urls=True)

    assert first == {"local_updated": 0, "url_updated": 1}
    assert second == {"local_updated": 0, "url_updated": 0}
    assert SourceVersion.objects.filter(document=ok_doc).count() == 2


def test_partial_recompaction_failure_retries_only_failed_page(demo, monkeypatch):
    def edit(ordinal, text):
        if ordinal == 5:
            return None
        return text.replace("500토큰", "300토큰") if ordinal == 7 else text

    v2 = _note_v2(edit)
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": [])
    monkeypatch.setattr(mock, "dreaming_result", lambda *args: NOT_RELEVANT)

    from wiki import services as wiki_services

    embedding_id = str(WikiPage.objects.get(slug="embedding").id)
    real_compact = wiki_services.compact_page
    calls = []
    failed_once = False

    def fail_embedding_once(page_id, **kwargs):
        nonlocal failed_once
        calls.append(str(page_id))
        if str(page_id) == embedding_id and not failed_once:
            failed_once = True
            raise RuntimeError("transient llm error")
        return real_compact(page_id, **kwargs)

    monkeypatch.setattr(wiki_services, "compact_page", fail_embedding_once)
    first = run_dreaming()
    Job.objects.create(
        job_type="dreaming", input_hash="m95", status="succeeded", result_summary=first
    )

    assert Proposal.objects.filter(wiki_page__slug="chunking", reason="compaction").count() == 1
    assert Proposal.objects.filter(wiki_page__slug="embedding", reason="compaction").count() == 0

    calls.clear()
    run_dreaming()

    # 이미 대기 제안이 있는 chunking은 건너뛰고 실패했던 embedding만 다시 재구성한다
    assert calls == [embedding_id]
    assert Proposal.objects.filter(wiki_page__slug="embedding", reason="compaction").count() == 1
    assert Proposal.objects.filter(wiki_page__slug="chunking", reason="compaction").count() == 1
    assert str(v2.id) in first["source_version_ids"]


def test_rejected_recompaction_proposal_is_not_regenerated(demo, monkeypatch):
    _note_v2(lambda ordinal, text: text.replace("500토큰", "300토큰") if ordinal == 7 else text)
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": [])
    monkeypatch.setattr(mock, "dreaming_result", lambda *args: NOT_RELEVANT)

    first = run_dreaming()
    Job.objects.create(
        job_type="dreaming", input_hash="m95", status="succeeded", result_summary=first
    )
    proposals = Proposal.objects.filter(reason="compaction")
    assert proposals.count() >= 1
    for proposal in proposals:
        decide_proposal(proposal.id, "reject")
    created = proposals.count()

    from wiki import services as wiki_services

    calls = []
    monkeypatch.setattr(wiki_services, "compact_page", lambda *a, **k: calls.append(a))
    run_dreaming()

    assert calls == []
    assert Proposal.objects.filter(reason="compaction").count() == created


def test_recompaction_supersedes_duplicate_patch_proposal_for_same_v2(demo, monkeypatch):
    v2 = _note_v2(
        lambda ordinal, text: text.replace("500토큰", "300토큰") if ordinal == 7 else text
    )
    changed_chunk = SourceChunk.objects.get(source_version=v2, ordinal=7)
    quote = _sentence(changed_chunk.body_text)

    def dreaming(document, chunks, pages):
        return LlmDreamingResult(
            relevant=True,
            updates=[
                LlmDreamingUpdate(
                    slug="chunking",
                    change_summary="충돌 패치",
                    ops=[
                        LlmDreamingOp(
                            op="replace",
                            sentence_id="s1",
                            section_title=None,
                            text=quote,
                            citations=[
                                LlmCitation(source_chunk_id=str(changed_chunk.id), quote_text=quote)
                            ],
                        )
                    ],
                )
            ],
            new_pages=[],
        )

    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": [])
    monkeypatch.setattr(mock, "dreaming_result", dreaming)

    summary = run_dreaming()

    pending = list(Proposal.objects.filter(wiki_page__slug="chunking", status="pending"))
    rejected = list(Proposal.objects.filter(wiki_page__slug="chunking", status="rejected"))
    assert len(pending) == 1 and pending[0].reason == "compaction"
    assert len(rejected) == 1 and rejected[0].reason == "conflict"
    assert summary["proposals_created"] == 1


def test_dreaming_candidates_capped_at_max_limit(demo, monkeypatch):
    from wiki import services as wiki_services

    v1 = SourceVersion.objects.get(document_id=RAG_NOTE_DOC, version_no=1)
    chunk = SourceChunk.objects.filter(source_version=v1).order_by("ordinal").first()
    # 시드 위키 3건에 더해 7건을 추가해 총 10건이 v1을 인용하게 만든다
    schema = WikiSchema.objects.first()
    for i in range(7):
        page = WikiPage.objects.create(slug=f"extra-{i}", title=f"Extra {i}", current_version_no=1)
        version = WikiVersion.objects.create(
            wiki_page=page,
            version_no=1,
            schema=schema,
            body_md=f"## 개요\n추가 문서 {i}다.[^1]",
            sentences_json=[
                {"sentence_id": "s1", "text": f"추가 문서 {i}다.", "user_edited": False}
            ],
            metadata_json={},
            author_type=WikiVersion.AuthorType.LLM,
        )
        WikiCitation.objects.create(
            wiki_version=version,
            sentence_id="s1",
            source_chunk=chunk,
            quote_text=chunk.body_text[:20],
        )
    v2 = _note_v2(
        lambda ordinal, text: text.replace("500토큰", "300토큰") if ordinal == 7 else text
    )
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": [])

    candidates, _ = wiki_services._candidates(
        v2, list(SourceChunk.objects.filter(source_version=v2))
    )

    assert len(candidates) == wiki_services.MAX_DREAMING_CANDIDATES
