import hashlib
import pathlib
import re
from datetime import timedelta
from difflib import SequenceMatcher

import pytest
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from collector.models import SourceChunk, SourceDocument, SourceVersion, Topic
from search_rag import contracts
from search_rag.models import ChatLog
from wiki import compaction, llm
from wiki.compaction import SUCCESSOR_RATIO, compact_page, hide_page, linked_source_chunks
from wiki.compiler import mock
from wiki.compiler.output import (
    LlmCitation,
    LlmDreamingOp,
    LlmDreamingResult,
    LlmDreamingUpdate,
)
from wiki.errors import CitationVerificationFailed, VersionConflict
from wiki.jobs import SOURCE_LOCK
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.review.services import decide_proposal, rollback
from wiki.sentences import build_sentences
from wiki.services import (
    _check_op,
    _new_chunks,
    run_dreaming,
    save_user_edit,
    select_sources,
)
from wiki.versions import citations_of, create_version, current_version, visible_pages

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

    assert first == {"local_updated": 0, "url_updated": 1, "notion_updated": 0}
    assert second == {"local_updated": 0, "url_updated": 0, "notion_updated": 0}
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


# ── 근거가 사라진 문서의 상태 전이 (docs/SPEC.md §4.2-6) ──────────────────────────────────
# 상태는 현재 버전에서만 읽는다: 보임(본문 있음) → 숨김 대기(빈 본문 + dreaming_orphan) →
# 숨김 확정(빈 본문, 표시 없음) | 완전 삭제(행 없음), 숨김에서 롤백하면 다시 보임.
# 시드 없이 격리된 테스트 DB에 합성 원문·문서만 만든다.


@pytest.fixture
def concept(db, monkeypatch):
    """Dreaming 새 문서용 프리셋 스키마. 새 문단은 어느 문서와도 관련 없다고 답한다."""
    monkeypatch.setattr(mock, "dreaming_result", lambda *args: NOT_RELEVANT)
    return WikiSchema.objects.create(
        name="개념 위키", mode="preset", revision=1, rules_json={"sections": ["개요"]}
    )


def _syn_version(document, version_no, paragraphs):
    body = "\n\n".join(paragraphs)
    version = SourceVersion.objects.create(
        document=document,
        version_no=version_no,
        content_hash=hashlib.sha256(body.encode()).hexdigest(),
        body_md=body,
    )
    for i, paragraph in enumerate(paragraphs, 1):
        SourceChunk.objects.create(
            source_version=version, locator=f"p{i}", body_text=paragraph, ordinal=i
        )
    return version


def _syn_source(key, paragraphs):
    document = SourceDocument.objects.create(
        source_type="text", external_id=f"syn-{key}", title=f"{key} 원문"
    )
    return document, _syn_version(document, 1, paragraphs)


def _syn_page(schema, slug, chunks):
    """청크 본문을 한 줄에 한 문장씩 그대로 인용하는 위키 문서 v1."""
    body = "## 개요\n" + "\n".join(f"{c.body_text}[^{n}]" for n, c in enumerate(chunks, 1))
    page = WikiPage.objects.create(slug=slug, title=f"{slug} 제목", current_version_no=0)
    with transaction.atomic():
        create_version(
            page,
            schema_id=schema.id,
            body_md=body,
            sentences=build_sentences(body),
            citations=[(f"s{n}", str(c.id), c.body_text) for n, c in enumerate(chunks, 1)],
            metadata={},
            change_summary="합성 v1",
            author_type=WikiVersion.AuthorType.LLM,
        )
    page.refresh_from_db()
    return page


def _dream():
    """Job 실행기처럼 성공한 Dreaming의 처리 목록을 Job에 남긴다(다음 실행의 처리됨 판정)."""
    summary = run_dreaming()
    Job.objects.create(
        job_type=Job.JobType.DREAMING,
        input_hash=hashlib.sha256(b"dreaming").hexdigest(),
        status=Job.Status.SUCCEEDED,
        result_summary=summary,
        finished_at=timezone.now(),
    )
    return summary


