"""F02 · F04 · F06: 원문 목록·청크·관심 토픽 API 테스트."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from rest_framework.test import APIClient

from collector.models import SourceChunk, SourceDocument, SourceVersion, Topic

SOURCE_LIST_KEYS = {
    "count": None,
    "next": None,
    "previous": None,
    "results": [
        {
            "id": None,
            "topic_id": None,
            "source_type": None,
            "external_id": None,
            "title": None,
            "original_url": None,
            "collected_at": None,
            "latest_version_no": None,
        }
    ],
}
CHUNK_DETAIL_KEYS = {
    "id": None,
    "source_version_id": None,
    "version_no": None,
    "version_collected_at": None,
    "locator": None,
    "body_text": None,
    "ordinal": None,
    "document": {
        "id": None,
        "source_type": None,
        "title": None,
        "original_url": None,
        "collected_at": None,
    },
}
TOPIC_KEYS = {
    "id": None,
    "keyword": None,
    "channel": None,
    "exclude_rules": None,
    "feed_url": None,
    "is_active": None,
    "created_at": None,
    "last_collected_at": None,
}
TOPIC_LIST_KEYS = {"count": None, "next": None, "previous": None, "results": [TOPIC_KEYS]}


@pytest.fixture
def api(db, settings):
    settings.DEV_BYPASS_AUTH = True
    return APIClient()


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
    assert _keys(body) == SOURCE_LIST_KEYS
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
    assert _keys(body) == CHUNK_DETAIL_KEYS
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


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/sources/"),
        ("get", f"/api/chunks/{uuid.uuid4()}/"),
        ("get", "/api/topics/"),
        ("post", "/api/topics/"),
        ("delete", f"/api/topics/{uuid.uuid4()}/"),
    ],
)
def test_endpoints_require_authentication(db, settings, method, path):
    settings.DEV_BYPASS_AUTH = False

    response = getattr(APIClient(), method)(path)

    assert response.status_code == 401
    assert response.json()["error_code"] == "UNAUTHORIZED"


def test_topic_create_and_list_match_examples(api):
    request = {
        "keyword": "RRF 하이브리드 검색",
        "channel": "rss",
        "exclude_rules": "광고 제외",
        "feed_url": "https://blog.example.com/feed.xml",
    }

    first = api.post("/api/topics/", request, format="json")
    second = api.post(
        "/api/topics/", {"keyword": "문서 청킹 전략", "channel": "news"}, format="json"
    )
    Topic.objects.filter(pk=first.json()["id"]).update(
        created_at=datetime(2026, 12, 7, 9, 5, tzinfo=UTC)
    )
    Topic.objects.filter(pk=second.json()["id"]).update(
        created_at=datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    )
    listed = api.get("/api/topics/")

    assert first.status_code == 201
    assert _keys(first.json()) == TOPIC_KEYS
    assert first.json()["is_active"] is True
    assert second.json()["exclude_rules"] is None
    assert listed.status_code == 200
    assert _keys(listed.json()) == TOPIC_LIST_KEYS
    assert [t["id"] for t in listed.json()["results"]] == [second.json()["id"], first.json()["id"]]


@pytest.mark.parametrize(
    ("request_body", "field"),
    [
        ({"keyword": "  ", "channel": "rss"}, "keyword"),
        ({"channel": "rss"}, "keyword"),
        ({"keyword": "RAG", "channel": "blog"}, "channel"),
        ({"keyword": "가" * 121, "channel": "rss"}, "keyword"),
    ],
)
def test_topic_create_rejects_invalid_input(api, request_body, field):
    response = api.post("/api/topics/", request_body, format="json")

    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID"
    assert field in response.json()["detail"]
    assert not Topic.objects.exists()


def test_topic_create_duplicate_keyword_channel_returns_409(api):
    request = {"keyword": "RAG", "channel": "arxiv"}
    api.post("/api/topics/", request, format="json")

    duplicate = api.post("/api/topics/", request, format="json")
    other_channel = api.post("/api/topics/", {**request, "channel": "news"}, format="json")

    assert duplicate.status_code == 409
    assert duplicate.json()["error_code"] == "DUPLICATE_TOPIC"
    assert duplicate.json()["detail"] == {}
    assert other_channel.status_code == 201
    assert Topic.objects.count() == 2


def test_topic_delete_returns_204_and_keeps_collected_documents(api):
    topic = Topic.objects.create(keyword="RAG", channel=Topic.Channel.ARXIV)
    document = _document("a", collected_at=datetime(2026, 12, 7, 9, 0, tzinfo=UTC))
    SourceDocument.objects.filter(pk=document.pk).update(topic=topic)

    response = api.delete(f"/api/topics/{topic.id}/")
    again = api.delete(f"/api/topics/{topic.id}/")

    assert response.status_code == 204
    assert response.content == b""
    assert again.status_code == 404
    assert again.json()["error_code"] == "NOT_FOUND"
    assert not Topic.objects.exists()
    document.refresh_from_db()
    assert document.topic_id is None
