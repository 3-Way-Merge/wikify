import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from search_rag import chatbot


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
