import pytest
from cryptography.fernet import Fernet

from wiki import credentials
from wiki.credentials import GMS_URLS, OFFICIAL_URLS, ModelConfig
from wiki.errors import LlmKeyInvalid
from wiki.models import LlmCredential


@pytest.fixture
def env(settings):
    settings.FERNET_KEY = Fernet.generate_key().decode()
    settings.LLM_API_KEY, settings.LLM_MODEL = "sk-ant-server-key", ""
    settings.LLM_LIGHT_MODEL, settings.EMBEDDING_MODEL = "", ""
    settings.EMBEDDING_DIM = 768
    return settings


def _row(provider, main_model=None, light_model=None, api_key="secret-key-0000000000"):
    """연결 하나. 기본·라이트를 맡으면 그 모델을 준다(전체에서 각각 한 행)."""
    return LlmCredential.objects.create(
        provider=provider,
        api_key_encrypted=credentials.encrypt(api_key),
        main_model=main_model,
        light_model=light_model,
    )


@pytest.mark.parametrize(
    ("key", "provider"),
    [
        ("sk-ant-api03-abc", "anthropic"),
        ("AIzaSyAbc", "gemini"),
        ("sk-proj-abc", "openai"),
        ("sk-svcacct-abc", "openai"),
        ("S16P01-team-key", "gms"),
        ("sk-legacy-key", None),  # 예전 형식은 다른 서비스 키와 구분되지 않아 추측하지 않는다
        ("sk-or-v1-abc", None),
        ("gsk_groq", None),
    ],
)
def test_detect_provider_only_trusts_known_prefixes(key, provider):
    assert credentials.detect_provider(key) == provider


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("server_key", "model", "chat", "embedding"),
    [
        # GMS 키 하나로 채팅은 GMS Anthropic 경로, 임베딩은 GMS Gemini 경로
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
        # 그 공급자의 목록에 없는 LLM_MODEL은 무시하고 기본 모델을 쓴다
        (
            "AIza-server-key",
            "claude-sonnet-5-5",
            ("google_genai", "gemini-3.8-flash", OFFICIAL_URLS["google_genai"]),
            ("google_genai", "gemini-embedding-2", OFFICIAL_URLS["google_genai"]),
        ),
    ],
)
def test_server_key_alone_decides_provider_route_and_embedding(
    env, server_key, model, chat, embedding
):
    env.LLM_API_KEY, env.LLM_MODEL = server_key, model
    config = credentials.chat_config()
    assert (config.provider, config.model, config.base_url) == chat
    assert config.api_key == server_key
    emb = credentials.embedding_config()
    assert (emb and (emb.provider, emb.model, emb.base_url)) == embedding
    assert credentials.embedding_model() == (embedding[1] if embedding else None)
    if emb:
        assert emb.api_key == server_key and emb.dimensions == 768


@pytest.mark.django_db
@pytest.mark.parametrize("server_key", ["", "unknown-server-key"])
def test_no_usable_key_refuses_chat_and_uses_keyword_search(env, server_key):
    env.LLM_API_KEY = server_key
    with pytest.raises(LlmKeyInvalid):
        credentials.chat_config()
    assert credentials.embedding_config() is None and credentials.chat_identity() == ("", "")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("provider", "model", "langchain", "base_url"),
    [
        ("openai", "gpt-6-luna", "openai", OFFICIAL_URLS["openai"]),
        ("anthropic", "claude-haiku-5-5", "anthropic", OFFICIAL_URLS["anthropic"]),
        ("gemini", "gemini-3.8-flash", "google_genai", OFFICIAL_URLS["google_genai"]),
        ("gms", "claude-haiku-5-5", "anthropic", GMS_URLS["anthropic"]),
        ("gms", "gpt-6-luna", "openai", GMS_URLS["openai"]),
        ("gms", "gemini-3.8-flash", "google_genai", GMS_URLS["google_genai"]),
    ],
)
def test_registered_key_routes_by_provider(env, provider, model, langchain, base_url):
    _row(provider, main_model=model, light_model=model)
    config = credentials.chat_config()
    assert (config.provider, config.model, config.base_url) == (langchain, model, base_url)
    assert config.api_key == "secret-key-0000000000"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("openai", ("openai", "text-embedding-3-small", OFFICIAL_URLS["openai"])),
        ("gemini", ("google_genai", "gemini-embedding-2", OFFICIAL_URLS["google_genai"])),
        ("gms", ("google_genai", "gemini-embedding-2", GMS_URLS["google_genai"])),
        ("anthropic", None),
    ],
)
def test_registered_key_embedding_or_keyword_fallback(env, provider, expected):
    # 등록 키로 임베딩을 못 만들면 서버 키(GMS)로 임베딩할 수 있어도 그쪽으로 넘어가지 않는다
    env.LLM_API_KEY = "S16-server-key"
    _row(provider, main_model="m", light_model="m")
    config = credentials.embedding_config()
    if expected is None:
        assert config is None and credentials.embedding_model() is None
    else:
        assert (config.provider, config.model, config.base_url) == expected
        assert config.dimensions == 768 and credentials.embedding_model() == expected[1]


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