def _paragraphs(key):
    return [
        f"{key} 첫째 문단은 벡터 색인 구조를 자세히 설명한다.",
        f"{key} 둘째 문단은 인용되는 핵심 근거 문장이다.",
        f"{key} 셋째 문단은 검색 지연 시간을 기록한다.",
    ]


def _orphan_setup(concept, key="고아"):
    """둘째 문단만 인용한 문서와, 그 문단만 지운 원문 v2(다른 문단은 그대로)."""
    texts = _paragraphs(key)
    document, v1 = _syn_source(key, texts)
    page = _syn_page(concept, "syn-orphan", [_chunk(v1, 2)])
    _syn_version(document, 2, [texts[0], texts[2]])
    return document, page


def _versions(page):
    return list(WikiVersion.objects.filter(wiki_page=page).order_by("version_no"))


def _api(settings):
    settings.DEV_BYPASS_AUTH = True
    return APIClient()


def test_page_losing_its_only_evidence_is_hidden_once_with_history_kept(concept, settings):
    document, page = _orphan_setup(concept)
    v1 = current_version(page)
    v1_citations = citations_of(v1)
    stale = Proposal.objects.create(
        wiki_page=page,
        base_version=v1,
        reason=Proposal.Reason.CONFLICT,
        candidate_json={"op": "replace", "citations": [], "sentence_id": "s1"},
    )

    _dream()
    _dream()  # 반복 실행은 새 버전·알림을 더 만들지 않는다

    page.refresh_from_db()
    hidden = current_version(page)
    assert [v.version_no for v in _versions(page)] == [1, 2]
    assert (hidden.body_md, hidden.sentences_json, citations_of(hidden)) == ("", [], set())
    assert hidden.author_type == WikiVersion.AuthorType.LLM
    assert hidden.metadata_json == {
        "title": page.title,
        "dreaming_orphan": True,
        "source_title": document.title,
    }
    # 숨기기 전 본문과 인용은 그대로 남는다
    v1_again = WikiVersion.objects.get(pk=v1.pk)
    assert v1_again.body_md == v1.body_md and citations_of(v1_again) == v1_citations
    stale.refresh_from_db()
    assert stale.status == Proposal.Status.REJECTED
    # 목록·검색에서 빠지고, 상세·이력은 열린다
    assert not visible_pages().filter(pk=page.pk).exists()
    hits = contracts.search_wiki("핵심 근거 문장", top_k=5)
    assert all(str(h["wiki_page_id"]) != str(page.pk) for h in hits)
    api = _api(settings)
    assert api.get(f"/api/wiki/pages/{page.pk}/").status_code == 200
    assert api.get(f"/api/wiki/pages/{page.pk}/versions/").json()["count"] == 2
    listed = api.get("/api/wiki/orphans/").json()
    assert listed["count"] == 1
    assert listed["results"][0] | {"hidden_at": None} == {
        "wiki_page_id": str(page.pk),
        "slug": page.slug,
        "title": page.title,
        "source_title": document.title,
        "version_no": 2,
        "hidden_at": None,
        "before_version_no": 1,
        "before_body_md": v1.body_md,
    }


def test_hiding_left_by_an_earlier_run_happens_even_when_every_new_source_fails(
    concept, monkeypatch
):
    """늘 실패하는 원문 하나가 남아 있어도 지난 실행이 못 끝낸 숨김은 다음 실행이 마친다."""
    document, page = _orphan_setup(concept)
    v2 = SourceVersion.objects.get(document=document, version_no=2)
    Job.objects.create(
        job_type="dreaming",
        input_hash="x",
        status="succeeded",
        result_summary={"source_version_ids": [str(v2.pk)]},
    )
    _syn_source("늘실패", _paragraphs("늘실패"))

    def fail(*args):
        raise CitationVerificationFailed()

    monkeypatch.setattr(mock, "dreaming_result", fail)

    with pytest.raises(CitationVerificationFailed):
        run_dreaming()
    assert not visible_pages().filter(pk=page.pk).exists()


