import json
import pathlib
import threading
import time
from datetime import UTC, datetime

import pytest
from django.db import connection
from rest_framework.test import APIClient

from wiki.models import WikiSchema
from wiki.schema import services as schema_services
from wiki.schema.rules import RulesJson

ROOT = pathlib.Path(__file__).resolve().parents[3]

SCHEMA_KEYS = {"id", "name", "mode", "revision", "rules_json", "created_at"}
SAMPLE_REQUEST = {
    "name": "테스트 스키마",
    "mode": "preset",
    "rules_json": {
        "classification_criteria": "핵심 기술 개념 단위로 문서 분리",
        "categories": [{"name": "검색", "description": "색인·검색·랭킹 개념"}],
        "sections": ["개요", "핵심 원리"],
        "preserve_questions": True,
    },
}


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
    # 마이그레이션이 넣은 프리셋 3종은 생성 시각이 더 늦어 뒤에 온다.
    assert [item["name"] for item in body["results"]][:2] == ["older", "newer"]
    assert body["count"] == 5
    assert all(set(item) == SCHEMA_KEYS for item in body["results"])
    assert body["results"][0]["created_at"] == "2026-12-07T00:00:00Z"


def test_preset_rules_pass_rules_json_validation():
    path = ROOT / "backend/seeds/schemas.json"
    for preset in json.loads(path.read_text(encoding="utf-8")):
        RulesJson.model_validate(preset["rules_json"])


@pytest.mark.django_db
def test_schema_create_returns_201_with_first_revision(settings):
    settings.DEV_BYPASS_AUTH = True

    response = APIClient().post("/api/schemas/", SAMPLE_REQUEST, format="json")

    assert response.status_code == 201
    assert set(response.json()) == SCHEMA_KEYS
    assert response.json()["revision"] == 1
    assert response.json()["rules_json"] == SAMPLE_REQUEST["rules_json"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "rules",
    [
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


@pytest.mark.django_db(transaction=True)
def test_concurrent_schema_creates_with_same_name_get_distinct_revisions(settings, monkeypatch):
    settings.DEV_BYPASS_AUTH = True
    real_next = schema_services.next_revision
    barrier = threading.Barrier(2)

    def slow_next(name):
        revision = real_next(name)
        time.sleep(0.3)
        return revision

    monkeypatch.setattr(schema_services, "next_revision", slow_next)
    revisions = []

    def create():
        barrier.wait()
        try:
            response = APIClient().post("/api/schemas/", SAMPLE_REQUEST, format="json")
            revisions.append(response.json()["revision"])
        finally:
            connection.close()

    threads = [threading.Thread(target=create) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(revisions) == [1, 2]


@pytest.mark.django_db
def test_recommend_once_and_only_selected_summary(settings, monkeypatch):
    from rest_framework.exceptions import ValidationError

    from collector.models import SourceDocument, SourceVersion
    from wiki.models import Job

    settings.USE_MOCK_LLM = False
    doc = SourceDocument.objects.create(source_type="notion", external_id="abc", title="시험")
    ver = SourceVersion.objects.create(
        document=doc,
        version_no=1,
        body_md="# 제목\n\n첫 문단\n\n보내지 않을 내용",
        content_hash="a" * 64,
    )
    job = Job.objects.create(
        job_type="collect",
        status="succeeded",
        input_hash="b" * 64,
        result_summary={
            "pages": [{"source_document_id": str(doc.id), "source_version_id": str(ver.id)}]
        },
    )
    calls = []

    def invoke(messages, schema, max_retries):
        calls.append(json.loads(messages[-1][1]))
        assert max_retries == 0
        return schema(paths=[["개발", "검색"]])

    monkeypatch.setattr(schema_services.llm, "invoke_structured", invoke)
    monkeypatch.setattr(schema_services, "start_job_once", lambda kind, key, run: run())
    res = schema_services.start_recommendation(
        job.pk, [{"source_document_id": doc.id, "path": ["상위", "시험"]}]
    )
    assert calls == [[{"title": "시험", "paragraph": "첫 문단", "location": "상위 > 시험"}]]
    assert res["rules_json"]["categories"][0]["name"] == "개발 / 검색"
    with pytest.raises(ValidationError):
        schema_services.start_recommendation(job.pk, [])

    documents = [{"source_document_id": doc.id, "path": ["상위", "시험"]}]
    SourceDocument.objects.filter(pk=doc.pk).update(archived_at=datetime.now(UTC))
    with pytest.raises(ValidationError, match="삭제한 원문"):
        schema_services.start_recommendation(job.pk, documents)
    ver.delete()
    doc.delete()
    with pytest.raises(ValidationError, match="삭제한 원문"):
        schema_services.start_recommendation(job.pk, documents)
    assert len(calls) == 1


@pytest.mark.django_db
def test_unconfirmed_recommendation_does_not_replace_dreaming_schema():
    from wiki.models import Job
    from wiki.services import new_page_schema

    schema = WikiSchema.objects.create(name="selected", revision=1, mode="preset", rules_json={})
    for i, result in enumerate(
        [{"schema_id": str(schema.pk)}, {"stage": "recommend", "rules_json": {}}]
    ):
        Job.objects.create(
            job_type="compile",
            status="succeeded",
            finished_at=datetime(2026, 1, i + 1, tzinfo=UTC),
            input_hash=str(i) * 64,
            result_summary=result,
        )
    assert new_page_schema() == schema
