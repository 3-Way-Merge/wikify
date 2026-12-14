"""LLM·임베딩 연결 정보를 `.env` 설정(`LLM_API_KEY` 등)에서 해석한다.

접두사(`S16`=SSAFY GMS, `sk-ant-`=Anthropic, `AIza`=Gemini, `sk-proj-`/`sk-svcacct-`=OpenAI)로
공급자·주소·기본 모델·임베딩 모델을 결정한다.
"""

from dataclasses import dataclass, field

from django.conf import settings

from wiki.errors import LlmKeyInvalid

# base_url을 비우면 SDK가 OPENAI_BASE_URL 등 전역 env를 읽을 수 있으므로 항상 명시한다.
OFFICIAL_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "google_genai": "https://generativelanguage.googleapis.com",
}
GMS_URLS = {
    "openai": "https://gms.ssafy.io/gmsapi/api.openai.com/v1",
    "anthropic": "https://gms.ssafy.io/gmsapi/api.anthropic.com",
    "google_genai": "https://gms.ssafy.io/gmsapi/generativelanguage.googleapis.com",
}

DEFAULT_CHAT_MODELS = {
    "openai": "gpt-6-luna",
    "anthropic": "claude-haiku-5-5",
    "google_genai": "gemini-3.8-flash",
    "gms": "claude-haiku-5-5",
}
DEFAULT_LIGHT_MODELS = {
    "openai": "gpt-6-luna",
    "anthropic": "claude-haiku-5-5",
    "google_genai": "gemini-3.5-flash-lite",
    "gms": "claude-haiku-5-5",
}
EMBEDDINGS = {
    "openai": "text-embedding-3-small",
    "google_genai": "gemini-embedding-2",
    "gms": "gemini-embedding-2",
}
_CHAT_FAMILIES = {
    "openai": ("gpt-",),
    "anthropic": ("claude-",),
    "google_genai": ("gemini-",),
    "gms": ("claude-", "gpt-", "gemini-"),
}
_EMBEDDING_FAMILIES = {
    "openai": ("text-embedding-",),
    "google_genai": ("gemini-embedding-",),
    "gms": ("text-embedding-", "gemini-embedding-"),
}
_PREFIXES = [
    ("sk-ant-", "anthropic"),
    ("AIza", "google_genai"),
    ("sk-proj-", "openai"),
    ("sk-svcacct-", "openai"),
    ("S16", "gms"),
]


@dataclass(frozen=True)
class ModelConfig:
    provider: str  # LangChain 공급자 이름 (openai | anthropic | google_genai)
    model: str
    api_key: str = field(repr=False)
    base_url: str = ""
    dimensions: int | None = None

    def embedding_kwargs(self) -> dict:
        """`init_embeddings(**kwargs)`에 그대로 넘길 공급자별 인자."""
        kwargs = {"model": self.model, "provider": self.provider}
        if self.api_key:
            kwargs["api_key"] = self.api_key
        if self.base_url:
            kwargs["base_url"] = self.base_url
        if self.provider == "openai":
            kwargs |= {"dimensions": self.dimensions, "check_embedding_ctx_length": False}
        elif self.provider == "google_genai":
            kwargs["output_dimensionality"] = self.dimensions
        return kwargs


def detect_provider(api_key: str) -> str | None:
    return next((provider for prefix, provider in _PREFIXES if api_key.startswith(prefix)), None)


def gms_route(model: str) -> str:
    """GMS 키 하나로 세 공급자를 쓴다. 모델 계열로 LangChain 공급자를 고른다."""
    for prefix, provider in (
        ("claude-", "anthropic"),
        ("gpt-", "openai"),
        ("gemini-", "google_genai"),
    ):
        if model.startswith(prefix):
            return provider
    raise LlmKeyInvalid()


def _pick(wanted: str, families: tuple[str, ...], default: str) -> str:
    return wanted if wanted and wanted.startswith(families) else default


def _server_model(provider: str, *, light: bool) -> str:
    wanted = settings.LLM_LIGHT_MODEL if light else settings.LLM_MODEL
    defaults = DEFAULT_LIGHT_MODELS if light else DEFAULT_CHAT_MODELS
    return _pick(wanted, _CHAT_FAMILIES[provider], defaults[provider])


def chat_config(light: bool = False) -> ModelConfig:
    """메인 호출(컴파일·Dreaming·RAG 답변) 또는 경량 호출(`light=True`)의 연결 정보."""
    provider = detect_provider(settings.LLM_API_KEY)
    if provider is None:
        raise LlmKeyInvalid()
    model = _server_model(provider, light=light)
    if provider == "gms":
        lc_provider = gms_route(model)
        return ModelConfig(lc_provider, model, settings.LLM_API_KEY, GMS_URLS[lc_provider])
    return ModelConfig(provider, model, settings.LLM_API_KEY, OFFICIAL_URLS[provider])


def chat_identity() -> tuple[str, str]:
    """Job 중복 판단용 `(공급자, 메인 모델)`. 키·주소는 넣지 않는다."""
    provider = detect_provider(settings.LLM_API_KEY)
    if provider is None:
        return ("", "")
    return provider, _server_model(provider, light=False)


def _embedding_source() -> tuple[str, str] | None:
    provider = detect_provider(settings.LLM_API_KEY)
    if provider not in EMBEDDINGS:
        return None
    model = _pick(settings.EMBEDDING_MODEL, _EMBEDDING_FAMILIES[provider], EMBEDDINGS[provider])
    return provider, model


def embedding_config() -> ModelConfig | None:
    """`None`이면 임베딩 없이 키워드 검색으로 폴백한다."""
    source = _embedding_source()
    if source is None:
        return None
    provider, model = source
    lc_provider = "openai" if model.startswith("text-embedding-") else "google_genai"
    urls = GMS_URLS if provider == "gms" else OFFICIAL_URLS
    return ModelConfig(
        lc_provider,
        model,
        settings.LLM_API_KEY,
        urls[lc_provider],
        settings.EMBEDDING_DIM,
    )


def embedding_model() -> str | None:
    """현재 색인에 쓰는 임베딩 모델 이름."""
    source = _embedding_source()
    return source[1] if source else None