def test_edit_started_before_hiding_conflicts_instead_of_overwriting(concept):
    """숨기기 전 버전을 열어 둔 편집은 기존 동시 편집 보호(409)를 그대로 받는다."""
    _, page = _orphan_setup(concept, "동시편집")

    _dream()

    with pytest.raises(VersionConflict):
        save_user_edit(page.pk, 1, "숨기기 전에 열어 둔 화면에서 저장한 본문")
    assert [v.version_no for v in _versions(WikiPage.objects.get(pk=page.pk))] == [1, 2]


def test_page_keeping_one_valid_citation_is_never_hidden(concept, settings):
    """다른 원문 근거가 하나라도 남으면 고아가 아니라 남은 근거로 재구성 제안을 받는다."""
    texts = _paragraphs("하나남음")
    document, v1 = _syn_source("하나남음", texts)
    _, other_v1 = _syn_source("다른원문", _paragraphs("다른원문"))
    page = _syn_page(concept, "keeps-one", [_chunk(v1, 2), _chunk(other_v1, 1)])
    _syn_version(document, 2, [texts[0], texts[2]])

    _dream()

    page.refresh_from_db()
    assert page.current_version_no == 1 and visible_pages().filter(pk=page.pk).exists()
    proposal = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    cited = {c["source_chunk_id"] for c in proposal.candidate_json["citations"]}
    assert cited == {str(_chunk(other_v1, 1).id)}
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0


def test_merged_paragraph_with_the_same_quote_still_counts_as_evidence(concept):
    """문단이 합쳐져 청크 id·본문이 바뀌어도 인용 구간이 그대로 있으면 근거가 남은 것이다."""
    texts = _paragraphs("병합")
    document, v1 = _syn_source("병합", texts)
    page = _syn_page(concept, "merged", [_chunk(v1, 2)])
    merged = f"{texts[2]} {texts[1]} 이후 두 문단을 하나로 합쳐 운영 기록 형식으로 다시 정리했다."
    v2 = _syn_version(document, 2, [texts[0], merged])
    # 단어 비슷한 정도만으로는 고친 판으로 이어지지 않는 경우다(이 수정 전에는 숨겨졌다)
    ratio = SequenceMatcher(None, texts[1].split(), merged.split(), autojunk=False).ratio()
    assert ratio < SUCCESSOR_RATIO

    _dream()

    page.refresh_from_db()
    assert page.current_version_no == 1
    proposal = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    assert {c["source_chunk_id"] for c in proposal.candidate_json["citations"]} == {
        str(_chunk(v2, 2).id)
    }


@pytest.mark.parametrize(
    "fetched",
    [
        ["로그인이 필요한 페이지입니다. 계속하려면 계정으로 로그인하세요.", "비밀번호 찾기"],
        [],
    ],
    ids=["login-wall", "empty-response"],
)
def test_wholesale_replacement_goes_to_review_instead_of_hiding(concept, fetched):
    """새 버전이 원래 문단을 하나도 갖지 않으면 수집 오류와 실제 삭제를 구별할 수 없다."""
    document, v1 = _syn_source("로그인벽", _paragraphs("로그인벽"))
    page = _syn_page(concept, "login-wall", [_chunk(v1, 2)])
    _syn_version(document, 2, fetched)

    _dream()
    _dream()

    page.refresh_from_db()
    assert page.current_version_no == 1 and visible_pages().filter(pk=page.pk).exists()
    review = Proposal.objects.get(wiki_page=page)
    assert (review.status, review.reason) == (Proposal.Status.PENDING, Proposal.Reason.COMPACTION)
    assert review.candidate_json["after_body_md"] == ""


def test_user_edited_page_is_left_to_review_instead_of_hidden(concept):
    _, page = _orphan_setup(concept, "직접편집")
    v1 = current_version(page)
    memo = "직접 적은 메모는 원문과 관계없이 남겨 둔다"
    save_user_edit(page.pk, 1, f"{v1.body_md}\n\n{memo}")

    _dream()

    page.refresh_from_db()
    assert page.current_version_no == 2 and memo in current_version(page).body_md
    review = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    assert review.reason == Proposal.Reason.COMPACTION
    # 수락하면 버전 기록에 남는 설명이다. 비우는 제안을 "다시 구성"이라고 적지 않는다
    assert review.candidate_json["change_summary"].endswith("본문을 비움")


