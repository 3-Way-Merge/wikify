"""LLM·임베딩 연결 정보를 정한다: 사용자가 연결한 공급자(BYOK)가 우선이고, 없으면 서버 키(env).

서버 키도 `LLM_API_KEY` 하나이고 등록 키와 같은 규칙(접두사 → 공급자·주소·임베딩)으로 해석한다.

docs/SPEC.md §5, docs/adr/0002-byok-llm-keys.md. search_rag가 `embedding_config()`를
읽으므로 이 모듈은 settings·wiki.models·wiki.errors만 import한다(search_rag.contracts를 끌어오는
services·versions를 import하면 순환이 생긴다).

두 출처를 필드 단위로 섞지 않는다. 등록 키가 있으면 주소·헤더·모델까지 모두 그 행에서 만들고,
없으면 서버 키만 쓴다.
"""

import re
from dataclasses import dataclass, field

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from wiki.errors import LlmKeyInvalid
from wiki.models import LlmCredential

# base_url을 비우면 SDK가 env(OPENAI_BASE_URL 등)를 읽어 키가 다른 곳으로 갈 수 있다.
# 그래서 항상 명시한다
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

Provider = LlmCredential.Provider
# 등록 공급자별 채팅 모델 (첫째가 기본). 이름은 GMS 가이드 목록(2026-12-11)에 있는 것만 쓴다.
# SPEC §5 "모델명을 코드에 하드코딩하지 않음"의 예외다: 사용자가 고를 목록이므로 코드가 기준이다
CHAT_MODELS = {
    Provider.OPENAI: ["gpt-6-luna", "gpt-6-sol", "gpt-5.4-mini"],
    Provider.ANTHROPIC: ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
    Provider.GEMINI: ["gemini-3.8-flash", "gemini-3.5-flash-lite"],
    Provider.GMS: ["claude-haiku-5-5", "claude-sonnet-5-5", "gpt-6-luna", "gemini-3.8-flash"],
    # 구독 요금제 CLI. 목록 API가 없어 카탈로그만 쓴다. Codex 구독 모델 이름은 [미확인]
    Provider.CLAUDE_CLI: ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
    Provider.CODEX_CLI: ["gpt-6-luna", "gpt-6-sol"],
}
# 서버에 설치·로그인한 공식 CLI로 부르는 구독 요금제 (wiki/llm_cli.py). 키도 임베딩도 없다
CLI_PROVIDERS = {Provider.CLAUDE_CLI, Provider.CODEX_CLI}
# 경량 호출(토픽 신규성 필터 등) 기본 모델. env `LLM_LIGHT_MODEL`로 바꿀 수 있다
LIGHT_MODELS = {
    Provider.OPENAI: "gpt-6-luna",
    Provider.ANTHROPIC: "claude-haiku-5-5",
    Provider.GEMINI: "gemini-3.5-flash-lite",
    Provider.GMS: "claude-haiku-5-5",
    Provider.CLAUDE_CLI: "claude-haiku-5-5",
    Provider.CODEX_CLI: "gpt-6-luna",
}
# 키로 만들 수 있는 임베딩의 기본 모델. env `EMBEDDING_MODEL`로 바꿀 수 있다.
# 여기에 없는 공급자는 키워드 검색으로 간다(ADR 0001 A′)
EMBEDDINGS = {
    Provider.OPENAI: "text-embedding-3-small",
    Provider.GEMINI: "gemini-embedding-2",
    Provider.GMS: "gemini-embedding-2",
}
# env로 모델 이름만 바꿀 때, 그 키로 부를 수 있는 계열인지 본다(GMS 키 하나로 세 공급자를 쓴다).
# 맞지 않으면 무시하고 기본 모델을 쓴다
_CHAT_FAMILIES = {
    Provider.OPENAI: ("gpt-",),
    Provider.ANTHROPIC: ("claude-",),
    Provider.GEMINI: ("gemini-",),
    Provider.GMS: ("claude-", "gpt-", "gemini-"),
}
# 임베딩이 되는 공급자를 여러 개 연결했을 때 고르는 순서. Gemini를 OpenAI보다 앞에 둔다
# (text-embedding-3-small은 한국어 검색 품질이 낮다는 보고, docs/adr/0001 §5.2)
EMBEDDING_PRIORITY = [Provider.GMS, Provider.GEMINI, Provider.OPENAI]
_EMBEDDING_FAMILIES = {
    Provider.OPENAI: ("text-embedding-",),
    Provider.GEMINI: ("gemini-embedding-",),
    Provider.GMS: ("text-embedding-", "gemini-embedding-"),
}
_LANGCHAIN = {
    Provider.OPENAI: "openai",
    Provider.ANTHROPIC: "anthropic",
    Provider.GEMINI: "google_genai",
}
# 키 접두사로 공급자를 정한다(사용자가 고르지 않음). 확실한 접두사만 받고 나머지는 거부한다.
# 예전 형식 `sk-` OpenAI 키는 DeepSeek 같은 다른 서비스 키와 구분되지 않는다.
# 잘못 인식해 키를 OpenAI로 보내지 않도록 받지 않는다
_PREFIXES = [
    ("sk-ant-", Provider.ANTHROPIC),
    ("AIza", Provider.GEMINI),
    ("sk-proj-", Provider.OPENAI),
    ("sk-svcacct-", Provider.OPENAI),
    ("S16", Provider.GMS),  # SSAFY GMS 키는 항상 S16으로 시작한다(팀 확인, 2026-12-11)
]
# 출력 가능한 ASCII만 받는다. 줄바꿈 같은 제어 문자는 헤더 주입과,
# 오류 문구에 키가 실려 새는 것을 막으려고 거부한다
KEY_PATTERN = re.compile(r"[\x21-\x7e]{8,512}")


