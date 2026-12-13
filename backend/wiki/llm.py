"""LLM 구조화 출력 호출 (LangChain). 공급자·모델·키는 `wiki.credentials.chat_config()`로 정한다."""

import anthropic
import openai
from langchain.chat_models import init_chat_model
from langchain_core.exceptions import (
    ModelAPIError,
    ModelAuthenticationError,
    ModelConnectionError,
    ModelInvalidRequestError,
    ModelNotFoundError,
    ModelPermissionDeniedError,
    ModelRateLimitError,
    ModelRefusalError,
    ModelTimeoutError,
)
from pydantic import BaseModel

from config.exceptions import ServiceUnavailable
from wiki import llm_cli
from wiki.credentials import CLI_PROVIDERS, OFFICIAL_URLS, ModelConfig, chat_config
from wiki.errors import LlmKeyInvalid, LlmOutputInvalid

# 공급자에 닿지 못했거나(연결·시간 초과) 공급자 쪽이 받지 못한 경우(요청 한도·서버 오류·과부하).
# 시간 초과 예외는 두 SDK 모두 연결 예외의 하위 클래스다
UNAVAILABLE = (
    openai.APIConnectionError,
    openai.RateLimitError,
    openai.InternalServerError,
    anthropic.APIConnectionError,
    anthropic.RateLimitError,
    anthropic.InternalServerError,
    anthropic.OverloadedError,
    ModelConnectionError,
    ModelTimeoutError,
    ModelRateLimitError,
    ModelAPIError,  # Gemini 5xx (langchain_google_genai.GoogleAPIError)
)
# 키가 틀렸거나 폐기됐거나, 고른 모델을 그 키로 쓸 수 없는 경우.
# 등록 뒤에도 생기므로 실행 시점에 LLM_KEY_INVALID로 바꾼다
KEY_INVALID = (
    openai.AuthenticationError,
    openai.PermissionDeniedError,
    openai.NotFoundError,
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
    ModelAuthenticationError,
    ModelPermissionDeniedError,
    ModelNotFoundError,
    # Gemini는 잘못된 키와 쓸 수 없는 모델을 400(INVALID_ARGUMENT)으로 거부한다
    ModelInvalidRequestError,
)


def _client_options(config: ModelConfig) -> dict:
    """공급자 클라이언트 인자. 키·주소·헤더를 모두 같은 config에서만 만든다(출처를 섞지 않음).

    anthropic SDK 2.x는 키를 `Authorization: Bearer`로 보내는데, SSAFY GMS는 Anthropic 경로에서
    `x-api-key` 헤더로만 키를 찾는다. 이 헤더를 `default_headers`에 넣으면 repr·LangSmith 직렬화에
    키가 평문으로 남으므로, 직렬화에서 빠지는 http 클라이언트의 기본 헤더로 싣는다.
    """
    options = {"api_key": config.api_key}
    if config.base_url:
        options["base_url"] = config.base_url
    if config.provider == "anthropic" and config.base_url not in ("", OFFICIAL_URLS["anthropic"]):
        options["http_client"] = anthropic.DefaultHttpxClient(headers={"x-api-key": config.api_key})
    return options


def invoke_structured(
    messages: list[tuple[str, str]], schema: type[BaseModel], *, light: bool = False
) -> BaseModel:
    """구조화 출력 호출. 다른 파트도 키를 따로 두지 않고 이 함수를 쓴다.

    경량 호출(토픽 신규성 필터 등)은 `light=True`로 `LLM_LIGHT_MODEL`을 쓴다.
    """
    config = chat_config(light=light)
    if config.provider in CLI_PROVIDERS:
        return llm_cli.invoke(config.provider, config.model, messages, schema)
    model = init_chat_model(config.model, model_provider=config.provider, **_client_options(config))
    # 공급자 네이티브 구조화 출력이 기본이다. Sonnet 5.5 등은 도구 강제(tool_choice)를 받지 않아
    # function_calling이면 모델이 글로 답할 수 있다. 모델 프로필이 구조화 출력을 지원하지 않는다고
    # 하면(예: Haiku 5.5) 도구 호출로 받는다
    profile = getattr(model, "profile", None) or {}
    method = "json_schema" if profile.get("structured_output", True) else "function_calling"
    try:
        result = model.with_structured_output(schema, method=method).invoke(messages)
    # 파싱 실패(OutputParserException·ValidationError는 ValueError), 응답 거부, 출력 잘림
    except (
        ValueError,
        ModelRefusalError,
        openai.LengthFinishReasonError,
        openai.ContentFilterFinishReasonError,
    ) as exc:
        raise LlmOutputInvalid() from exc
    except KEY_INVALID as exc:
        raise LlmKeyInvalid() from exc
    except UNAVAILABLE as exc:
        raise ServiceUnavailable() from exc
    if result is None:
        raise LlmOutputInvalid()
    return result