def test_restored_page_is_not_hidden_again_and_gets_a_single_review(concept, settings):
    _, page = _orphan_setup(concept, "되살림")
    _dream()
    rollback(page.pk, 1)
    page.refresh_from_db()
    assert page.current_version_no == 3 and visible_pages().filter(pk=page.pk).exists()

    _dream()
    _dream()

    page.refresh_from_db()
    assert page.current_version_no == 3
    assert Proposal.objects.filter(wiki_page=page, status=Proposal.Status.PENDING).count() == 1
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0


def test_stale_purge_never_deletes_a_restored_page(concept, settings):
    _, page = _orphan_setup(concept, "늦은결정")
    _dream()
    rollback(page.pk, 1)

    res = _api(settings).post(
        "/api/wiki/orphans/decision/",
        {"wiki_page_ids": [str(page.pk)], "action": "purge"},
        format="json",
    )

    assert res.status_code == 200 and res.json()["wiki_page_ids"] == []
    assert [v.version_no for v in _versions(page)] == [1, 2, 3]


def _purge(settings, page):
    return _api(settings).post(
        "/api/wiki/orphans/decision/",
        {"wiki_page_ids": [str(page.pk)], "action": "purge"},
        format="json",
    )


def test_page_with_user_written_history_is_left_to_review_instead_of_hidden(concept, settings):
    """편집 뒤 LLM 버전으로 되돌려 지금은 user_edited가 아니어도, 완전 삭제가 그 편집 버전을
    지우므로 자동으로 숨기지 않는다."""
    _, page = _orphan_setup(concept, "편집후되돌림")
    memo = "직접 적은 메모는 되돌린 뒤에도 이력에 남아 있다"
    save_user_edit(page.pk, 1, f"{current_version(page).body_md}\n\n{memo}")
    rollback(page.pk, 1)
    page.refresh_from_db()
    assert not page.user_edited and page.current_version_no == 3

    _dream()

    page.refresh_from_db()
    assert page.current_version_no == 3 and visible_pages().filter(pk=page.pk).exists()
    review = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    assert review.reason == Proposal.Reason.COMPACTION
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0
    assert any(memo in v.body_md for v in _versions(page))


def test_purge_never_deletes_user_written_history(concept, settings):
    """숨김 표시가 남은 문서라도 이력에 사용자가 쓴 버전이 있으면 완전 삭제하지 않는다
    (숨기기 단계의 검사를 건너뛴 상태를 직접 만든다)."""
    document, page = _orphan_setup(concept, "사용자이력")
    save_user_edit(page.pk, 1, f"{current_version(page).body_md}\n\n사용자 메모")
    rollback(page.pk, 1)
    with transaction.atomic():
        locked = WikiPage.objects.select_for_update().get(pk=page.pk)
        hide_page(
            locked,
            current_version(locked),
            change_summary="합성 숨김",
            author_type=WikiVersion.AuthorType.LLM,
            dreaming_orphan=True,
            source_title=document.title,
        )

    res = _purge(settings, page)

    assert res.json()["wiki_page_ids"] == []
    assert [v.version_no for v in _versions(page)] == [1, 2, 3, 4]


def test_rollback_to_the_hidden_version_is_a_decision_not_asked_again(concept, settings):
    _, page = _orphan_setup(concept, "숨김으로되돌림")
    _dream()
    rollback(page.pk, 1)
    rollback(page.pk, 2)

    page.refresh_from_db()
    restored = current_version(page)
    assert (page.current_version_no, restored.body_md) == (4, "")
    assert "dreaming_orphan" not in restored.metadata_json
    assert not visible_pages().filter(pk=page.pk).exists()
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0
    assert _purge(settings, page).json()["wiki_page_ids"] == []
    assert WikiPage.objects.filter(pk=page.pk).exists()


def test_hiding_takes_the_source_lock_like_other_wiki_writes(concept, monkeypatch):
    """제안 수락·되돌리기처럼 원문 잠금을 먼저 잡아 PostgreSQL에서 잠금 순서가 엇갈리지 않는다."""
    taken = []
    monkeypatch.setattr(compaction, "advisory_xact_lock", taken.append)
    _, page = _orphan_setup(concept, "잠금")

    _dream()

    page.refresh_from_db()
    assert page.current_version_no == 2 and SOURCE_LOCK in taken


