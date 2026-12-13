"""F05 대화형 스키마: 사용자 요청을 LLM으로 rules_json에 반영해 새 revision으로 저장한다."""

import json

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from pydantic import ValidationError

from wiki import llm
from wiki.errors import LlmOutputInvalid
from wiki.locks import advisory_xact_lock
from wiki.models import WikiSchema
from wiki.schema.rules import LlmSchemaChat, RulesJson
from wiki.services import preset_schema

SYSTEM = """너는 위키 정리 규칙(rules_json)을 설계한다.
사용자의 요청을 반영해 규칙 전체를 다시 쓴다.
- classification_criteria: 원문을 어떤 단위로 나눠 문서 하나로 만들지
- categories: [{name, description}], name은 겹치지 않는다
- sections: 문서 하나의 목차(1개 이상)
- preserve_questions: 원문의 미해소 질문을 남길지
- relation_types: [{type, criteria}], type은 broader·prerequisite·contrasts 중에서만 고른다
name은 규칙 이름, reply는 사용자에게 바뀐 점을 알려 주는 한두 문장이다."""


def next_revision(name: str) -> int:
    """같은 이름 스키마의 다음 개정 번호. 처음이면 1."""
    latest = WikiSchema.objects.filter(name=name).aggregate(n=Max("revision"))["n"]
    return (latest or 0) + 1


def create_schema(name: str, mode: str, rules_json: dict) -> WikiSchema:
    """새 revision으로 스키마 행을 만든다. 같은 이름의 동시 생성은 이름별로 직렬화한다."""
    with transaction.atomic():
        advisory_xact_lock(f"schema:{name}")
        return WikiSchema.objects.create(
            name=name, mode=mode, revision=next_revision(name), rules_json=rules_json
        )


def chat_schema(schema_id, message: str) -> tuple[WikiSchema, str]:
    """매 턴 새 `WikiSchema(mode=chat)` 행을 만든다. 기준 스키마는 바꾸지 않는다.

    `schema_id`를 주면 그 이름으로 revision을 올리고, 없으면 LLM이 지은 이름의 revision 1이다.
    LLM 응답이 규칙을 두 번 어기면 `LlmOutputInvalid`(502)다.
    """
    base = WikiSchema.objects.get(pk=schema_id) if schema_id else None
    messages = [("system", SYSTEM), ("human", _request(base, message))]
    for _ in range(2):
        try:
            result = _generate(messages, base)
            rules = RulesJson.model_validate(result.rules_json.model_dump()).model_dump()
        except (ValidationError, LlmOutputInvalid):
            continue
        # 느슨한 LLM 스키마에는 길이 제약을 걸지 않으므로 VARCHAR(100)을 여기서 지킨다
        if base or 0 < len(result.name.strip()) <= 100:
            break
    else:
        raise LlmOutputInvalid()
    name = base.name if base else result.name.strip()
    return create_schema(name, WikiSchema.Mode.CHAT, rules), result.reply


def _request(base: WikiSchema | None, message: str) -> str:
    current = json.dumps(base.rules_json, ensure_ascii=False) if base else "(없음, 새로 만든다)"
    return f"## 현재 규칙\n{current}\n\n## 요청\n{message}"


def _generate(messages, base: WikiSchema | None) -> LlmSchemaChat:
    if not settings.USE_MOCK_LLM:
        return llm.invoke_structured(messages, LlmSchemaChat)
    source = base or preset_schema()
    return LlmSchemaChat.model_validate(
        {
            "name": "대화형 스키마",
            "rules_json": RulesJson.model_validate(source.rules_json).model_dump(),
            "reply": "모의 LLM이라 기준 규칙을 그대로 새 revision으로 저장했습니다.",
        }
    )
