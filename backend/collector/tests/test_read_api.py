"""F02 · F06: 원문 목록·청크 조회 API 테스트 (응답 모양은 docs/contracts/api_examples.json 기준)."""

from __future__ import annotations

import json
import pathlib
import uuid
from datetime import UTC, datetime

import pytest
from rest_framework.test import APIClient

from collector.models import SourceChunk, SourceDocument, SourceVersion

API_EXAMPLES = pathlib.Path(__file__).resolve().parents[3] / "docs/contracts/api_examples.json"


@pytest.fixture
def api(db, settings):
    settings.DEV_BYPASS_AUTH = True
    return APIClient()


def _example_body(endpoint, status=200):
    examples = json.loads(API_EXAMPLES.read_text(encoding="utf-8"))[endpoint]["examples"]
    return next(e for e in examples if e["status"] == status)["body"]


def _keys(value):
    """중첩 객체의 키 구조. 목록은 첫 항목만 본다."""
    if isinstance(value, dict):
        return {k: _keys(v) for k, v in value.items()}
    if isinstance(value, list) and value:
        return [_keys(value[0])]
    return None


def _document(external_id, *, collected_at, versions=1):
    document = SourceDocument.objects.create(
        source_type=SourceDocument.SourceType.URL,
        external_id=external_id,
        title=f"제목 {external_id}",
        original_url=f"https://example.com/{external_id}",
    )
    # collected_at은 auto_now_add라 생성 뒤에 바꿔야 순서를 정할 수 있다
    SourceDocument.objects.filter(pk=document.pk).update(collected_at=collected_at)
    for no in range(1, versions + 1):
        version = SourceVersion.objects.create(
            document=document, version_no=no, content_hash=f"{no:064d}", body_md=f"본문 {no}"
        )
        SourceChunk.objects.create(
            source_version=version, locator="block-1", body_text=f"본문 {no}", ordinal=1
        )
    document.refresh_from_db()
    return document


def test_source_list_matches_example_and_orders_by_collected_at(api):
    later = _document("b", collected_at=datetime(2026, 12, 7, 9, 5, tzinfo=UTC), versions=2)
    earlier = _document("a", collected_at=datetime(2026, 12, 7, 9, 0, tzinfo=UTC))

    response = api.get("/api/sources/")

    assert response.status_code == 200
    body = response.json()
    assert _keys(body) == _keys(_example_body("GET /api/sources/"))
    assert [r["id"] for r in body["results"]] == [str(earlier.id), str(later.id)]
    assert [r["latest_version_no"] for r in body["results"]] == [1, 2]
    assert body["results"][0]["topic_id"] is None
    assert body["results"][0]["collected_at"] == "2026-12-07T09:00:00Z"


def test_source_list_query_count_does_not_grow_with_documents(api, django_assert_num_queries):
    collected_at = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    _document("a", collected_at=collected_at, versions=2)
    api.get("/api/sources/")  # 첫 요청에서 DEV_BYPASS_AUTH 시드 유저가 생긴다

    # 인증 유저 조회 1 + 페이지 COUNT 1 + 목록 SELECT 1
    with django_assert_num_queries(3):
        api.get("/api/sources/")

    for external_id in "bcde":
        _document(external_id, collected_at=collected_at, versions=2)
    with django_assert_num_queries(3):
        response = api.get("/api/sources/")
    assert response.json()["count"] == 5


def test_chunk_detail_matches_example_with_version_collected_at(api):
    document = _document("a", collected_at=datetime(2026, 12, 7, 9, 0, tzinfo=UTC), versions=2)
    version = SourceVersion.objects.get(document=document, version_no=2)
    chunk = SourceChunk.objects.get(source_version=version)

    response = api.get(f"/api/chunks/{chunk.id}/")

    assert response.status_code == 200
    body = response.json()
    assert _keys(body) == _keys(_example_body("GET /api/chunks/{chunk_id}/"))
    assert body["source_version_id"] == str(version.id)
    assert datetime.fromisoformat(body["version_collected_at"]) == version.created_at
    assert body["document"]["collected_at"] == "2026-12-07T09:00:00Z"
    assert body["document"]["id"] == str(document.id)
    assert (body["locator"], body["body_text"], body["ordinal"]) == ("block-1", "본문 2", 1)


def test_chunk_detail_unknown_id_returns_404(api):
    response = api.get(f"/api/chunks/{uuid.uuid4()}/")

    assert response.status_code == 404
    assert response.json()["error_code"] == "NOT_FOUND"
    assert response.json()["detail"] == {}


@pytest.mark.parametrize("path", ["/api/sources/", f"/api/chunks/{uuid.uuid4()}/"])
def test_read_endpoints_require_authentication(db, settings, path):
    settings.DEV_BYPASS_AUTH = False

    response = APIClient().get(path)

    assert response.status_code == 401
    assert response.json()["error_code"] == "UNAUTHORIZED"
