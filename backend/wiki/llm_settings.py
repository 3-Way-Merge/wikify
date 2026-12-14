"""BYOK LLM 공급자 연결·해제와 기본·라이트 모델 선택 (`/api/llm-settings/`, docs/SPEC.md §7.2).

사용자는 API 키(OpenAI·Anthropic·Gemini·GMS)를 연결하고, 내장 카탈로그(`CHAT_MODELS`)에서
기본·라이트 모델을 고른다. 키 원문·암호문은 어떤 응답에도 내보내지 않는다.
"""

from django.db import transaction
from rest_framework.exceptions import NotFound, ValidationError

from wiki import credentials, versions
from wiki.credentials import CHAT_MODELS, EMBEDDINGS, KEY_PATTERN
from wiki.jobs import start_job_once
from wiki.locks import advisory_xact_lock
from wiki.models import Job, LlmCredential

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
    """API 키를 Fernet 암호화해 연결한다. 같은 공급자가 이미 있으면 키만 교체한다."""
    provider = credentials.detect_provider(api_key)
    if not KEY_PATTERN.fullmatch(api_key) or provider is None:
        raise ValidationError({"api_key": [UNSUPPORTED_KEY]})
    encrypted = credentials.encrypt(api_key)

    def change():
        row = LlmCredential.objects.select_for_update().filter(provider=provider).first()
        row = row or LlmCredential(provider=provider)
        row.api_key_encrypted, row.key_hint = encrypted, _hint(api_key)
        row.save()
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
            if row is None or choice["model"] not in _models(row):
                key = field.removesuffix("_model")
                raise ValidationError({key: ["연결한 공급자의 모델 가운데에서 고르세요."]})
            for other in rows.values():
                setattr(other, field, choice["model"] if other is row else None)
        for row in rows.values():
            row.save(update_fields=["main_model", "light_model", "updated_at"])
    return current()


def _change(change) -> dict:
    """연결을 바꾸고, 색인에 쓰는 임베딩 모델이 달라졌으면 전체 재색인 Job을 띄운다."""
    before = credentials.embedding_model()
    with transaction.atomic():
        advisory_xact_lock("llm_credential")
        change()
    job_id = None
    after = credentials.embedding_model()
    if after != before:
        job = start_job_once(Job.JobType.REINDEX, f"all:{after}", _reindex_until_stable)
        job_id = str(job.id)
    return current(job_id)


def _fill_missing_choices() -> None:
    """기본·라이트를 맡은 연결이 없으면 가장 먼저 연결한 공급자의 기본값으로 채운다."""
    rows = list(LlmCredential.objects.select_for_update().order_by("created_at", "id"))
    if not rows:
        return
    first = rows[0]
    main, light = credentials.default_models(first.provider, _models(first))
    for field, default in (("main_model", main), ("light_model", light)):
        if any(getattr(r, field) for r in rows):
            continue
        setattr(first, field, default)
    first.save(update_fields=["main_model", "light_model", "updated_at"])


def _reindex_until_stable() -> dict:
    while True:
        model = credentials.embedding_model()
        summary = versions.reindex_all()
        if credentials.embedding_model() == model:
            return {**summary, "embedding_model": model}


def _models(row: LlmCredential) -> list[str]:
    return row.listed_models or CHAT_MODELS[row.provider]


def _choice(row: LlmCredential | None, model: str | None) -> dict | None:
    return {"provider": row.provider, "model": model} if row and model else None


def _hint(api_key: str) -> str | None:
    return api_key[-4:] if len(api_key) >= 16 else None
