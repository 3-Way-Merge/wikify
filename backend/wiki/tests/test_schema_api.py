import json
import pathlib
import threading
import time
from datetime import UTC, datetime

import pytest
from django.core.management import call_command
from django.db import connection
from rest_framework.test import APIClient

from wiki import llm
from wiki.errors import LlmOutputInvalid
from wiki.models import WikiSchema
from wiki.schema import services as schema_services
from wiki.schema.rules import LlmSchemaChat, RulesJson

ROOT = pathlib.Path(__file__).resolve().parents[3]

SCHEMA_KEYS = {"id", "name", "mode", "revision", "rules_json", "created_at"}


@pytest.mark.django_db
def test_schema_list_returns_paginated_schemas_oldest_first(settings):
    settings.DEV_BYPASS_AUTH = True
    newer = WikiSchema.objects.create(name="newer", mode="preset", revision=1, rules_json={})
    older = WikiSchema.objects.create(name="older", mode="preset", revision=1, rules_json={})
    WikiSchema.objects.filter(pk=newer.pk).update(created_at=datetime(2026, 12, 8, tzinfo=UTC))
    WikiSchema.objects.filter(pk=older.pk).update(created_at=datetime(2026, 12, 7, tzinfo=UTC))

    response = APIClient().get("/api/schemas/")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"count", "next", "previous", "results"}
    assert [item["name"] for item in body["results"]] == ["older", "newer"]
    assert all(set(item) == SCHEMA_KEYS for item in body["results"])
    assert body["results"][0]["created_at"] == "2026-12-07T00:00:00Z"


def _create_example():
    path = ROOT / "docs/contracts/api_examples.json"
    return json.loads(path.read_text(encoding="utf-8"))["POST /api/schemas/"]["examples"][0]


def test_preset_rules_pass_rules_json_validation():
    path = ROOT / "backend/seeds/schemas.json"
    for preset in json.loads(path.read_text(encoding="utf-8")):
        RulesJson.model_validate(preset["rules_json"])


@pytest.mark.django_db
def test_schema_create_returns_201_with_first_revision(settings):
    settings.DEV_BYPASS_AUTH = True
    example = _create_example()

    response = APIClient().post("/api/schemas/", example["request"], format="json")

    assert response.status_code == 201
    assert set(response.json()) == SCHEMA_KEYS
    assert response.json()["revision"] == 1
    assert response.json()["rules_json"] == example["body"]["rules_json"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "rules",
    [
        {
            "classification_criteria": "x",
            "sections": ["개요"],
            "relation_types": [{"type": "synonym", "criteria": "x"}],
        },
        {
            "classification_criteria": "x",
            "sections": ["개요"],
            "categories": [{"name": "검색"}, {"name": "검색"}],
        },
        {"classification_criteria": "x", "sections": []},
    ],
)
def test_schema_create_rejects_invalid_rules(settings, rules):
    settings.DEV_BYPASS_AUTH = True
    request = {"name": "잘못된 스키마", "mode": "preset", "rules_json": rules}

    response = APIClient().post("/api/schemas/", request, format="json")

    assert response.status_code == 400
    assert "rules_json" in response.json()["detail"]


