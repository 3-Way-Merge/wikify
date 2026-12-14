import json
import pathlib
import threading
import time
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from django.db import connection
from rest_framework.test import APIClient

from wiki import llm_settings
from wiki.models import Job, LlmCredential

ROOT = pathlib.Path(__file__).resolve().parents[3]
URL = "/api/llm-settings/"
PROVIDERS = "/api/llm-settings/providers/"
ANTHROPIC_KEY = "sk-ant-api03-user-key-000000000000abcd"
OPENAI_KEY = "sk-proj-user-key-0000000000000000efgh"
GMS_KEY = "S16P01-team-gms-key-000wxyz"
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


def test_connecting_embedding_provider_reindexes_and_allows_model_selection(client):
    _connect(client, ANTHROPIC_KEY)
    body = _connect(client, OPENAI_KEY).json()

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
    assert LlmCredential.objects.get(provider="anthropic").main_model is None


@pytest.mark.parametrize(
    "key",
    ["sk-legacy-openai-or-other-key-0000", "gsk_unknown_service_key_000", "bad key", "short"],
)
def test_connect_rejects_invalid_keys_without_echoing(client, key):
    response = _connect(client, key)
    assert response.status_code == 400 and "api_key" in response.json()["detail"]
    assert key.encode() not in response.content and not LlmCredential.objects.exists()


def test_reconnecting_a_provider_replaces_its_key_only(client):
    _connect(client, GMS_KEY)
    _connect(client, ANTHROPIC_KEY)
    client.patch(URL, {"main": {"provider": "gms", "model": "gpt-6-luna"}}, format="json")
    _connect(client, "S16P01-new-team-key-0000new1")
    row = LlmCredential.objects.get(provider="gms")
    assert (row.key_hint, row.main_model) == ("new1", "gpt-6-luna")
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
    settings.LLM_API_KEY = "sk-ant-server-key-0000000000"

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


@pytest.mark.django_db(transaction=True)
def test_concurrent_first_connections_leave_one_main_and_one_light(settings, monkeypatch):
    monkeypatch.setattr(llm_settings, "start_job_once", lambda *a: SimpleNamespace(id="job"))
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
