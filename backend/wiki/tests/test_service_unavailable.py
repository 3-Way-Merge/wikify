import httpx
import openai
import pytest
from rest_framework.test import APIClient

from config.exceptions import ServiceUnavailable
from wiki import llm
from wiki.jobs import _failure_message


class _DownModel:
    def with_structured_output(self, schema, **kwargs):
        return self

    def invoke(self, messages):
        raise openai.APIConnectionError(request=httpx.Request("POST", "https://llm.invalid"))


@pytest.mark.django_db
def test_provider_outage_becomes_service_unavailable(monkeypatch, settings):
    monkeypatch.setattr(llm, "init_chat_model", lambda *a, **k: _DownModel())

    with pytest.raises(ServiceUnavailable):
        llm.invoke_structured([("human", "x")], dict)


@pytest.mark.django_db
def test_schema_chat_returns_503_error_body_when_llm_is_down(monkeypatch, settings):
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = False
    monkeypatch.setattr(llm, "init_chat_model", lambda *a, **k: _DownModel())

    response = APIClient().post("/api/schemas/chat/", {"message": "규칙"}, format="json")

    assert response.status_code == 503
    assert response.json() == {
        "error_code": "SERVICE_UNAVAILABLE",
        "message": "검색 서버나 외부 AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.",
        "detail": {},
    }


def test_async_job_records_service_unavailable_reason():
    message = _failure_message(ServiceUnavailable())

    assert message == f"SERVICE_UNAVAILABLE: {ServiceUnavailable.default_detail}"
