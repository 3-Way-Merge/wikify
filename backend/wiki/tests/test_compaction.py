"""문서 다듬기·재구성(Compaction) 및 Dreaming 후보 문맥 토큰 최적화 테스트 (docs/SPEC.md §8.2)."""

import time

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from search_rag import contracts
from wiki import llm
from wiki.compaction import (
    compact_page,
    linked_source_chunks,
    needs_compaction,
    versions_since_compaction,
)
from wiki.compiler import prompt
from wiki.compiler.output import LlmCitation, LlmCompileResult, LlmPage, LlmSentence
from wiki.errors import CitationVerificationFailed
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiVersion
from wiki.services import run_dreaming, save_user_edit
from wiki.tests.test_dreaming import PAGE_IDS, _add_source
from wiki.versions import citations_of, create_version, current_version

RAG_ID = "00000006-0000-4000-8000-000000000001"
HYBRID_ID = "00000006-0000-4000-8000-000000000004"


@pytest.fixture
def demo(db):
    call_command("loaddata", "demo", verbosity=0)


@pytest.fixture
def api(demo, settings):
    settings.DEV_BYPASS_AUTH = True
    return APIClient()


def test_dreaming_prompt_avoids_duplication_and_scopes_large_page_to_matched_sections(demo):
    page = WikiPage.objects.get(pk=RAG_ID)
    huge_intro = "가나다라마바사아자차카타파하 " * 80
    huge_other = "타겟이아닌섹션본문텍스트입니다 " * 80
    body = (
        f"## 개요\n{huge_intro}[1]\n\n"
        f"## 관련 없는 긴 섹션\n{huge_other}[2]\n\n"
        "## 핵심 원리\n핵심 원리 섹션의 타겟 문장이다.[3]"
    )
    save_user_edit(page.pk, 1, body)
    page.refresh_from_db()
    version = current_version(page)
    src = _add_source("03-reinforce-hybrid-rrf.md")
    chunks = list(src.sourcechunk_set.order_by("ordinal"))

    messages = prompt.build_dreaming_messages(
        {"sections": ["개요", "핵심 원리"]},
        src.document,
        chunks,
        [(page, version)],
        [page],
        matched_sections={str(page.pk): ["핵심 원리"]},
        max_candidate_chars=500,
    )
    human = messages[1][1]

    assert "목차: 개요, 관련 없는 긴 섹션, 핵심 원리" in human
    assert "### 핵심 원리" in human
    assert "s3: 핵심 원리 섹션의 타겟 문장이다." in human
    assert "타겟이아닌섹션본문텍스트입니다" not in human
    assert "생략됨" in human
    assert "문장 목록:" not in human


def test_compact_endpoint_returns_202_reuses_active_job_and_rejects_citationless_page(api):
    first = api.post(f"/api/wiki/pages/{RAG_ID}/compact/", {}, format="json")
    second = api.post(f"/api/wiki/pages/{RAG_ID}/compact/", {}, format="json")

    assert first.status_code == 202
    assert set(first.json()) == {"job_id", "job_type", "status"}
    assert first.json()["job_type"] == "compact"
    assert second.json()["job_id"] == first.json()["job_id"]
    assert Job.objects.filter(job_type=Job.JobType.COMPACT).count() == 1

    # 모든 마커를 지워 연결된 인용 청크가 없는 문서는 400 INVALID
    api.put(
        f"/api/wiki/pages/{HYBRID_ID}/",
        {"base_version_no": 1, "body_md": "## 개요\n출처 없는 직접 작성 문장."},
        format="json",
    )
    no_chunks = api.post(f"/api/wiki/pages/{HYBRID_ID}/compact/", {}, format="json")
    assert no_chunks.status_code == 400
    assert no_chunks.json()["error_code"] == "INVALID"


