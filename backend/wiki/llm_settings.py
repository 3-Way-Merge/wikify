"""LLM 공급자 연결·해제와 기본·라이트 모델 선택 (`/api/llm-settings/`, docs/SPEC.md §7.2, ADR 0002).

사용자는 공급자를 여러 개 연결할 수 있고(공급자마다 하나), 연결된 공급자들의 모델 가운데 기본·라이트
모델을 각각 고른다. 연결할 때 공급자의 모델 목록 API에서 채팅 모델을 불러온다.
목록 API가 없거나(GMS) 공급자에 닿지 못하면 코드 카탈로그를 쓴다.
공급자가 키를 거부하면(401·403) `LLM_KEY_INVALID`다.
그 밖의 키 검증은 하지 않는다(실제 호출에서 `LLM_KEY_INVALID`가 난다).
"""

import httpx
from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import NotFound, ValidationError

from wiki import credentials, llm_cli, versions
from wiki.credentials import (
    CHAT_MODELS,
    CLI_PROVIDERS,
    EMBEDDINGS,
    KEY_PATTERN,
    OFFICIAL_URLS,
    Provider,
)
from wiki.errors import LlmKeyInvalid
from wiki.jobs import start_job_once
from wiki.locks import advisory_xact_lock
from wiki.models import Job, LlmCredential

MODELS_TIMEOUT_SECONDS = 5
# 채팅에 쓰지 않는 OpenAI 모델(음성·실시간·이미지·검색 전용 등)은 목록에서 뺀다
_OPENAI_NON_CHAT = ("audio", "realtime", "transcribe", "tts", "image", "search")
# Gemini도 generateContent를 광고하지만 텍스트 JSON을 내지 못하는 모델(음성·이미지·실시간 등)은 뺀다
_GEMINI_NON_CHAT = ("tts", "image", "live", "computer-use", "embedding")
UNSUPPORTED_KEY = (
    "지원하지 않는 키 형식입니다. SSAFY GMS(S16), OpenAI(sk-proj-), Anthropic(sk-ant-), "
    "Gemini(AIza) 키를 넣어 주세요."
)


def current(reindex_job_id=None) -> dict:
    """키 원문과 암호문은 어떤 응답에도 넣지 않는다. `key_hint`는 끝 4자다."""
    rows = credentials.connections()
    if rows:
        main = next((r for r in rows if r.main_model), None)
        light = next((r for r in rows if r.light_model), None)
        embedding = credentials.embedding_provider_of(rows)
        return {
            "source": "user",
            "providers": [
                {
                    "provider": r.provider,
                    "key_hint": r.key_hint,
                    "models": _models(r),
                    "embedding_model": EMBEDDINGS.get(r.provider),
                }
                for r in rows
            ],
            "main": _choice(main, main.main_model if main else None),
            "light": _choice(light, light.light_model if light else None),
            "embedding": _choice(embedding, EMBEDDINGS[embedding.provider] if embedding else None),
            "reindex_job_id": reindex_job_id,
        }
    server = credentials.server_key()
    if server is None:
        return {
            "source": "none",
            "providers": [],
            "main": None,
            "light": None,
            "embedding": None,
            "reindex_job_id": reindex_job_id,
        }
    provider = server[0]
    embedding_model = credentials.embedding_model()
    return {
        "source": "server",
        "providers": [],
        "main": {"provider": provider, "model": server[2]},
        "light": {"provider": provider, "model": credentials.chat_config(light=True).model},
        "embedding": {"provider": provider, "model": embedding_model} if embedding_model else None,
        "reindex_job_id": reindex_job_id,
    }