def test_purge_removes_only_the_orphan_and_sources_nothing_else_cites(concept, settings):
    document, v1 = _syn_source("삭제대상", _paragraphs("삭제대상"))
    only_mine, mine_v1 = _syn_source("나만인용", _paragraphs("나만인용"))
    shared, shared_v1 = _syn_source("함께인용", _paragraphs("함께인용"))
    page = _syn_page(concept, "purged", [_chunk(mine_v1, 1), _chunk(shared_v1, 1)])
    neighbour = _syn_page(concept, "neighbour", [_chunk(v1, 1), _chunk(shared_v1, 3)])
    # 앞서 사용자가 두 원문을 지워(숨김) 재구성을 수락했고, 지금은 v1의 둘째 문단만 인용한다
    SourceDocument.objects.filter(pk__in=[only_mine.pk, shared.pk]).update(
        archived_at=timezone.now()
    )
    with transaction.atomic():
        create_version(
            page,
            schema_id=concept.id,
            body_md=f"## 개요\n{_chunk(v1, 2).body_text}[^1]",
            sentences=build_sentences(f"## 개요\n{_chunk(v1, 2).body_text}[^1]"),
            citations=[("s1", str(_chunk(v1, 2).id), _chunk(v1, 2).body_text)],
            metadata={},
            change_summary="재구성 수락",
            author_type=WikiVersion.AuthorType.PROPOSAL_ACCEPT,
        )
    texts = _paragraphs("삭제대상")
    _syn_version(document, 2, [texts[0], texts[2]])
    _dream()
    mine_chat = ChatLog.objects.create(
        question="q",
        citations_json=[{"wiki_page_id": str(page.pk)}],
        retrieval_mode=ChatLog.RetrievalMode.HYBRID,
    )
    other_chat = ChatLog.objects.create(
        question="q",
        citations_json=[{"wiki_page_id": str(neighbour.pk)}],
        retrieval_mode=ChatLog.RetrievalMode.HYBRID,
    )
    before = {
        "versions": SourceVersion.objects.filter(document=document).count(),
        "chunks": SourceChunk.objects.filter(source_version__document=document).count(),
    }

    res = _api(settings).post(
        "/api/wiki/orphans/decision/",
        {"wiki_page_ids": [str(page.pk)], "action": "purge"},
        format="json",
    )

    assert res.status_code == 200 and res.json()["wiki_page_ids"] == [str(page.pk)]
    assert not WikiPage.objects.filter(pk=page.pk).exists()
    assert not WikiVersion.objects.filter(wiki_page_id=page.pk).exists()
    # 지운 문서의 이력만 인용하던 숨긴 원문은 행까지 지운다
    assert not SourceDocument.objects.filter(pk=only_mine.pk).exists()
    # 다른 문서가 인용하는 숨긴 원문과, 숨기지 않은 원문(버전·청크 포함)은 남는다
    assert SourceDocument.objects.filter(pk=shared.pk).exists()
    assert {
        "versions": SourceVersion.objects.filter(document=document).count(),
        "chunks": SourceChunk.objects.filter(source_version__document=document).count(),
    } == before
    neighbour.refresh_from_db()
    assert neighbour.current_version_no == 1
    assert not ChatLog.objects.filter(pk=mine_chat.pk).exists()
    assert ChatLog.objects.filter(pk=other_chat.pk).exists()