@pytest.mark.django_db
def test_schema_chat_saves_new_revision_and_keeps_base(settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    base = WikiSchema.objects.get(name="개념 위키")
    request = {"schema_id": str(base.id), "message": "열린 질문 섹션을 추가해 줘."}

    first = APIClient().post("/api/schemas/chat/", request, format="json")
    second = APIClient().post("/api/schemas/chat/", request, format="json")

    expected = json.loads((ROOT / "docs/contracts/api_examples.json").read_text(encoding="utf-8"))
    example = expected["POST /api/schemas/chat/"]["examples"][0]["body"]
    assert first.status_code == 200
    assert set(first.json()) == set(example) and set(first.json()["schema"]) == SCHEMA_KEYS
    assert first.json()["schema"]["mode"] == "chat"
    assert first.json()["schema"]["name"] == "개념 위키"
    assert [first.json()["schema"]["revision"], second.json()["schema"]["revision"]] == [2, 3]
    assert WikiSchema.objects.get(pk=base.pk).revision == 1


@pytest.mark.django_db
def test_schema_chat_with_invalid_llm_rules_twice_returns_502(settings, monkeypatch):
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = False
    bad = LlmSchemaChat.model_validate(
        {
            "name": "잘못된 규칙",
            "rules_json": {
                "classification_criteria": "x",
                "categories": [],
                "sections": [],
                "preserve_questions": True,
                "relation_types": [],
            },
            "reply": "x",
        }
    )
    monkeypatch.setattr(llm, "invoke_structured", lambda messages, schema: bad)

    response = APIClient().post("/api/schemas/chat/", {"message": "규칙"}, format="json")

    assert response.status_code == 502
    assert response.json()["error_code"] == "LLM_OUTPUT_INVALID"
    assert not WikiSchema.objects.filter(name="잘못된 규칙").exists()


@pytest.mark.django_db
def test_schema_chat_with_overlong_name_twice_returns_502(settings, monkeypatch):
    # name은 VARCHAR(100)인데 느슨한 LLM 스키마에는 길이 제약이 없다. 500이 아니라 502여야 한다
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = False
    call_command("loaddata", "demo", verbosity=0)
    rules = WikiSchema.objects.get(name="개념 위키").rules_json
    long_name = LlmSchemaChat.model_validate(
        {"name": "가" * 101, "rules_json": rules, "reply": "x"}
    )
    monkeypatch.setattr(llm, "invoke_structured", lambda messages, schema: long_name)

    response = APIClient().post("/api/schemas/chat/", {"message": "규칙"}, format="json")

    assert response.status_code == 502
    assert response.json()["error_code"] == "LLM_OUTPUT_INVALID"


@pytest.mark.django_db
def test_schema_chat_retries_after_overlong_name_and_strips_the_next(settings, monkeypatch):
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = False
    call_command("loaddata", "demo", verbosity=0)
    rules = WikiSchema.objects.get(name="개념 위키").rules_json
    replies = iter(
        LlmSchemaChat.model_validate({"name": name, "rules_json": rules, "reply": "x"})
        for name in ["가" * 101, " 짧은 이름 "]
    )
    monkeypatch.setattr(llm, "invoke_structured", lambda messages, schema: next(replies))

    response = APIClient().post("/api/schemas/chat/", {"message": "규칙"}, format="json")

    assert response.status_code == 200
    assert response.json()["schema"]["name"] == "짧은 이름"


@pytest.mark.django_db
def test_schema_chat_retries_once_after_unparseable_llm_output(settings, monkeypatch):
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = False
    call_command("loaddata", "demo", verbosity=0)
    good = LlmSchemaChat.model_validate(
        {
            "name": "재시도 스키마",
            "rules_json": {
                "classification_criteria": "개념 단위",
                "categories": [],
                "sections": ["개요"],
                "preserve_questions": False,
                "relation_types": [{"type": "broader", "criteria": "상위 개념"}],
            },
            "reply": "만들었습니다.",
        }
    )
    answers = iter([LlmOutputInvalid(), good])

    def invoke(messages, schema):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(llm, "invoke_structured", invoke)

    response = APIClient().post("/api/schemas/chat/", {"message": "규칙"}, format="json")

    assert response.status_code == 200
    assert response.json()["schema"]["name"] == "재시도 스키마"


@pytest.mark.django_db(transaction=True)
def test_concurrent_schema_creates_with_same_name_get_distinct_revisions(settings, monkeypatch):
    settings.DEV_BYPASS_AUTH = True
    request = _create_example()["request"]
    real_next = schema_services.next_revision
    barrier = threading.Barrier(2)

    def slow_next(name):
        # 락이 없으면 두 요청이 같은 최대값을 읽은 뒤 저장한다
        revision = real_next(name)
        time.sleep(0.3)
        return revision

    monkeypatch.setattr(schema_services, "next_revision", slow_next)
    revisions = []

    def create():
        barrier.wait()
        try:
            response = APIClient().post("/api/schemas/", request, format="json")
            revisions.append(response.json()["revision"])
        finally:
            connection.close()

    threads = [threading.Thread(target=create) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(revisions) == [1, 2]