def connect(api_key: str) -> dict:
    """공급자를 연결한다. 같은 공급자가 이미 있으면 키와 모델 목록만 바꾼다.

    기본·라이트를 맡은 연결이 없으면 가장 먼저 연결한 공급자의 기본값으로 채운다.
    """
    provider = credentials.detect_provider(api_key)
    if not KEY_PATTERN.fullmatch(api_key) or provider is None:
        raise ValidationError({"api_key": [UNSUPPORTED_KEY]})
    listed = provider_models(provider, api_key)
    encrypted = credentials.encrypt(api_key)

    def change():
        row = LlmCredential.objects.select_for_update().filter(provider=provider).first()
        row = row or LlmCredential(provider=provider)
        row.api_key_encrypted, row.key_hint = encrypted, _hint(api_key)
        if listed is not None:  # 목록 API가 잠깐 실패하면 전에 불러온 목록과 선택을 지킨다
            row.listed_models = listed
        models = _models(row)
        # 다시 연결해 목록이 바뀌었으면, 더는 없는 모델의 선택을 기본값으로 되돌린다
        main, light = credentials.default_models(provider, models)
        if row.main_model and row.main_model not in models:
            row.main_model = main
        if row.light_model and row.light_model not in models:
            row.light_model = light
        row.save()
        _fill_missing_choices()

    return _change(change)


# 구독 요금제는 키가 없으니 무엇을 쓸지 고른다. 저장하는 공급자 값은 claude_cli·codex_cli다
SUBSCRIPTIONS = {"claude": Provider.CLAUDE_CLI, "codex": Provider.CODEX_CLI}


def connect_subscription(subscription: str) -> dict:
    """서버에 설치·로그인한 공식 CLI를 연결한다(ADR 0003).

    로그인 상태만 확인하고 모델은 부르지 않는다.
    """
    provider = SUBSCRIPTIONS[subscription]
    if provider not in settings.LLM_SUBSCRIPTION_CLIS:
        raise ValidationError({"subscription": ["이 서버에서 켜지 않은 구독 요금제 연동입니다."]})
    if provider == Provider.CODEX_CLI and not llm_cli.codex_tools_safe():
        raise ValidationError(
            {"subscription": ["설치된 Codex에서 도구를 안전하게 끌 수 없어 연결하지 않았습니다."]}
        )
    llm_cli.check_login(provider)

    def change():
        row = LlmCredential.objects.select_for_update().filter(provider=provider).first()
        (row or LlmCredential(provider=provider)).save()
        _fill_missing_choices()

    return _change(change)


def disconnect(provider: str) -> dict:
    """연결을 끊는다. 그 연결이 맡던 기본·라이트는 남은 연결의 기본값으로 넘긴다."""

    def change():
        deleted, _ = LlmCredential.objects.filter(provider=provider).delete()
        if not deleted:
            raise NotFound("연결하지 않은 공급자입니다.")
        _fill_missing_choices()

    return _change(change)


def select(main=None, light=None) -> dict:
    """기본·라이트 모델을 고른다. 연결된 공급자의 모델 목록 안에서만 고른다."""
    with transaction.atomic():
        advisory_xact_lock("llm_credential")
        rows = {r.provider: r for r in LlmCredential.objects.select_for_update()}
        if not rows:
            raise NotFound("연결한 공급자가 없습니다.")
        for field, choice in (("main_model", main), ("light_model", light)):
            if choice is None:
                continue
            row = rows.get(choice["provider"])
            if row is None or not _usable(row) or choice["model"] not in _models(row):
                key = field.removesuffix("_model")
                raise ValidationError({key: ["연결한 공급자의 모델 가운데에서 고르세요."]})
            for other in rows.values():
                setattr(other, field, choice["model"] if other is row else None)
        for row in rows.values():
            row.save(update_fields=["main_model", "light_model", "updated_at"])
    return current()


def provider_models(provider: str, api_key: str) -> list[str] | None:
    """공급자의 모델 목록 API로 채팅 모델 이름을 불러온다. 목록 API가 없거나 실패하면 None.

    응답 본문·예외 문구는 키를 담을 수 있어 어디에도 싣지 않는다. 리다이렉트는 따르지 않는다.
    """
    if provider == Provider.OPENAI:
        url, headers = f"{OFFICIAL_URLS['openai']}/models", {"Authorization": f"Bearer {api_key}"}
    elif provider == Provider.ANTHROPIC:
        url = f"{OFFICIAL_URLS['anthropic']}/v1/models?limit=1000"
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
    elif provider == Provider.GEMINI:
        url = f"{OFFICIAL_URLS['google_genai']}/v1beta/models?pageSize=1000"
        headers = {"x-goog-api-key": api_key}
    else:  # GMS는 모델 목록 API가 없다(가이드 기준)
        return None
    try:
        response = httpx.get(
            url, headers=headers, timeout=MODELS_TIMEOUT_SECONDS, follow_redirects=False
        )
    except httpx.HTTPError:
        return None
    # Gemini는 잘못된 키를 400(INVALID_ARGUMENT, API_KEY_INVALID)으로 거부한다. 목록 요청의
    # 파라미터는 고정값이라 Gemini의 400은 키 문제로 본다
    if response.status_code in (401, 403) or (
        provider == Provider.GEMINI and response.status_code == 400
    ):
        raise LlmKeyInvalid()
    if response.status_code != 200:
        return None
    try:
        names = _chat_model_names(provider, response.json())
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    names = sorted({n for n in names if isinstance(n, str) and 0 < len(n) <= 100})
    return names or None