def test_purge_waits_for_wiki_jobs_and_keep_hidden_only_appends_a_version(concept, settings):
    _, page = _orphan_setup(concept, "작업중")
    _dream()
    api = _api(settings)
    running = Job.objects.create(
        job_type=Job.JobType.COMPACT,
        input_hash="1" * 64,
        status=Job.Status.RUNNING,
        started_at=timezone.now(),
    )
    body = {"wiki_page_ids": [str(page.pk)], "action": "purge"}

    blocked = api.post("/api/wiki/orphans/decision/", body, format="json")

    assert blocked.status_code == 409 and blocked.json()["error_code"] == "JOB_IN_PROGRESS"
    assert [v.version_no for v in _versions(page)] == [1, 2]
    running.status = Job.Status.SUCCEEDED
    running.save(update_fields=["status"])

    kept = api.post("/api/wiki/orphans/decision/", {**body, "action": "keep_hidden"}, format="json")
    _dream()

    assert kept.json() == {"action": "keep_hidden", "wiki_page_ids": [str(page.pk)]}
    confirmed = current_version(WikiPage.objects.get(pk=page.pk))
    assert confirmed.version_no == 3 and confirmed.body_md == ""
    assert confirmed.author_type == WikiVersion.AuthorType.USER
    assert confirmed.metadata_json == {"title": page.title}
    assert not visible_pages().filter(pk=page.pk).exists()
    assert api.get("/api/wiki/orphans/").json()["count"] == 0
    # 확인한 문서는 이제 대화상자로 지울 수 없다(숨김 확정)
    again = api.post("/api/wiki/orphans/decision/", body, format="json")
    assert again.json()["wiki_page_ids"] == []
    assert WikiPage.objects.filter(pk=page.pk).exists()


def _two_source_orphan(concept):
    """두 원문의 둘째 문단을 하나씩 인용한 문서를 두 원문 v2가 모두 지워 숨긴다."""
    x_texts, y_texts = _paragraphs("엑스원문"), _paragraphs("와이원문")
    x_doc, x1 = _syn_source("엑스원문", x_texts)
    y_doc, y1 = _syn_source("와이원문", y_texts)
    page = _syn_page(concept, "two-sources", [_chunk(x1, 2), _chunk(y1, 2)])
    _syn_version(x_doc, 2, [x_texts[0], x_texts[2]])
    _syn_version(y_doc, 2, [y_texts[0], y_texts[2]])
    _dream()
    page.refresh_from_db()
    assert page.current_version_no == 2 and current_version(page).body_md == ""
    return page, x_doc, x_texts, y_texts


def _restore_x(x_doc, x_texts):
    """엑스 원문이 지웠던 문단을 되살린다(다른 문단이 더해져 해시는 v1과 다르다)."""
    return _syn_version(x_doc, 3, [*x_texts, "엑스원문 넷째 문단은 새로 더한 운영 메모다."])


def test_partly_returned_evidence_becomes_a_restore_proposal_citing_only_what_returned(
    concept, settings
):
    """숨기기 전 본문을 그대로 되살리면 아직 근거가 없는 와이 문장이 다시 보인다
    (자동 복원의 반례)."""
    page, x_doc, x_texts, y_texts = _two_source_orphan(concept)
    x3 = _restore_x(x_doc, x_texts)

    _dream()
    _dream()  # 반복 실행은 제안을 더 만들지 않는다

    page.refresh_from_db()
    assert page.current_version_no == 2 and not visible_pages().filter(pk=page.pk).exists()
    proposal = Proposal.objects.get(wiki_page=page)
    assert (proposal.status, proposal.reason) == (
        Proposal.Status.PENDING,
        Proposal.Reason.COMPACTION,
    )
    assert proposal.base_version_id == current_version(page).id
    candidate = proposal.candidate_json
    assert candidate["before_body_md"] == ""
    assert {c["source_chunk_id"] for c in candidate["citations"]} == {str(_chunk(x3, 2).id)}
    assert x_texts[1] in candidate["after_body_md"]
    assert y_texts[1] not in candidate["after_body_md"]
    # 결정은 제안 화면에서 한다. 고아 정리 대화상자에는 나오지 않는다
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0


def test_accepting_the_restore_proposal_shows_the_page_again(concept, settings):
    page, x_doc, x_texts, _ = _two_source_orphan(concept)
    _restore_x(x_doc, x_texts)
    _dream()
    proposal = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)

    _, new_no = decide_proposal(proposal.id, "accept")

    page.refresh_from_db()
    restored = current_version(page)
    assert new_no == 3 and restored.version_no == 3 and x_texts[1] in restored.body_md
    assert "dreaming_orphan" not in restored.metadata_json
    assert restored.metadata_json["title"] == page.title == "two-sources 제목"
    assert visible_pages().filter(pk=page.pk).exists()
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0
    assert [v.version_no for v in _versions(page)] == [1, 2, 3]


