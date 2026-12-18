import uuid

import pytest

from search_rag import chatbot
from search_rag.models import ChatLog
from search_rag.tests.test_chat_api import ANSWERABLE

FOLLOW_UP = "그건 왜 쓰는 거야?"
HISTORY = [{"question": "하이브리드 검색은 뭐야?", "answer": "키워드와 벡터 검색을 합친 검색이다."}]


@pytest.fixture
def fake_llm(settings, monkeypatch):
    """스키마 이름마다 정해 둔 출력을 돌려주고 `(schema, messages)`를 기록한다."""
    settings.USE_MOCK_LLM = False
    calls = []

    def use(outputs):
        def invoke(messages, schema):
            calls.append((schema, messages))
            return schema.model_validate(outputs[schema.__name__])

        monkeypatch.setattr(chatbot.llm, "invoke_structured", invoke)
        return calls

    return use


@pytest.fixture
def searched(monkeypatch):
    """`search_wiki`에 넘어간 질의를 기록한다."""
    queries = []
    search_wiki = chatbot.contracts.search_wiki

    def spy(query, **kwargs):
        queries.append(query)
        return search_wiki(query, **kwargs)

    monkeypatch.setattr(chatbot.contracts, "search_wiki", spy)
    return queries


@pytest.mark.parametrize("extra", [{}, {"history": []}])
def test_no_history_skips_rewrite(api, fake_llm, searched, extra):
    calls = fake_llm({"LlmChatAnswer": {"insufficient": False, "answer": "답.[1]"}})

    response = api.post("/api/chat/", {"question": ANSWERABLE, **extra}, format="json")

    assert response.status_code == 200
    assert chatbot.LlmRewrite not in [schema for schema, _ in calls]
    assert searched == [ANSWERABLE]


def test_history_rewrites_query_for_search_only(api, fake_llm, searched):
    calls = fake_llm(
        {
            "LlmRewrite": {"query": ANSWERABLE},
            "LlmChatAnswer": {"insufficient": False, "answer": "답.[1]"},
        }
    )

    request_body = {"question": FOLLOW_UP, "history": HISTORY}
    body = api.post("/api/chat/", request_body, format="json").json()

    assert [schema for schema, _ in calls] == [chatbot.LlmRewrite, chatbot.LlmChatAnswer]
    assert searched == [ANSWERABLE]
    answer_prompt = str(calls[1][1])
    assert HISTORY[0]["question"] not in answer_prompt
    assert HISTORY[0]["answer"] not in answer_prompt
    assert ChatLog.objects.get(pk=body["chat_log_id"]).question == FOLLOW_UP


def test_more_than_three_history_turns_returns_400(api):
    request_body = {"question": FOLLOW_UP, "history": HISTORY * 4}
    response = api.post("/api/chat/", request_body, format="json")

    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID"
    assert not ChatLog.objects.exists()


def test_session_id_is_saved_on_chat_log(api):
    session_id = str(uuid.uuid4())

    request_body = {"question": ANSWERABLE, "session_id": session_id}
    body = api.post("/api/chat/", request_body, format="json").json()

    assert str(ChatLog.objects.get(pk=body["chat_log_id"]).session_id) == session_id


def test_session_id_is_null_when_omitted(api):
    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert ChatLog.objects.get(pk=body["chat_log_id"]).session_id is None
