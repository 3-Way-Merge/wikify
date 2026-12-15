import re

import pytest
from django.core.management import call_command
from django.urls import resolve
from rest_framework.test import APIClient

from config.exceptions import ServiceUnavailable
from search_rag import chatbot
from search_rag.chatbot import HOLD_ANSWER
from search_rag.models import ChatLog
from search_rag.views import ChatLogListView, ChatView

# demo fixture에서 1위 BM25 5.0 (결과 합치기 섹션)
ANSWERABLE = "하이브리드 검색에서 RRF를 쓰는 이유는?"
UNRELATED = "성수동 카페 영업시간은?"
CHAT_ANSWER_KEYS = {
    "chat_log_id": None,
    "answer": None,
    "citations": [
        {
            "wiki_page_id": None,
            "version_id": None,
            "section_title": None,
            "source_chunk_id": None,
            "quote_text": None,
            "original_url": None,
        }
    ],
    "retrieval_mode": None,
    "latency_ms": None,
}
CHAT_LOG_LIST_KEYS = {
    "count": None,
    "next": None,
    "previous": None,
    "results": [
        {
            "id": None,
            "question": None,
            "answer": None,
            "citations_json": None,
            "retrieval_mode": None,
            "latency_ms": None,
            "created_at": None,
        }
    ],
}


@pytest.fixture
def api(db, settings):
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = True
    settings.SEARCH_BACKEND = "db"
    settings.RAG_SCORE_THRESHOLD_KEYWORD = 1.0
    call_command("loaddata", "demo", verbosity=0)
    return APIClient()


@pytest.fixture
def llm_answer(settings, monkeypatch):
    """모의 대신 실제 LLM 경로를 타되, 공급자 호출만 정해 둔 출력으로 바꾼다."""
    settings.USE_MOCK_LLM = False
    calls = []

    def answer(output):
        def invoke(messages, schema):
            calls.append(messages)
            if isinstance(output, Exception):
                raise output
            return schema.model_validate(output)

        monkeypatch.setattr(chatbot.llm, "invoke_structured", invoke)
        return calls

    return answer


def _keys(value):
    """중첩 객체의 키 구조. 목록은 첫 항목만 본다."""
    if isinstance(value, dict):
        return {k: _keys(v) for k, v in value.items()}
    if isinstance(value, list) and value:
        return [_keys(value[0])]
    return None


def test_chat_routes_are_served_under_api():
    assert resolve("/api/chat/").func.view_class is ChatView
    assert resolve("/api/chat/logs/").func.view_class is ChatLogListView


@pytest.mark.parametrize("mode", ["hybrid", "keyword"])
def test_answerable_question_returns_cited_answer(api, mode):
    request_body = {"question": ANSWERABLE, "retrieval_mode": mode}
    response = api.post("/api/chat/", request_body, format="json")

    body = response.json()
    assert response.status_code == 200
    assert _keys(body) == CHAT_ANSWER_KEYS
    assert re.search(r"\[\d+\]$", body["answer"]) and body["answer"] != HOLD_ANSWER
    assert len(body["citations"]) == 1 and body["citations"][0]["quote_text"]
    assert body["retrieval_mode"] == mode
    log = ChatLog.objects.get(pk=body["chat_log_id"])
    assert log.question == ANSWERABLE and log.citations_json == body["citations"]
    assert log.latency_ms == body["latency_ms"] >= 0


def test_unrelated_question_is_held_and_logged(api):
    response = api.post("/api/chat/", {"question": UNRELATED}, format="json")

    body = response.json()
    assert response.status_code == 200
    assert body["answer"] == HOLD_ANSWER and body["citations"] == []
    assert body["retrieval_mode"] == "hybrid"
    assert ChatLog.objects.get(pk=body["chat_log_id"]).answer == HOLD_ANSWER


def test_every_question_is_held_without_threshold(api, settings, llm_answer, caplog):
    settings.RAG_SCORE_THRESHOLD_KEYWORD = None
    calls = llm_answer({"insufficient": False, "answer": "답[1]"})

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert body["answer"] == HOLD_ANSWER and body["citations"] == []
    assert calls == []
    assert "RAG_SCORE_THRESHOLD_KEYWORD is not set" in caplog.text  # 설정 누락이 로그로 보인다


def test_score_below_threshold_is_held_without_llm(api, settings, llm_answer):
    settings.RAG_SCORE_THRESHOLD_KEYWORD = 100.0
    calls = llm_answer({"insufficient": False, "answer": "답[1]"})

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert body["answer"] == HOLD_ANSWER and calls == []


@pytest.mark.parametrize(
    "output",
    [
        {"insufficient": True, "answer": ""},
        {"insufficient": False, "answer": "근거 없이 답합니다."},
        {"insufficient": False, "answer": "없는 근거를 댑니다.[9]"},
    ],
)
def test_llm_without_usable_citation_is_held(api, llm_answer, output):
    llm_answer(output)

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert body["answer"] == HOLD_ANSWER and body["citations"] == []


def test_markers_are_renumbered_to_citation_order(api, llm_answer):
    calls = llm_answer({"insufficient": False, "answer": "가는 다르다.[3] 나는 같다.[9][1] 다.[3]"})

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert body["answer"] == "가는 다르다.[1] 나는 같다.[2] 다.[1]"
    hits = chatbot.contracts.search_wiki(ANSWERABLE, top_k=chatbot.TOP_K)
    evidence = [h for h in hits if h["citations"]]
    expected = [evidence[2], evidence[0]]
    assert [c["section_title"] for c in body["citations"]] == [e["section_title"] for e in expected]
    assert [c["source_chunk_id"] for c in body["citations"]] == [
        e["citations"][0]["source_chunk_id"] for e in expected
    ]
    prompt = calls[0][1][1]
    assert ANSWERABLE in prompt and f"[1] {evidence[0]['section_title']}" in prompt


def test_llm_outage_returns_503_without_log(api, llm_answer):
    llm_answer(ServiceUnavailable())

    response = api.post("/api/chat/", {"question": ANSWERABLE}, format="json")

    assert response.status_code == 503
    assert response.json()["error_code"] == "SERVICE_UNAVAILABLE"
    assert not ChatLog.objects.exists()


@pytest.mark.parametrize(
    "request_body",
    [{}, {"question": ""}, {"question": "   "}, {"question": ANSWERABLE, "retrieval_mode": "bm25"}],
)
def test_invalid_chat_request_returns_400(api, request_body):
    response = api.post("/api/chat/", request_body, format="json")

    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID"
    assert not ChatLog.objects.exists()


def test_chat_logs_are_listed_newest_first(api):
    # 계약 예시와 같은 순서(답변 → 보류)로 묻는다. 최신순이라 보류가 먼저 나온다
    api.post("/api/chat/", {"question": ANSWERABLE}, format="json")
    api.post("/api/chat/", {"question": UNRELATED, "retrieval_mode": "keyword"}, format="json")

    body = api.get("/api/chat/logs/").json()

    assert _keys(body) == CHAT_LOG_LIST_KEYS
    assert body["count"] == 2
    assert [r["question"] for r in body["results"]] == [UNRELATED, ANSWERABLE]
    assert [r["retrieval_mode"] for r in body["results"]] == ["keyword", "hybrid"]
    assert body["results"][0]["citations_json"] == []