def test_rejected_restore_proposal_is_not_regenerated_and_the_page_is_asked_again(
    concept, settings
):
    page, x_doc, x_texts, _ = _two_source_orphan(concept)
    _restore_x(x_doc, x_texts)
    _dream()
    proposal = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    decide_proposal(proposal.id, "reject")

    _dream()

    assert Proposal.objects.filter(wiki_page=page).count() == 1
    api = _api(settings)
    assert api.get("/api/wiki/orphans/").json()["count"] == 1
    # 복원을 거절한 문서도 사용자가 고르면 완전 삭제한다. 거부하면 앱을 열 때마다 다시 묻게 된다
    assert _purge(settings, page).json()["wiki_page_ids"] == [str(page.pk)]
    assert api.get("/api/wiki/orphans/").json()["count"] == 0


def test_no_restore_proposal_without_evidence_or_for_a_page_kept_hidden(concept, settings):
    """숨긴 뒤 로그인 화면을 받은 문서(되살릴 근거 없음)와, 숨김을 확정한 문서는 건드리지 않는다."""
    document, page = _orphan_setup(concept, "로그인후")
    kept_page, kept_doc, kept_texts, _ = _two_source_orphan(concept)
    kept = _api(settings).post(
        "/api/wiki/orphans/decision/",
        {"wiki_page_ids": [str(kept_page.pk)], "action": "keep_hidden"},
        format="json",
    )
    assert kept.json()["wiki_page_ids"] == [str(kept_page.pk)]
    _syn_version(document, 3, ["로그인이 필요한 페이지입니다. 계속하려면 계정으로 로그인하세요."])
    _restore_x(kept_doc, kept_texts)

    _dream()

    assert not Proposal.objects.filter(status=Proposal.Status.PENDING).exists()
    assert [v.version_no for v in _versions(page)] == [1, 2]
    assert [v.version_no for v in _versions(kept_page)] == [1, 2, 3]


def test_keep_hidden_closes_a_restore_proposal_made_while_the_dialog_was_open(concept, settings):
    """대화상자 목록은 열린 동안 고정이라, 그 사이 생긴 복원 제안이 오래된 기준으로 남지
    않게 한다."""
    page, x_doc, x_texts, _ = _two_source_orphan(concept)
    _restore_x(x_doc, x_texts)
    _dream()
    proposal = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)

    kept = _api(settings).post(
        "/api/wiki/orphans/decision/",
        {"wiki_page_ids": [str(page.pk)], "action": "keep_hidden"},
        format="json",
    )
    _dream()

    assert kept.json()["wiki_page_ids"] == [str(page.pk)]
    proposal.refresh_from_db()
    assert proposal.status == Proposal.Status.REJECTED
    assert not Proposal.objects.filter(wiki_page=page, status=Proposal.Status.PENDING).exists()
    assert [v.version_no for v in _versions(page)] == [1, 2, 3]
    assert not visible_pages().filter(pk=page.pk).exists()


def test_purge_skips_a_page_whose_restore_proposal_was_made_while_the_dialog_was_open(
    concept, settings
):
    """대화상자를 연 뒤 근거가 돌아와 목록에서 빠진 문서는 완전 삭제하지 않는다."""
    page, x_doc, x_texts, _ = _two_source_orphan(concept)
    _, still_orphan = _orphan_setup(concept, "그대로고아")
    _dream()
    api = _api(settings)
    opened = [o["wiki_page_id"] for o in api.get("/api/wiki/orphans/").json()["results"]]
    assert set(opened) == {str(page.pk), str(still_orphan.pk)}
    _restore_x(x_doc, x_texts)
    _dream()

    res = api.post(
        "/api/wiki/orphans/decision/", {"wiki_page_ids": opened, "action": "purge"}, format="json"
    )

    assert res.json()["wiki_page_ids"] == [str(still_orphan.pk)]
    assert [v.version_no for v in _versions(page)] == [1, 2]
    proposal = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    decide_proposal(proposal.id, "accept")
    assert visible_pages().filter(pk=page.pk).exists()