@dataclass(frozen=True)
class ModelConfig:
    provider: str  # LangChain 공급자 이름 (openai | anthropic | google_genai | ...)
    model: str
    api_key: str = field(repr=False)
    base_url: str = ""  # 비어 있으면 넘기지 않는다 (env에 알 수 없는 공급자를 적었을 때만)
    dimensions: int | None = None  # 임베딩만

    def embedding_kwargs(self) -> dict:
        """`init_embeddings(**kwargs)`에 그대로 넘길 값.

        차원 인자 이름이 공급자마다 달라 여기서 맞춘다.

        google_genai에 `dimensions`를 주면 조용히 버려져 3072차원이 나온다.
        """
        kwargs = {"model": self.model, "provider": self.provider}
        if self.api_key:
            kwargs["api_key"] = self.api_key
        if self.base_url:
            kwargs["base_url"] = self.base_url
        if self.provider == "openai":
            # 섹션 입력은 8k 토큰보다 짧다. 켜 두면 첫 호출에 tiktoken 파일을 외부에서 내려받는다
            kwargs |= {"dimensions": self.dimensions, "check_embedding_ctx_length": False}
        elif self.provider == "google_genai":
            kwargs["output_dimensionality"] = self.dimensions
        return kwargs


def detect_provider(api_key: str) -> str | None:
    return next((provider for prefix, provider in _PREFIXES if api_key.startswith(prefix)), None)


def gms_route(model: str) -> str:
    """GMS 키 하나로 세 공급자를 쓴다. 모델 계열로 LangChain 공급자를 고른다.

    LangChain 추론에 맡기면 gemini가 google_vertexai로 잡힌다.
    """
    for prefix, provider in (
        ("claude-", "anthropic"),
        ("gpt-", "openai"),
        ("gemini-", "google_genai"),
    ):
        if model.startswith(prefix):
            return provider
    raise LlmKeyInvalid()


def encrypt(api_key: str) -> str:
    return _fernet().encrypt(api_key.encode()).decode()


def connections() -> list[LlmCredential]:
    """사용자가 연결한 공급자들(공급자마다 한 행). 하나라도 있으면 서버 키는 쓰지 않는다."""
    return list(LlmCredential.objects.order_by("created_at", "id"))


def server_key() -> tuple[str, str, str] | None:
    """서버 기본 키(env `LLM_API_KEY` 하나)를 (공급자, 키, 메인 모델)로.

    접두사를 모르는 키면 None이다.
    """
    provider = detect_provider(settings.LLM_API_KEY)
    if provider is None:
        return None
    return provider, settings.LLM_API_KEY, _server_model(provider, light=False)


def chat_config(light: bool = False) -> ModelConfig:
    """메인 호출(컴파일·Dreaming·RAG 답변) 또는 경량 호출(`light=True`)의 연결 정보.

    사용자가 연결한 공급자가 있으면 기본·라이트 모델을 맡은 연결을 쓰고, 없으면 서버 키를 쓴다.
    다른 파트도 키를 따로 두지 않고 이 함수(보통 `wiki.llm.invoke_structured`)로 같은 키를 쓴다.
    """
    rows = connections()
    if rows:
        field = "light_model" if light else "main_model"
        row = next((r for r in rows if getattr(r, field)), None)
        if row is None:  # 연결은 있는데 맡은 모델이 없다(불변식이 깨짐)
            raise LlmKeyInvalid()
        if row.provider in CLI_PROVIDERS:
            if row.provider not in settings.LLM_SUBSCRIPTION_CLIS:  # 연결 뒤 운영자가 껐다
                raise LlmKeyInvalid()
            return ModelConfig(row.provider, getattr(row, field), "")
        return _chat(row.provider, _decrypt(row), getattr(row, field))
    server = server_key()
    if server is None:  # 연결한 공급자도 서버 키도 없다
        raise LlmKeyInvalid()
    provider, api_key, _ = server
    return _chat(provider, api_key, _server_model(provider, light=light))


