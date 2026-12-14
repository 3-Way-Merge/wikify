import pytest

from wiki import credentials
from wiki.credentials import GMS_URLS, OFFICIAL_URLS, ModelConfig
from wiki.errors import LlmKeyInvalid


@pytest.fixture
def env(settings):
    settings.LLM_API_KEY, settings.LLM_MODEL = "sk-ant-server-key", ""
    settings.LLM_LIGHT_MODEL, settings.EMBEDDING_MODEL = "", ""
    settings.EMBEDDING_DIM = 768
    return settings


@pytest.mark.parametrize(
    ("key", "provider"),
    [
        ("sk-ant-api03-abc", "anthropic"),
        ("AIzaSyAbc", "google_genai"),
        ("sk-proj-abc", "openai"),
        ("sk-svcacct-abc", "openai"),
        ("S16P01-team-key", "gms"),
        ("sk-legacy-key", None),
        ("sk-or-v1-abc", None),
        ("gsk_groq", None),
    ],
)
def test_detect_provider_only_trusts_known_prefixes(key, provider):
    assert credentials.detect_provider(key) == provider


@pytest.mark.parametrize(
    ("server_key", "model", "chat", "embedding"),
    [
        (
            "S16-server-key",
            "",
            ("anthropic", "claude-haiku-5-5", GMS_URLS["anthropic"]),
            ("google_genai", "gemini-embedding-2", GMS_URLS["google_genai"]),
        ),
        (
            "S16-server-key",
            "gpt-6-luna",
            ("openai", "gpt-6-luna", GMS_URLS["openai"]),
            ("google_genai", "gemini-embedding-2", GMS_URLS["google_genai"]),
        ),
        (
            "sk-ant-server-key",
            "claude-sonnet-5-5",
            ("anthropic", "claude-sonnet-5-5", OFFICIAL_URLS["anthropic"]),
            None,
        ),
        (
            "AIza-server-key",
            "claude-sonnet-5-5",
            ("google_genai", "gemini-3.8-flash", OFFICIAL_URLS["google_genai"]),
            ("google_genai", "gemini-embedding-2", OFFICIAL_URLS["google_genai"]),
        ),
    ],
)
def test_server_key_decides_provider_route_and_embedding(env, server_key, model, chat, embedding):
    env.LLM_API_KEY, env.LLM_MODEL = server_key, model
    config = credentials.chat_config()
    assert (config.provider, config.model, config.base_url) == chat
    assert config.api_key == server_key
    assert "server-key" not in repr(config)
    emb = credentials.embedding_config()
    assert (emb and (emb.provider, emb.model, emb.base_url)) == embedding
    assert credentials.embedding_model() == (embedding[1] if embedding else None)
    if emb:
        assert emb.api_key == server_key and emb.dimensions == 768


@pytest.mark.parametrize("server_key", ["", "unknown-server-key"])
def test_no_usable_key_refuses_chat_and_uses_keyword_search(env, server_key):
    env.LLM_API_KEY = server_key
    with pytest.raises(LlmKeyInvalid):
        credentials.chat_config()
    assert credentials.embedding_config() is None and credentials.chat_identity() == ("", "")


def test_embedding_kwargs_use_each_providers_dimension_argument():
    openai_kwargs = ModelConfig(
        "openai", "text-embedding-3-small", "k", "u", 768
    ).embedding_kwargs()
    google_kwargs = ModelConfig(
        "google_genai", "gemini-embedding-2", "k", "u", 768
    ).embedding_kwargs()
    assert openai_kwargs["dimensions"] == 768 and "output_dimensionality" not in openai_kwargs
    assert openai_kwargs["check_embedding_ctx_length"] is False
    assert google_kwargs["output_dimensionality"] == 768 and "dimensions" not in google_kwargs


@pytest.mark.parametrize(
    ("server_key", "light_model", "expected"),
    [
        ("S16-server-key", "", ("anthropic", "claude-haiku-5-5", GMS_URLS["anthropic"])),
        ("S16-server-key", "gpt-5.4-mini", ("openai", "gpt-5.4-mini", GMS_URLS["openai"])),
        (
            "AIza-server-key",
            "",
            ("google_genai", "gemini-3.5-flash-lite", OFFICIAL_URLS["google_genai"]),
        ),
        (
            "sk-ant-server-key",
            "gpt-5.4-mini",
            ("anthropic", "claude-haiku-5-5", OFFICIAL_URLS["anthropic"]),
        ),
    ],
)
def test_light_model_uses_the_same_key_with_its_own_model(env, server_key, light_model, expected):
    env.LLM_API_KEY, env.LLM_LIGHT_MODEL, env.LLM_MODEL = server_key, light_model, "claude-opus-5-5"
    config = credentials.chat_config(light=True)
    assert (config.provider, config.model, config.base_url) == expected
    assert config.api_key == server_key


@pytest.mark.parametrize(
    ("server_key", "embedding_model", "expected"),
    [
        (
            "S16-server-key",
            "text-embedding-3-small",
            ("openai", "text-embedding-3-small", GMS_URLS["openai"]),
        ),
        (
            "S16-server-key",
            "gemini-embedding-2",
            ("google_genai", "gemini-embedding-2", GMS_URLS["google_genai"]),
        ),
        (
            "AIza-server-key",
            "text-embedding-3-small",
            ("google_genai", "gemini-embedding-2", OFFICIAL_URLS["google_genai"]),
        ),
        ("sk-ant-server-key", "gemini-embedding-2", None),
    ],
)
def test_embedding_model_setting_keeps_the_same_key(env, server_key, embedding_model, expected):
    env.LLM_API_KEY, env.EMBEDDING_MODEL = server_key, embedding_model
    config = credentials.embedding_config()
    assert (config and (config.provider, config.model, config.base_url)) == expected
    assert credentials.embedding_model() == (expected[1] if expected else None)