def test_restore_proposal_is_stale_after_the_user_rolls_back(concept):
    page, x_doc, x_texts, _ = _two_source_orphan(concept)
    _restore_x(x_doc, x_texts)
    _dream()
    proposal = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    rollback(page.pk, 1)

    with pytest.raises(VersionConflict):
        decide_proposal(proposal.id, "accept")
    assert WikiPage.objects.get(pk=page.pk).current_version_no == 3


@pytest.mark.parametrize(
    "body",
    [
        {"wiki_page_ids": [], "action": "purge"},
        {"wiki_page_ids": ["not-a-uuid"], "action": "purge"},
        {"wiki_page_ids": ["00000000-0000-4000-8000-000000000000"], "action": "delete"},
    ],
)
def test_orphan_decision_rejects_invalid_requests(db, settings, body):
    res = _api(settings).post("/api/wiki/orphans/decision/", body, format="json")
    assert res.status_code == 400


def test_saving_a_hidden_page_takes_it_off_the_orphan_list(concept, settings):
    _, page = _orphan_setup(concept, "다시저장")
    _dream()

    save_user_edit(page.pk, 2, "숨긴 문서에 다시 붙여 넣은 글")

    assert visible_pages().filter(pk=page.pk).exists()
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0


def test_rewritten_evidence_keeps_the_page_and_its_replace_proposal(concept, monkeypatch):
    """인용 문단을 크게 고쳐 써 새 문장 제안이 나온 문서는 근거를 잃은 것이 아니다."""
    document, v1 = _syn_source("요금", ["기본 요금은 월 10달러이고 신용카드로만 결제할 수 있다."])
    page = _syn_page(concept, "price", [_chunk(v1, 1)])
    text = "기본 요금은 월 12달러로 올랐으며 카드와 계좌이체로 결제한다."
    v2 = _syn_version(document, 2, [text])
    op = LlmDreamingOp(
        op="replace",
        sentence_id="s1",
        section_title=None,
        text=text,
        citations=[LlmCitation(source_chunk_id=str(_chunk(v2, 1).id), quote_text=text)],
    )
    monkeypatch.setattr(mock, "dreaming_result", lambda *args: _update("price", op))

    _dream()
    _dream()

    proposal = Proposal.objects.get(wiki_page=page)
    assert proposal.status == Proposal.Status.PENDING
    assert visible_pages().filter(pk=page.pk).exists()
    # 거절하면 근거가 없는 문서로 돌아가 빈 본문 제안으로 검토한다
    decide_proposal(proposal.id, "reject")
    _dream()
    review = Proposal.objects.get(wiki_page=page, status=Proposal.Status.PENDING)
    assert review.candidate_json["after_body_md"] == ""


def test_new_page_with_a_hidden_slug_shows_the_page_again(concept, monkeypatch, settings):
    _, page = _orphan_setup(concept, "같은슬러그")
    _dream()
    _, v1 = _syn_source("새근거", ["새로 들어온 원문 문단은 벡터 색인을 다시 설명한다."])
    chunk = _chunk(v1, 1)
    new_page = {
        "slug": page.slug,
        "title": page.title,
        "body_md": f"## 개요\n{chunk.body_text}[^1]",
        "change_summary": "새 문서",
        "category": "",
        "sentences": [
            {
                "sentence_id": "s1",
                "text": chunk.body_text,
                "citations": [{"source_chunk_id": str(chunk.id), "quote_text": chunk.body_text}],
            }
        ],
        "links": [],
    }
    monkeypatch.setattr(
        mock,
        "dreaming_result",
        lambda *args: LlmDreamingResult(relevant=True, updates=[], new_pages=[new_page]),
    )

    summary = _dream()

    assert summary["pages_updated"] == 1
    assert chunk.body_text in current_version(WikiPage.objects.get(pk=page.pk)).body_md
    assert _api(settings).get("/api/wiki/orphans/").json()["count"] == 0