def _chat_model_names(provider: str, data: dict) -> list[str]:
    if provider == Provider.OPENAI:
        ids = [m["id"] for m in data["data"]]
        return [
            i for i in ids if i.startswith("gpt-") and not any(x in i for x in _OPENAI_NON_CHAT)
        ]
    if provider == Provider.ANTHROPIC:
        return [m["id"] for m in data["data"]]
    return [
        m["name"].removeprefix("models/")
        for m in data["models"]
        if m["name"].startswith("models/gemini-")
        and "generateContent" in m.get("supportedGenerationMethods", [])
        and not any(x in m["name"] for x in _GEMINI_NON_CHAT)
    ]


def _change(change) -> dict:
    """연결을 바꾸고, 색인에 쓰는 임베딩 모델이 달라졌으면 전체 재색인 Job을 띄운다."""
    before = credentials.embedding_model()
    with transaction.atomic():
        # gunicorn 워커 둘이 동시에 바꿔도 공급자당 한 행, 기본·라이트 각 한 행을 지킨다
        advisory_xact_lock("llm_credential")
        change()
    job_id = None
    after = credentials.embedding_model()
    if after != before:
        # 목표 모델을 입력에 넣는다. 끝나 가는 이전 모델의 Job에 흡수되어 재색인이 빠지지 않게 한다
        job = start_job_once(Job.JobType.REINDEX, f"all:{after}", _reindex_until_stable)
        job_id = str(job.id)
    return current(job_id)


def _fill_missing_choices() -> None:
    """기본·라이트를 맡은 연결이 없거나 쓸 수 없으면(꺼진 구독 CLI) 가장 먼저 연결한
    쓸 수 있는 공급자의 기본값으로 넘긴다."""
    rows = list(LlmCredential.objects.select_for_update().order_by("created_at", "id"))
    usable = [r for r in rows if _usable(r)]
    if not usable:
        return
    first = usable[0]
    main, light = credentials.default_models(first.provider, _models(first))
    for field, default in (("main_model", main), ("light_model", light)):
        holder = next((r for r in rows if getattr(r, field)), None)
        if holder is not None and _usable(holder):
            continue
        if holder is not None:
            setattr(holder, field, None)
            holder.save(update_fields=[field, "updated_at"])
        setattr(first, field, default)
    first.save(update_fields=["main_model", "light_model", "updated_at"])


def _reindex_until_stable() -> dict:
    """도는 동안 임베딩이 또 바뀌면(같은 Job을 재사용함) 한 번 더 돌아 벡터가 섞이지 않게 한다."""
    while True:
        model = credentials.embedding_model()
        summary = versions.reindex_all()
        if credentials.embedding_model() == model:
            return {**summary, "embedding_model": model}


def _usable(row: LlmCredential) -> bool:
    """운영자가 끈 구독 CLI 연결은 기본·라이트를 새로 맡지 않는다."""
    return row.provider not in CLI_PROVIDERS or row.provider in settings.LLM_SUBSCRIPTION_CLIS


def _models(row: LlmCredential) -> list[str]:
    return row.listed_models or CHAT_MODELS[row.provider]


def _choice(row: LlmCredential | None, model: str | None) -> dict | None:
    return {"provider": row.provider, "model": model} if row and model else None


def _hint(api_key: str) -> str | None:
    # 짧은 키는 끝 4자도 키의 큰 부분이라 보여 주지 않는다
    return api_key[-4:] if len(api_key) >= 16 else None