@pytest.mark.django_db
def test_changed_fernet_key_refuses_instead_of_falling_back_to_server(env):
    _row("anthropic", "claude-haiku-5-5", "claude-haiku-5-5")
    env.FERNET_KEY = Fernet.generate_key().decode()
    with pytest.raises(LlmKeyInvalid):
        credentials.chat_config()


@pytest.mark.django_db
def test_config_repr_and_stored_row_never_hold_the_plain_key(env):
    row = _row("gms", "claude-haiku-5-5", "claude-haiku-5-5")
    assert "secret-key-0000000000" not in repr(credentials.chat_config())
    assert "secret-key-0000000000" not in row.api_key_encrypted


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("server_key", "light_model", "expected"),
    [
        ("S16-server-key", "", ("anthropic", "claude-haiku-5-5", GMS_URLS["anthropic"])),
        # GMS 키 하나로 다른 계열의 경량 모델도 고른다(모델 이름만 바꿈)
        ("S16-server-key", "gpt-5.4-mini", ("openai", "gpt-5.4-mini", GMS_URLS["openai"])),
        (
            "AIza-server-key",
            "",
            ("google_genai", "gemini-3.5-flash-lite", OFFICIAL_URLS["google_genai"]),
        ),
        # 그 키로 부를 수 없는 계열이면 무시하고 공급자 기본값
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


@pytest.mark.django_db
def test_main_and_light_can_come_from_different_connections(env):
    # 예: 기본은 OpenAI 키의 gpt-6-sol, 라이트는 Anthropic 키의 Haiku. env 모델 설정은 쓰지 않는다
    env.LLM_LIGHT_MODEL = "claude-sonnet-5-5"
    _row("openai", main_model="gpt-6-sol", api_key="openai-user-key-0000")
    _row("anthropic", light_model="claude-haiku-5-5", api_key="anthropic-user-key-00")
    main, light = credentials.chat_config(), credentials.chat_config(light=True)
    assert (main.provider, main.model, main.api_key) == (
        "openai",
        "gpt-6-sol",
        "openai-user-key-0000",
    )
    assert (light.provider, light.model, light.api_key) == (
        "anthropic",
        "claude-haiku-5-5",
        "anthropic-user-key-00",
    )
    assert credentials.chat_identity() == ("openai", "gpt-6-sol")


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("providers", "expected"),
    [
        (["openai", "gemini"], "gemini"),  # 여럿이면 GMS → Gemini → OpenAI 순
        (["anthropic", "openai"], "openai"),
        (["anthropic"], None),
    ],
)
def test_embedding_picks_a_connection_that_can_embed(env, providers, expected):
    for i, provider in enumerate(providers):
        _row(provider, main_model="m" if i == 0 else None, light_model="m" if i == 0 else None)
    config = credentials.embedding_config()
    assert (config.base_url if config else None) == (
        OFFICIAL_URLS["google_genai" if expected == "gemini" else "openai"] if expected else None
    )


@pytest.mark.django_db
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
        # Gemini 키로는 OpenAI 임베딩을 부를 수 없어 기본 모델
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


@pytest.mark.django_db
def test_env_model_settings_do_not_apply_to_user_connections(env):
    # env 모델 설정은 서버 키(개발 단계)에만 쓴다. 사용자가 고른 모델·임베딩 규칙이 이긴다
    env.LLM_MODEL, env.LLM_LIGHT_MODEL = "claude-opus-5-5", "gpt-5.4-mini"
    env.EMBEDDING_MODEL = "text-embedding-3-small"
    _row("gms", main_model="claude-sonnet-5-5", light_model="claude-haiku-5-5")
    assert credentials.chat_config().model == "claude-sonnet-5-5"
    assert credentials.chat_config(light=True).model == "claude-haiku-5-5"
    assert credentials.embedding_model() == "gemini-embedding-2"