def chat_identity() -> tuple[str, str]:
    """Job 중복 판단용 (공급자, 메인 모델). 키·주소는 넣지 않는다(SPEC §5 input_hash 규칙)."""
    row = next((r for r in connections() if r.main_model), None)
    if row is not None:
        return row.provider, row.main_model
    server = server_key()
    return (server[0], server[2]) if server else ("", "")


def embedding_config() -> ModelConfig | None:
    """None이면 임베딩 없이 키워드 검색으로 간다.

    연결한 공급자가 있으면 그중 임베딩이 되는 공급자(`EMBEDDING_PRIORITY` 순)를 쓰고,
    없으면 None이다.
    연결한 공급자로 임베딩을 만들 수 없을 때 서버 키로 넘어가지 않는다.
    자기 키를 연결한 사용자의 노트를 서버 공급자로 보내지 않기 위해서다.
    """
    source = _embedding_source()
    if source is None:
        return None
    provider, row, model = source
    api_key = _decrypt(row) if row is not None else settings.LLM_API_KEY
    langchain_provider = "openai" if model.startswith("text-embedding-") else "google_genai"
    urls = GMS_URLS if provider == Provider.GMS else OFFICIAL_URLS
    return ModelConfig(
        langchain_provider, model, api_key, urls[langchain_provider], settings.EMBEDDING_DIM
    )


def embedding_model() -> str | None:
    """지금 색인에 쓰는 임베딩 모델 이름. 바뀌면 전체 재색인한다. 키를 복호화하지 않는다."""
    source = _embedding_source()
    return source[2] if source else None


def embedding_provider_of(rows: list[LlmCredential]) -> LlmCredential | None:
    """연결 가운데 임베딩을 맡을 행. 우선순위는 `EMBEDDING_PRIORITY`다."""
    by_provider = {r.provider: r for r in rows}
    return next((by_provider[p] for p in EMBEDDING_PRIORITY if p in by_provider), None)


def default_models(provider: str, models: list[str]) -> tuple[str, str]:
    """(기본, 라이트) 기본값. 카탈로그 기본이 불러온 목록에 없으면 목록 첫째를 쓴다."""
    main, light = CHAT_MODELS[provider][0], LIGHT_MODELS[provider]
    return (main if main in models else models[0], light if light in models else models[0])


def _embedding_source() -> tuple[str, LlmCredential | None, str] | None:
    rows = connections()
    if rows:
        row = embedding_provider_of(rows)
        return (row.provider, row, EMBEDDINGS[row.provider]) if row else None
    provider = detect_provider(settings.LLM_API_KEY)
    if provider not in EMBEDDINGS:
        return None
    model = _pick(settings.EMBEDDING_MODEL, _EMBEDDING_FAMILIES[provider], EMBEDDINGS[provider])
    return provider, None, model


def _server_model(provider: str, light: bool) -> str:
    if light:
        return _pick(settings.LLM_LIGHT_MODEL, _CHAT_FAMILIES[provider], LIGHT_MODELS[provider])
    return _pick(settings.LLM_MODEL, _CHAT_FAMILIES[provider], CHAT_MODELS[provider][0])


def _pick(wanted: str, families: tuple[str, ...], default: str) -> str:
    return wanted if wanted and wanted.startswith(families) else default


def _chat(provider: str, api_key: str, model: str) -> ModelConfig:
    if provider == Provider.GMS:
        langchain_provider = gms_route(model)
        return ModelConfig(langchain_provider, model, api_key, GMS_URLS[langchain_provider])
    langchain_provider = _LANGCHAIN[provider]
    return ModelConfig(langchain_provider, model, api_key, OFFICIAL_URLS[langchain_provider])


def _fernet() -> Fernet:
    try:
        return Fernet(settings.FERNET_KEY)
    except (ValueError, TypeError) as exc:
        raise ImproperlyConfigured("FERNET_KEY가 없거나 형식이 틀립니다.") from exc


def _decrypt(row: LlmCredential) -> str:
    if not row.api_key_encrypted:
        return ""
    try:
        return _fernet().decrypt(row.api_key_encrypted.encode()).decode()
    except InvalidToken as exc:
        # FERNET_KEY가 바뀌었다. 서버 키로 조용히 넘어가지 않고 다시 등록하게 한다
        raise LlmKeyInvalid() from exc
