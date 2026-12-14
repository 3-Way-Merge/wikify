import anthropic
import httpx2
import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.load import dumpd
from pydantic import BaseModel

from wiki import credentials, llm
from wiki.errors import LlmKeyInvalid

GMS_ANTHROPIC = "https://gms.ssafy.io/gmsapi/api.anthropic.com"


class Answer(BaseModel):
    text: str


@pytest.fixture
def captured(monkeypatch):
    calls = []

    class _Model:
        def __init__(self, model):
            structured = model != "claude-haiku-5-5"
            self.profile = {"structured_output": structured}

        def with_structured_output(self, schema, method):
            calls[-1]["method"] = method
            return self

        def invoke(self, messages):
            return "ok"

    def fake_init(model, **kwargs):
        calls.append({"model": model, **kwargs})
        return _Model(model)

    monkeypatch.setattr(llm, "init_chat_model", fake_init)
    return calls


@pytest.fixture
def server_env(settings):
    settings.LLM_API_KEY, settings.LLM_MODEL = "sk-ant-server-key", "claude-sonnet-5-5"
    settings.LLM_LIGHT_MODEL, settings.EMBEDDING_MODEL = "", ""
    return settings


def test_server_key_without_gateway_goes_to_official_url(server_env, captured):
    llm.invoke_structured([("human", "x")], Answer)
    call = captured[0]
    assert call["base_url"] == "https://api.anthropic.com"
    assert call["api_key"] == "sk-ant-server-key"
    assert "http_client" not in call and "default_headers" not in call
    assert call["method"] == "json_schema"


def test_gms_server_key_routes_openai_models_to_the_gms_openai_path(server_env, captured):
    server_env.LLM_API_KEY, server_env.LLM_MODEL = "S16-server-key", "gpt-6-luna"
    llm.invoke_structured([("human", "x")], Answer)
    assert captured[0]["base_url"] == "https://gms.ssafy.io/gmsapi/api.openai.com/v1"
    assert "http_client" not in captured[0]


def test_light_call_uses_the_same_key_with_the_light_model(server_env, captured):
    server_env.LLM_API_KEY, server_env.LLM_LIGHT_MODEL = "S16-server-key", "gpt-5.4-mini"
    llm.invoke_structured([("human", "x")], Answer, light=True)
    call = captured[0]
    assert (call["model"], call["api_key"]) == ("gpt-5.4-mini", "S16-server-key")
    assert call["base_url"] == "https://gms.ssafy.io/gmsapi/api.openai.com/v1"


def test_model_without_native_structured_output_uses_tool_calling(server_env, captured):
    server_env.LLM_MODEL = "claude-haiku-5-5"
    llm.invoke_structured([("human", "x")], Answer)
    assert captured[0]["method"] == "function_calling"


def test_gms_anthropic_request_carries_x_api_key_and_maps_401(server_env, monkeypatch):
    # 실제 HTTP 요청을 가짜 transport로 받아, GMS 주소와 x-api-key 헤더가 실리는지 본다
    server_env.LLM_API_KEY = "S16-team-key-000000"
    server_env.LLM_MODEL = "claude-sonnet-5-5"
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(
            401, json={"type": "error", "error": {"type": "authentication_error"}}
        )

    real = anthropic.DefaultHttpxClient
    monkeypatch.setattr(
        anthropic,
        "DefaultHttpxClient",
        lambda **kw: real(transport=httpx2.MockTransport(handler), **kw),
    )

    with pytest.raises(LlmKeyInvalid):
        llm.invoke_structured([("human", "x")], Answer)

    assert str(seen[0].url).startswith(GMS_ANTHROPIC + "/v1/messages")
    assert seen[0].headers["x-api-key"] == "S16-team-key-000000"


def test_gateway_header_does_not_leak_through_repr_or_serialization():
    # default_headers는 repr·LangSmith 직렬화에 평문으로 남는다.
    # http 클라이언트 헤더는 직렬화에서 빠진다
    config = credentials.ModelConfig(
        "anthropic", "claude-sonnet-5-5", "gms-team-key-000000", GMS_ANTHROPIC
    )
    model = ChatAnthropic(model=config.model, **llm._client_options(config))
    assert "gms-team-key-000000" not in repr(model)
    assert "gms-team-key-000000" not in str(dumpd(model))
    assert "gms-team-key-000000" not in repr(config)