@pytest.mark.django_db(transaction=True)
def test_compact_job_creates_pending_proposal_without_overwriting_page(settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    client = APIClient()

    job_id = client.post(f"/api/wiki/pages/{RAG_ID}/compact/", {}, format="json").json()["job_id"]
    deadline = time.monotonic() + 10
    while (job := client.get(f"/api/jobs/{job_id}/").json())["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, "Compaction Job이 10초 안에 끝나지 않았다"
        time.sleep(0.1)

    assert job["status"] == "succeeded", job["error_message"]
    proposal_id = job["result_summary"]["proposal_id"]
    assert proposal_id is not None
    proposal = Proposal.objects.get(pk=proposal_id)
    assert proposal.reason == Proposal.Reason.COMPACTION
    assert proposal.status == Proposal.Status.PENDING
    assert proposal.candidate_json["op"] == "compact"
    assert proposal.candidate_json["before_body_md"] != proposal.candidate_json["after_body_md"]
    assert proposal.candidate_json["citations"]
    # 자동 덮어쓰기 금지: 사람 승인 전까지 페이지 버전은 그대로 v1
    assert WikiPage.objects.get(pk=RAG_ID).current_version_no == 1


def test_compact_verifies_citations_repairs_once_and_rejects_persistent_forgery(
    demo, monkeypatch, settings
):
    settings.USE_MOCK_LLM = False
    page = WikiPage.objects.get(pk=RAG_ID)
    sources = linked_source_chunks(current_version(page))
    chunk = sources[0][1][0]
    real_quote = chunk.body_text[:25]

    forged_page = LlmPage(
        title=page.title,
        slug=page.slug,
        change_summary="위조 인용",
        body_md="## 개요\n근거 없는 문장이다.[1]",
        sentences=[
            LlmSentence(
                sentence_id="s1",
                text="근거 없는 문장이다.",
                citations=[
                    LlmCitation(
                        source_chunk_id=str(chunk.id),
                        quote_text="원문에 절대 없는 위조 문장입니다.",
                    )
                ],
            )
        ],
        category=None,
        aliases=[],
    )
    valid_page = LlmPage(
        title=page.title,
        slug=page.slug,
        change_summary="수리 통과 재구성",
        body_md="## 개요\n원문 근거를 살려 정리한 문장이다.[1]",
        sentences=[
            LlmSentence(
                sentence_id="s1",
                text="원문 근거를 살려 정리한 문장이다.",
                citations=[LlmCitation(source_chunk_id=str(chunk.id), quote_text=real_quote)],
            )
        ],
        category=None,
        aliases=[],
    )

    calls = []

    def invoke_repair(messages, schema):
        calls.append(messages)
        return LlmCompileResult(pages=[forged_page if len(calls) == 1 else valid_page])

    monkeypatch.setattr(llm, "invoke_structured", invoke_repair)
    res = compact_page(RAG_ID)
    assert len(calls) == 2
    assert res["proposal_id"] is not None

    # 2회 연속 실패하면 예외를 내고 새 제안을 만들지 않는다
    before_count = Proposal.objects.count()
    monkeypatch.setattr(
        llm, "invoke_structured", lambda m, s: LlmCompileResult(pages=[forged_page])
    )
    with pytest.raises(CitationVerificationFailed):
        compact_page(RAG_ID)
    assert Proposal.objects.count() == before_count


def test_compact_rejects_link_flattening_that_creates_unverified_marker(
    demo, monkeypatch, settings
):
    settings.USE_MOCK_LLM = False
    page = WikiPage.objects.get(pk=RAG_ID)
    chunk = linked_source_chunks(current_version(page))[0][1][0]
    flattened = LlmPage(
        title=page.title,
        slug=page.slug,
        change_summary="링크 풀기 마커 오염",
        body_md="## 개요\n원문 근거 [[[ghost|7]]] 덧붙임.[1]",
        sentences=[
            LlmSentence(
                sentence_id="s1",
                text="원문 근거 [[[ghost|7]]] 덧붙임.",
                citations=[
                    LlmCitation(source_chunk_id=str(chunk.id), quote_text=chunk.body_text[:25])
                ],
            )
        ],
        category=None,
        aliases=[],
    )
    before_count = Proposal.objects.count()
    monkeypatch.setattr(llm, "invoke_structured", lambda m, s: LlmCompileResult(pages=[flattened]))

    with pytest.raises(CitationVerificationFailed):
        compact_page(RAG_ID)
    assert Proposal.objects.count() == before_count


def test_accepting_compaction_creates_version_reindexes_and_resets_counter(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    # 직접 편집으로 user_edited=True + 버전 2로 올린 뒤 compaction 생성
    page = WikiPage.objects.get(pk=RAG_ID)
    v1 = current_version(page)
    save_user_edit(page.pk, 1, v1.body_md + "\n추가 메모.")
    page.refresh_from_db()
    assert versions_since_compaction(page) == 1

    res = compact_page(RAG_ID)
    proposal = Proposal.objects.get(pk=res["proposal_id"])

    with django_capture_on_commit_callbacks(execute=True):
        decision = api.post(
            f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
        )

    assert decision.status_code == 200
    assert decision.json()["new_version_no"] == 3
    page.refresh_from_db()
    v3 = current_version(page)
    assert v3.author_type == WikiVersion.AuthorType.PROPOSAL_ACCEPT
    assert v3.metadata_json.get("compacted_version") == 3
    assert versions_since_compaction(page, v3) == 0
    assert page.user_edited is True
    assert WikiCitation.objects.filter(wiki_version=v3).exists()
    assert reindex_calls == [RAG_ID]


def test_stale_compaction_proposal_returns_409_on_accept(api):
    res = compact_page(RAG_ID)
    proposal = Proposal.objects.get(pk=res["proposal_id"])
    page = WikiPage.objects.get(pk=RAG_ID)
    save_user_edit(page.pk, 1, current_version(page).body_md + "\n동시 편집.")

    response = api.post(
        f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
    )

    assert response.status_code == 409
    assert response.json()["error_code"] == "VERSION_CONFLICT"
    assert Proposal.objects.get(pk=proposal.id).status == Proposal.Status.PENDING


def test_dreaming_auto_triggers_compaction_proposal_when_threshold_reached(
    demo, monkeypatch, settings
):
    settings.WIKI_COMPACTION_VERSION_THRESHOLD = 1
    _add_source("03-reinforce-hybrid-rrf.md")
    hits = [{"wiki_page_id": PAGE_IDS["hybrid-search"], "section_title": "개요"}]
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": hits)

    summary = run_dreaming()

    hybrid = WikiPage.objects.get(slug="hybrid-search")
    assert hybrid.current_version_no == 2
    assert summary["pages_updated"] == 1
    assert summary["proposals_created"] == 1
    proposal = Proposal.objects.get(wiki_page=hybrid, reason=Proposal.Reason.COMPACTION)
    assert proposal.status == Proposal.Status.PENDING
    assert proposal.base_version.version_no == 2
    assert not needs_compaction(hybrid)


def test_accepted_compaction_keeps_previous_aliases(api):
    page = WikiPage.objects.get(pk=RAG_ID)
    v1 = current_version(page)
    create_version(
        page,
        schema_id=v1.schema_id,
        body_md=v1.body_md,
        sentences=v1.sentences_json,
        citations=sorted(citations_of(v1)),
        metadata={**v1.metadata_json, "aliases": ["검색 증강 생성", "Retrieval"]},
        change_summary="별칭 추가",
        author_type=WikiVersion.AuthorType.LLM,
    )

    proposal = Proposal.objects.get(pk=compact_page(RAG_ID)["proposal_id"])
    api.post(f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json")

    page.refresh_from_db()
    assert current_version(page).metadata_json["aliases"] == ["검색 증강 생성", "Retrieval"]
