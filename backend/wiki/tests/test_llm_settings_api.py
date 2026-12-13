import json
import pathlib

import httpx
import pytest
from cryptography.fernet import Fernet
from rest_framework.test import APIClient

from wiki import llm_settings
from wiki.models import Job, LlmCredential

ROOT = pathlib.Path(__file__).resolve().parents[3]
URL = "/api/llm-settings/"
PROVIDERS = "/api/llm-settings/providers/"
ANTHROPIC_KEY = "sk-ant-api03-user-key-000000000000abcd"
OPENAI_KEY = "sk-proj-user-key-0000000000000000efgh"
GMS_KEY = "S16P01-team-gms-key-000wxyz"
GEMINI_KEY = "AIzaSy-user-key-000000000"
# 공급자별 모델 목록 API: (주소, 키를 싣는 헤더, 헤더 값)
MODEL_LISTS = {
    "openai": ("https://api.openai.com/v1/models", "Authorization", "Bearer {}"),
    "anthropic": ("https://api.anthropic.com/v1/models", "x-api-key", "{}"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models", "x-goog-api-key", "{}"),
}
BODY_KEYS = {"source", "providers", "main", "light", "embedding", "reindex_job_id"}


@pytest.fixture
def client(settings, db):
    settings.DEV_BYPASS_AUTH = True
    settings.FERNET_KEY = Fernet.generate_key().decode()
    settings.LLM_API_KEY, settings.LLM_MODEL = "", ""
    settings.LLM_LIGHT_MODEL, settings.EMBEDDING_MODEL = "", ""
    return APIClient()


def _connect(client, api_key):
    return client.post(PROVIDERS, {"api_key": api_key}, format="json")


def _example(name):
    examples = json.loads((ROOT / "docs/contracts/api_examples.json").read_text("utf-8"))
    return next(e for e in examples[name]["examples"] if e["status"] == 200)["body"]


@pytest.fixture
def listed(monkeypatch):
    """공급자 모델 목록 API 응답을 정한다. {공급자: (키, 상태, 본문)}

    키가 그 공급자의 공식 주소로만, 정해진 헤더로만 가는지(주소에는 싣지 않는지)도 본다.
    """
    replies = {}

    def fake_get(url, headers, timeout, follow_redirects):
        assert follow_redirects is False
        for provider, (key, status, body) in replies.items():
            prefix, header, value = MODEL_LISTS[provider]
            if url.startswith(prefix):
                assert headers[header] == value.format(key) and key not in url
                return httpx.Response(status, json=body)
        raise httpx.ConnectError("unexpected")

    monkeypatch.setattr(llm_settings.httpx, "get", fake_get)
    return replies


def test_get_without_any_key_reports_none(client):
    body = client.get(URL).json()
    assert set(body) == BODY_KEYS == set(_example("GET /api/llm-settings/"))
    assert (body["source"], body["providers"], body["main"]) == ("none", [], None)


def test_server_key_shows_main_light_and_embedding(client, settings):
    settings.LLM_API_KEY, settings.LLM_LIGHT_MODEL = "S16-server-key", "gpt-5.4-mini"
    body = client.get(URL).json()
    assert body["source"] == "server" and body["providers"] == []
    assert body["main"] == {"provider": "gms", "model": "claude-haiku-5-5"}
    assert body["light"] == {"provider": "gms", "model": "gpt-5.4-mini"}
    assert body["embedding"] == {"provider": "gms", "model": "gemini-embedding-2"}


def test_first_connection_takes_main_and_light_and_hides_the_key(client):
    response = _connect(client, ANTHROPIC_KEY)

    body = response.json()
    assert response.status_code == 200 and set(body) == set(
        _example("POST /api/llm-settings/providers/")
    )
    assert body["source"] == "user"
    assert body["providers"] == [
        {
            "provider": "anthropic",
            "key_hint": "abcd",
            "models": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
            "embedding_model": None,
        }
    ]
    assert body["main"] == body["light"] == {"provider": "anthropic", "model": "claude-haiku-5-5"}
    assert body["embedding"] is None and body["reindex_job_id"] is None
    for text in (response.content, client.get(URL).content):
        assert ANTHROPIC_KEY.encode() not in text and b"api_key" not in text
    assert ANTHROPIC_KEY not in LlmCredential.objects.get().api_key_encrypted


def test_models_are_loaded_from_the_provider_and_choices_span_connections(client, listed):
    listed["openai"] = (
        OPENAI_KEY,
        200,
        {
            "data": [
                {"id": "gpt-6-sol"},
                {"id": "gpt-6-luna"},
                {"id": "gpt-4o-realtime"},
                {"id": "dall-e-3"},
            ]
        },
    )
    listed["anthropic"] = (
        ANTHROPIC_KEY,
        200,
        {"data": [{"id": "claude-sonnet-5-5"}, {"id": "claude-haiku-5-5"}]},
    )
    _connect(client, ANTHROPIC_KEY)
    body = _connect(client, OPENAI_KEY).json()

    openai = next(p for p in body["providers"] if p["provider"] == "openai")
    assert openai["models"] == ["gpt-6-luna", "gpt-6-sol"]  # 채팅 모델만, 정렬
    # 먼저 연결한 공급자가 맡은 선택은 그대로, 임베딩은 임베딩이 되는 OpenAI가 맡는다
    assert body["main"] == {"provider": "anthropic", "model": "claude-haiku-5-5"}
    assert body["embedding"] == {"provider": "openai", "model": "text-embedding-3-small"}
    assert Job.objects.get(pk=body["reindex_job_id"]).job_type == "reindex"

    chosen = client.patch(
        URL,
        {
            "main": {"provider": "openai", "model": "gpt-6-sol"},
            "light": {"provider": "anthropic", "model": "claude-haiku-5-5"},
        },
        format="json",
    )
    assert chosen.status_code == 200 and set(chosen.json()) == set(
        _example("PATCH /api/llm-settings/")
    )
    assert chosen.json()["main"] == {"provider": "openai", "model": "gpt-6-sol"}
    assert LlmCredential.objects.get(provider="anthropic").main_model is None  # 한 행만 맡는다


def test_gemini_model_list_keeps_only_generate_content_models(client, listed):
    listed["gemini"] = (
        GEMINI_KEY,
        200,
        {
            "models": [
                {
                    "name": "models/gemini-3.8-flash",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-embedding-2",
                    "supportedGenerationMethods": ["embedContent"],
                },
                {"name": "models/imagen-4", "supportedGenerationMethods": ["predict"]},
                # generateContent를 광고하지만 텍스트 JSON을 내지 못하는 모델
                {
                    "name": "models/gemini-3.8-flash-tts",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/gemini-3-pro-image",
                    "supportedGenerationMethods": ["generateContent"],
                },
            ]
        },
    )
    body = _connect(client, GEMINI_KEY).json()
    assert body["providers"][0]["models"] == ["gemini-3.8-flash"]
    assert body["main"] == {"provider": "gemini", "model": "gemini-3.8-flash"}


@pytest.mark.parametrize(
    ("provider", "key", "status"),
    [
        ("openai", OPENAI_KEY, 401),
        ("openai", OPENAI_KEY, 403),
        ("anthropic", ANTHROPIC_KEY, 401),
        # Gemini는 잘못된 키를 400(INVALID_ARGUMENT, API_KEY_INVALID)으로 거부한다
        ("gemini", GEMINI_KEY, 400),
    ],
)
def test_provider_rejecting_the_key_stores_nothing(client, listed, provider, key, status):
    listed[provider] = (key, status, {"error": {"message": f"Incorrect API key …{key[-4:]}"}})
    response = _connect(client, key)
    assert response.status_code == 400 and response.json()["error_code"] == "LLM_KEY_INVALID"
    assert not LlmCredential.objects.exists() and key[-4:].encode() not in response.content


def test_reconnect_keeps_the_chosen_model_when_the_list_api_fails(client, listed):
    listed["openai"] = (OPENAI_KEY, 200, {"data": [{"id": "gpt-4.1"}, {"id": "gpt-6-luna"}]})
    _connect(client, OPENAI_KEY)
    client.patch(URL, {"main": {"provider": "openai", "model": "gpt-4.1"}}, format="json")

    listed["openai"] = (OPENAI_KEY, 503, {})  # 다시 연결하는 순간 목록 API가 잠깐 실패
    body = _connect(client, OPENAI_KEY).json()

    assert body["main"] == {"provider": "openai", "model": "gpt-4.1"}
    assert body["providers"][0]["models"] == ["gpt-4.1", "gpt-6-luna"]


def test_reconnect_resets_a_choice_that_left_the_model_list(client, listed):
    listed["openai"] = (OPENAI_KEY, 200, {"data": [{"id": "gpt-6-sol"}, {"id": "gpt-6-luna"}]})
    _connect(client, OPENAI_KEY)
    client.patch(URL, {"main": {"provider": "openai", "model": "gpt-6-sol"}}, format="json")

    listed["openai"] = (OPENAI_KEY, 200, {"data": [{"id": "gpt-6-luna"}]})
    body = _connect(client, OPENAI_KEY).json()

    assert body["main"] == {"provider": "openai", "model": "gpt-6-luna"}
    assert LlmCredential.objects.exclude(main_model=None).count() == 1


def test_provider_unreachable_falls_back_to_the_catalog(client, listed):
    listed["openai"] = (OPENAI_KEY, 503, {})
    body = _connect(client, OPENAI_KEY).json()
    assert body["providers"][0]["models"] == ["gpt-6-luna", "gpt-6-sol", "gpt-5.4-mini"]


@pytest.mark.parametrize(
    "key", ["sk-legacy-openai-or-other-key-0000", "gsk_unknown_service_key_000"]
)
def test_connect_rejects_keys_whose_provider_is_unknown(client, key):
    response = _connect(client, key)
    assert response.status_code == 400 and "api_key" in response.json()["detail"]
    assert key.encode() not in response.content and not LlmCredential.objects.exists()


@pytest.mark.parametrize("bad", ["bad key with spaces", "sk-ant-\nkey-000000", "short"])
def test_connect_rejects_malformed_key_without_echoing_it(client, bad):
    response = _connect(client, bad)
    assert response.status_code == 400 and bad.encode() not in response.content


def test_reconnecting_a_provider_replaces_its_key_only(client):
    _connect(client, GMS_KEY)
    _connect(client, ANTHROPIC_KEY)
    client.patch(URL, {"main": {"provider": "gms", "model": "gpt-6-luna"}}, format="json")
    _connect(client, "S16P01-new-team-key-0000new1")
    row = LlmCredential.objects.get(provider="gms")
    assert (row.key_hint, row.main_model) == ("new1", "gpt-6-luna")  # 고른 기본 모델은 그대로
    assert LlmCredential.objects.exclude(main_model=None).count() == 1
    assert LlmCredential.objects.exclude(light_model=None).count() == 1


def test_every_ok_example_has_the_settings_body_shape():
    examples = json.loads((ROOT / "docs/contracts/api_examples.json").read_text("utf-8"))
    names = [k for k in examples if "/api/llm-settings/" in k]
    bodies = [e["body"] for k in names for e in examples[k]["examples"] if e["status"] == 200]
    assert len(names) == 4 and bodies and all(set(b) == BODY_KEYS for b in bodies)


def test_select_refuses_models_outside_connected_providers(client):
    assert (
        client.patch(URL, {"main": {"provider": "gms", "model": "x"}}, format="json").status_code
        == 404
    )
    _connect(client, ANTHROPIC_KEY)
    for choice in (
        {"provider": "openai", "model": "gpt-6-sol"},
        {"provider": "anthropic", "model": "secret-looking-model"},
    ):
        response = client.patch(URL, {"main": choice}, format="json")
        assert response.status_code == 400 and b"secret-looking-model" not in response.content
    assert client.patch(URL, {}, format="json").status_code == 400


def test_disconnect_hands_choices_to_the_remaining_connection(client):
    _connect(client, ANTHROPIC_KEY)
    _connect(client, GMS_KEY)

    body = client.delete(PROVIDERS + "anthropic/").json()

    assert set(body) == set(_example("DELETE /api/llm-settings/providers/{provider}/"))
    assert [p["provider"] for p in body["providers"]] == ["gms"]
    assert body["main"] == body["light"] == {"provider": "gms", "model": "claude-haiku-5-5"}
    assert client.delete(PROVIDERS + "anthropic/").status_code == 404


def test_last_disconnect_returns_to_the_server_key_and_reindexes(client, settings):
    _connect(client, GMS_KEY)
    settings.LLM_API_KEY = "sk-ant-server-key-0000000000"  # 서버 키는 임베딩이 없는 Anthropic

    body = client.delete(PROVIDERS + "gms/").json()

    assert (body["source"], body["embedding"]) == ("server", None)
    assert Job.objects.get(pk=body["reindex_job_id"]).job_type == "reindex"


def test_internal_token_cannot_change_keys(client, settings):
    settings.DEV_BYPASS_AUTH = False
    settings.INTERNAL_API_TOKEN = "internal"
    response = APIClient().post(
        PROVIDERS,
        {"api_key": ANTHROPIC_KEY},
        format="json",
        headers={"X-Internal-Token": "internal"},
    )
    assert response.status_code == 401 and not LlmCredential.objects.exists()


def test_missing_fernet_key_refuses_to_store(client, settings):
    settings.FERNET_KEY = ""
    response = _connect(client, ANTHROPIC_KEY)
    assert response.status_code == 500 and not LlmCredential.objects.exists()


@pytest.fixture
def cli_login(monkeypatch, settings):
    from wiki import llm_cli

    settings.LLM_SUBSCRIPTION_CLIS = ["claude_cli", "codex_cli"]
    checked = []
    monkeypatch.setattr(llm_cli, "check_login", checked.append)
    # 테스트가 설치된 codex를 실제로 실행하지 않게 한다
    monkeypatch.setattr(llm_cli, "codex_tools_safe", lambda: True)
    return checked


def _subscribe(client, subscription, **extra):
    return client.post(PROVIDERS, {"subscription": subscription, **extra}, format="json")


def test_subscription_cli_connects_without_a_key_or_embedding(client, cli_login):
    body = _subscribe(client, "claude").json()

    assert cli_login == ["claude_cli"]  # 로그인 상태만 확인하고 모델은 부르지 않는다
    assert body["providers"] == [
        {
            "provider": "claude_cli",
            "key_hint": None,
            "models": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
            "embedding_model": None,
        }
    ]
    assert body["main"] == {"provider": "claude_cli", "model": "claude-haiku-5-5"}
    assert body["embedding"] is None  # 구독 CLI는 임베딩이 없어 키워드 검색
    assert LlmCredential.objects.get().api_key_encrypted is None


def test_subscription_and_api_key_connections_mix_for_main_and_light(client, cli_login):
    _subscribe(client, "claude")
    _connect(client, GMS_KEY)
    body = client.patch(
        URL,
        {
            "main": {"provider": "claude_cli", "model": "claude-sonnet-5-5"},
            "light": {"provider": "gms", "model": "claude-haiku-5-5"},
        },
        format="json",
    ).json()
    assert body["main"] == {"provider": "claude_cli", "model": "claude-sonnet-5-5"}
    assert body["light"] == {"provider": "gms", "model": "claude-haiku-5-5"}
    assert body["embedding"] == {"provider": "gms", "model": "gemini-embedding-2"}


def test_subscription_cli_refuses_pasted_tokens_and_disabled_clis(client, cli_login, settings):
    pasted = _subscribe(client, "codex", api_key="oauth-token-0000000000")
    assert pasted.status_code == 400 and b"oauth-token" not in pasted.content

    settings.LLM_SUBSCRIPTION_CLIS = []
    disabled = _subscribe(client, "claude")
    assert disabled.status_code == 400 and not LlmCredential.objects.exists()
    assert cli_login == []


def test_unknown_subscription_is_refused_without_echoing_it(client, cli_login):
    response = _subscribe(client, "gemini-oauth-0000")
    assert response.status_code == 400 and b"gemini-oauth" not in response.content


def test_codex_whose_tools_cannot_be_turned_off_is_refused(client, cli_login, monkeypatch):
    from wiki import llm_cli

    monkeypatch.setattr(llm_cli, "codex_tools_safe", lambda: False)
    response = _subscribe(client, "codex")
    assert response.status_code == 400 and not LlmCredential.objects.exists()
    assert cli_login == []  # 도구 검사에서 멈추고 로그인 확인까지 가지 않는다


def test_disabled_cli_hands_its_roles_over_and_cannot_be_chosen(client, cli_login, settings):
    _subscribe(client, "claude")
    settings.LLM_SUBSCRIPTION_CLIS = ["codex_cli"]  # 운영자가 Claude 연동을 끔

    body = _connect(client, GMS_KEY).json()
    assert body["main"] == {"provider": "gms", "model": "claude-haiku-5-5"}
    assert body["light"]["provider"] == "gms"

    choice = {"provider": "claude_cli", "model": "claude-sonnet-5-5"}
    assert client.patch(URL, {"main": choice}, format="json").status_code == 400

    settings.LLM_SUBSCRIPTION_CLIS = ["claude_cli"]  # 다시 켜면 고를 수 있다
    assert client.patch(URL, {"main": choice}, format="json").json()["main"] == choice


def test_subscription_cli_not_logged_in_is_refused(client, settings, monkeypatch):
    settings.LLM_SUBSCRIPTION_CLIS = ["claude_cli"]
    from wiki import llm_cli
    from wiki.errors import LlmKeyInvalid

    def not_logged_in(provider):
        raise LlmKeyInvalid()

    monkeypatch.setattr(llm_cli, "check_login", not_logged_in)
    response = _subscribe(client, "claude")
    assert response.status_code == 400 and response.json()["error_code"] == "LLM_KEY_INVALID"
    assert not LlmCredential.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_first_connections_leave_one_main_and_one_light(settings, monkeypatch):
    # gunicorn 워커 둘이 동시에 첫 연결을 받아도 기본·라이트는 각각 한 연결만 맡는다(advisory lock)
    import threading
    import time
    from types import SimpleNamespace

    from django.db import connection

    # 실제 커밋이 일어나므로 재색인 Job 스레드가 테스트 뒤에 DB를 건드리지 않게 막는다
    monkeypatch.setattr(llm_settings, "start_job_once", lambda *a: SimpleNamespace(id="job"))
    # 두 요청이 "아직 기본을 맡은 연결이 없다"를 함께 보도록 경쟁 구간을 늘린다
    fill = llm_settings._fill_missing_choices

    def slow_fill():
        time.sleep(0.3)
        fill()

    monkeypatch.setattr(llm_settings, "_fill_missing_choices", slow_fill)

    settings.DEV_BYPASS_AUTH = True
    settings.FERNET_KEY = Fernet.generate_key().decode()
    settings.LLM_API_KEY = ""
    barrier, results = threading.Barrier(2), []

    def connect(key):
        try:
            barrier.wait()
            results.append(APIClient().post(PROVIDERS, {"api_key": key}, format="json").status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=connect, args=(k,)) for k in (ANTHROPIC_KEY, GMS_KEY)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results == [200, 200]
    assert LlmCredential.objects.count() == 2
    assert LlmCredential.objects.exclude(main_model=None).count() == 1
    assert LlmCredential.objects.exclude(light_model=None).count() == 1
