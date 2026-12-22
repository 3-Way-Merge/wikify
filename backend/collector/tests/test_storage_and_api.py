"""F02 체크포인트 #2·#3: 수집 REST API, 불변 SourceVersion 저장, content_hash 중복 차단 테스트."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from collector.ingest.extractors import extract_text_source
from collector.ingest.normalization import compute_content_hash
from collector.ingest.notion import compile_notion_blocks
from collector.ingest.security import FetchedResource
from collector.ingest.storage import build_collect_result_summary, save_source_version
from collector.ingest.types import ChunkDraft, NotionPageMeta, SourceIngestDraft
from collector.models import SourceChunk, SourceDocument, SourceVersion
from collector.tests.test_extractors import _build_minimal_pdf_bytes
from wiki.models import Job

# config/urls.py는 홍석진 소유이므로 테스트 전용 URLconf로 collector·wiki URL을 함께 검증한다
urlpatterns = [
    path("api/", include("collector.urls")),
    path("api/", include("wiki.urls")),
]

SENTINEL_TOKEN = "ntn_secret_token_never_expose_123456"
NOTION_HEX_ID = "a0000000000040008000000000000010"
NOTION_UUID = "a0000000-0000-4000-8000-000000000010"
NOTION_URL = f"https://www.notion.so/study-note-{NOTION_HEX_ID}"


def _wait_job(job_id: str) -> Job:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        job = Job.objects.get(pk=job_id)
        if job.status in (Job.Status.SUCCEEDED, Job.Status.FAILED):
            return job
        time.sleep(0.05)
    pytest.fail(f"Job {job_id}이 5초 안에 끝나지 않았습니다.")


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=False)
@pytest.mark.django_db
def test_collector_endpoints_require_authentication():
    client = APIClient()
    res = client.post(
        "/api/sources/upload/",
        {"source_type": "text", "title": "제목", "text": "본문"},
        format="json",
    )
    assert res.status_code == 401
    assert res.json()["error_code"] == "UNAUTHORIZED"


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=True)
@pytest.mark.django_db(transaction=True)
def test_notion_collect_endpoint_succeeds_and_never_leaks_token(monkeypatch, caplog):
    page_meta = NotionPageMeta(
        external_id=NOTION_HEX_ID,
        canonical_page_id=NOTION_UUID,
        title="RAG 스터디",
        original_url=NOTION_URL,
        last_edited_time="2026-12-08T09:00:00.000Z",
    )
    body_md = "# RAG 스터디\n\n청킹은 문서를 검색 단위로 나누는 작업이다."
    draft = SourceIngestDraft(
        source_type=SourceDocument.SourceType.NOTION,
        external_id=NOTION_HEX_ID,
        title="RAG 스터디",
        original_url=NOTION_URL,
        body_md=body_md,
        content_hash=compute_content_hash(body_md),
        chunks=(
            ChunkDraft(
                locator="blk1", body_text="청킹은 문서를 검색 단위로 나누는 작업이다.", ordinal=1
            ),
        ),
        metadata_json={"block_count": 1, "local_images": []},
    )

    monkeypatch.setattr("collector.services.preflight_notion_page", lambda **_kw: page_meta)
    monkeypatch.setattr("collector.services.build_notion_ingest_draft", lambda **_kw: draft)

    client = APIClient()
    res = client.post(
        "/api/sources/notion/",
        {"notion_token": SENTINEL_TOKEN, "page_url": NOTION_URL},
        format="json",
    )

    assert res.status_code == 202
    body = res.json()
    assert set(body) == {"job_id", "job_type", "status"}
    assert isinstance(body["job_id"], str)
    assert body["job_type"] == "collect"
    assert body["status"] == "queued"

    finished = _wait_job(body["job_id"])
    assert finished.status == Job.Status.SUCCEEDED
    poll = client.get(f"/api/jobs/{body['job_id']}/")
    assert poll.status_code == 200
    summary = poll.json()["result_summary"]
    assert summary["documents_collected"] == 1
    assert summary["versions_created"] == 1
    assert len(summary["source_document_ids"]) == 1
    assert isinstance(summary["source_document_ids"][0], str)

    doc = SourceDocument.objects.get(pk=summary["source_document_ids"][0])
    version = SourceVersion.objects.get(document=doc, version_no=1)
    assert SourceChunk.objects.filter(source_version=version).count() == 1

    # 토큰 미노출 검증
    serialized_all = json.dumps(
        {
            "accepted": body,
            "poll": poll.json(),
            "input_hash": finished.input_hash,
            "metadata": version.metadata_json,
        },
        ensure_ascii=False,
    )
    assert SENTINEL_TOKEN not in serialized_all
    assert SENTINEL_TOKEN not in caplog.text


def _paragraph(text):
    return {"id": "blk1", "type": "paragraph", "paragraph": {"rich_text": [{"plain_text": text}]}}


def _child(page_id):
    return {
        "id": page_id,
        "type": "child_page",
        "has_children": True,
        "child_page": {"title": "하위 페이지 제목"},
    }


def _preview_all(client, body):
    """미리보기를 next_cursor가 없을 때까지 이어 부르고 모든 쪽의 페이지를 합친다."""
    pages, payload = [], dict(body)
    for _ in range(20):
        res = client.post("/api/sources/notion/preview/", payload, format="json")
        assert res.status_code == 200, res.json()
        data = res.json()
        pages += data["pages"]
        if not data["next_cursor"]:
            return pages
        payload = {**body, "cursor": data["next_cursor"]}
    pytest.fail("미리보기가 20번 안에 끝나지 않았습니다.")


def test_compile_notion_blocks_stops_at_page_and_database_boundaries():
    child = _child(NOTION_UUID)
    database = {"id": "db", "type": "child_database"}
    for block in (child, database):
        block["_children"] = [_paragraph("하위 본문")]
    compiled = compile_notion_blocks([child, database], title="허브")
    assert compiled.metadata_json["child_page_ids"] == [NOTION_HEX_ID]
    assert compiled.body_md == "# 허브"
    assert compiled.chunks == ()


@pytest.fixture
def collect_tree(monkeypatch, settings, caplog):
    settings.ROOT_URLCONF = __name__
    settings.DEV_BYPASS_AUTH = True

    def collect(blocks, *, edited=None, denied=None, rows=None):
        calls = []

        def request(_client, method, url, **kwargs):
            path = url.removeprefix("https://api.notion.com/v1/")
            calls.append(path)
            if denied and path in denied:
                return httpx.Response(denied[path], json={"message": SENTINEL_TOKEN})
            if path.startswith("databases/"):
                assert method == "POST" and path.endswith("/query")
                # 행을 2개씩 끊어 돌려줘 start_cursor 이어 읽기를 확인한다.
                ids = (rows or {})[path.split("/")[1]]
                start = int(kwargs["json"].get("start_cursor", 0))
                more = start + 2 < len(ids)
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": i,
                                "properties": {
                                    "title": {"type": "title", "title": [{"plain_text": i}]}
                                },
                                "last_edited_time": (edited or {}).get(i, "2024-01-01T00:00:00Z"),
                            }
                            for i in ids[start : start + 2]
                        ],
                        "has_more": more,
                        "next_cursor": str(start + 2) if more else None,
                    },
                )
            assert method == "GET"
            if path.startswith("pages/"):
                page_id = path.removeprefix("pages/")
                title = {"type": "title", "title": [{"plain_text": page_id}]}
                return httpx.Response(
                    200,
                    json={
                        "properties": {"title": title},
                        "last_edited_time": (edited or {}).get(page_id, "2024-01-01T00:00:00Z"),
                    },
                )
            assert path.startswith("blocks/") and path.endswith("/children")
            return httpx.Response(200, json={"results": blocks[path.split("/")[1]]})

        monkeypatch.setattr(httpx.Client, "request", request)
        res = APIClient().post(
            "/api/sources/notion/",
            {"notion_token": SENTINEL_TOKEN, "page_url": NOTION_URL},
            format="json",
        )
        assert res.status_code == 202
        job = _wait_job(res.json()["job_id"])
        assert SENTINEL_TOKEN not in caplog.text
        assert SENTINEL_TOKEN not in str((job.error_message, job.result_summary, res.json()))
        assert SENTINEL_TOKEN not in str(list(SourceVersion.objects.values("metadata_json")))
        assert job.status == Job.Status.SUCCEEDED
        summary = job.result_summary
        # 삭제해 숨긴 원문은 다시 수집해도 결과에 싣지 않는다
        visible = SourceDocument.objects.filter(archived_at__isnull=True)
        assert summary["documents_collected"] == visible.count()
        assert sorted(summary["source_document_ids"]) == sorted(
            str(pk) for pk in visible.values_list("pk", flat=True)
        )
        return summary["versions_created"], calls

    return collect


@pytest.mark.django_db(transaction=True)
def test_notion_separates_nested_pages_and_rechecks_only_parents_and_changed_leaves(collect_tree):
    child, leaf, new = (str(UUID(int=i)) for i in (1, 2, 3))
    toggle = {"id": "toggle", "type": "toggle", "has_children": True}
    blocks = {
        NOTION_UUID: [_paragraph("상위"), toggle],
        "toggle": [_child(child)],
        child: [_paragraph("하위"), _child(leaf)],
        leaf: [_paragraph("손자")],
    }
    parents = [
        f"pages/{NOTION_UUID}",
        f"blocks/{NOTION_UUID}/children",
        "blocks/toggle/children",
        f"pages/{child}",
        f"blocks/{child}/children",
    ]
    unchanged = [*parents, f"pages/{leaf}"]
    changed = [*unchanged, f"blocks/{leaf}/children"]
    assert collect_tree(blocks) == (3, changed)
    for page, text in [(NOTION_UUID, "상위"), (child, "하위"), (leaf, "손자")]:
        version = SourceVersion.objects.get(document__external_id=UUID(page).hex)
        assert version.body_md == f"# {page}\n\n{text}"
        assert version.sourcechunk_set.get().body_text == text
        assert version.metadata_json["skip_until_edited"] is (page == leaf)

    assert collect_tree(blocks) == (0, unchanged)
    blocks[leaf] = [_paragraph("손자 수정")]
    edited = {leaf: "2024-01-02T00:00:00Z"}
    assert collect_tree(blocks, edited=edited) == (1, changed)
    assert SourceVersion.objects.get(version_no=2).document.external_id == UUID(leaf).hex
    blocks[child].append(_child(new))
    blocks[new] = [_paragraph("추가")]
    assert collect_tree(blocks, edited=edited) == (
        1,
        [*unchanged, f"pages/{new}", f"blocks/{new}/children"],
    )
    assert SourceVersion.objects.get(document__external_id=UUID(new).hex).version_no == 1
    assert SourceVersion.objects.count() == 5


@pytest.mark.django_db(transaction=True)
def test_notion_splits_legacy_parent_without_changing_its_first_version(collect_tree):
    child = str(UUID(int=1))
    doc = SourceDocument.objects.create(
        source_type="notion", external_id=NOTION_HEX_ID, title="상위"
    )
    legacy = SourceVersion.objects.create(
        document=doc,
        version_no=1,
        body_md="상위\n\n하위",
        content_hash=compute_content_hash("상위\n\n하위"),
        metadata_json={
            "block_types": {"child_page": 1},
            "last_edited_time": "2024-01-01T00:00:00Z",
            "skip_until_edited": True,
        },
    )
    blocks = {NOTION_UUID: [_paragraph("상위"), _child(child)], child: [_paragraph("하위")]}
    assert collect_tree(blocks)[0] == 2
    legacy.refresh_from_db()
    assert legacy.body_md == "상위\n\n하위"
    assert legacy.metadata_json["skip_until_edited"] is True
    assert (
        SourceVersion.objects.get(document=doc, version_no=2).body_md == f"# {NOTION_UUID}\n\n상위"
    )


@pytest.mark.django_db(transaction=True)
def test_notion_hub_skips_inaccessible_children_databases_and_links(collect_tree):
    forbidden, missing, child = (str(UUID(int=i)) for i in (1, 2, 3))
    blocks = {
        NOTION_UUID: [
            {"id": "db", "type": "child_database", "has_children": True},
            {"id": "link", "type": "link_to_page", "link_to_page": {"page_id": "other"}},
            _child(forbidden),
            _child(missing),
            _child(child),
        ],
        child: [_paragraph("접근 가능")],
    }
    # 링크된 DB 뷰는 조회가 거부된다. 그 DB만 건너뛰고 나머지는 계속 수집한다.
    denied = {
        f"pages/{forbidden}": 403,
        f"blocks/{missing}/children": 404,
        "databases/db/query": 404,
    }
    assert collect_tree(blocks, denied=denied) == (
        2,
        [
            f"pages/{NOTION_UUID}",
            f"blocks/{NOTION_UUID}/children",
            "databases/db/query",
            f"pages/{forbidden}",
            f"pages/{missing}",
            f"blocks/{missing}/children",
            f"pages/{child}",
            f"blocks/{child}/children",
        ],
    )
    hub = SourceVersion.objects.get(document__external_id=NOTION_HEX_ID)
    assert hub.body_md == f"# {NOTION_UUID}"
    assert not hub.sourcechunk_set.exists()


@pytest.mark.django_db(transaction=True)
def test_notion_limits_depth_and_visits_each_page_once(collect_tree):
    a, b, c, d = (str(UUID(int=i)) for i in range(1, 5))
    blocks = {
        NOTION_UUID: [_child(a), _child(UUID(a).hex), _child(NOTION_HEX_ID)],
        a: [_child(b)],
        b: [_child(c)],
        c: [_child(d)],
    }
    created, calls = collect_tree(blocks)
    assert created == 4
    assert [p for p in calls if p.startswith("pages/")] == [
        f"pages/{page}" for page in (NOTION_UUID, a, b, c)
    ]


@pytest.mark.django_db(transaction=True)
def test_notion_recollect_keeps_archived_page_hidden_but_walks_its_children(collect_tree):
    child, leaf, quiet = (str(UUID(int=i)) for i in (1, 2, 3))
    blocks = {
        NOTION_UUID: [_paragraph("상위"), _child(child), _child(quiet)],
        child: [_paragraph("하위"), _child(leaf)],
        leaf: [_paragraph("손자")],
        quiet: [_paragraph("바뀌지 않는 페이지")],
    }
    assert collect_tree(blocks)[0] == 4
    hidden = SourceDocument.objects.get(external_id=UUID(child).hex)
    # quiet은 Notion에서 바뀌지 않아도 결과에 다시 실리면 안 된다 (collect_tree가 확인)
    SourceDocument.objects.filter(external_id__in=[UUID(child).hex, UUID(quiet).hex]).update(
        archived_at=timezone.now()
    )

    blocks[child] = [_paragraph("하위 수정"), _child(leaf)]
    blocks[leaf] = [_paragraph("손자 수정")]
    edited = {child: "2024-01-02T00:00:00Z", leaf: "2024-01-02T00:00:00Z"}
    created, calls = collect_tree(blocks, edited=edited)

    assert created == 1
    assert f"blocks/{leaf}/children" in calls
    assert SourceVersion.objects.filter(document=hidden).count() == 1
    assert SourceDocument.objects.get(pk=hidden.pk).archived_at is not None
    assert SourceVersion.objects.get(version_no=2).document.external_id == UUID(leaf).hex


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=True)
@pytest.mark.django_db(transaction=True)
def test_archived_source_cannot_be_uploaded_again():
    client = APIClient()
    payload = {"source_type": "text", "title": "RAG 메모", "text": "첫 문단\n\n둘째 문단"}
    job = _wait_job(client.post("/api/sources/upload/", payload, format="json").json()["job_id"])
    SourceDocument.objects.update(archived_at=timezone.now())

    again = client.post("/api/sources/upload/", payload, format="json")

    assert again.status_code == 409
    assert again.json() == {
        "error_code": "SOURCE_ARCHIVED",
        "message": "삭제한 원문은 다시 수집할 수 없습니다.",
        "detail": {},
    }
    assert SourceVersion.objects.count() == 1 and Job.objects.count() == 1
    assert job.result_summary["source_document_ids"] == [str(SourceDocument.objects.get().pk)]
    assert client.get("/api/sources/").json()["results"] == []


@pytest.mark.django_db(transaction=True)
def test_notion_collects_database_rows_with_body_and_drops_plain_rows(collect_tree):
    written, plain, nested, leaf = (str(UUID(int=i)) for i in range(1, 5))
    blocks = {
        NOTION_UUID: [{"id": "db", "type": "child_database", "has_children": False}],
        written: [_paragraph("행 본문")],
        plain: [],
        nested: [_child(leaf)],
        leaf: [_paragraph("행 아래 페이지")],
    }
    created, _calls = collect_tree(blocks, rows={"db": [written, plain, nested]})
    assert created == 4
    saved = set(SourceDocument.objects.values_list("external_id", flat=True))
    assert saved == {NOTION_HEX_ID, *(UUID(p).hex for p in (written, nested, leaf))}

    # 행을 건너뛰던 시절에 "수정 전까지 스킵"으로 저장한 상위 버전도 다시 읽는다.
    hub = SourceVersion.objects.get(document__external_id=NOTION_HEX_ID)
    hub.metadata_json["skip_until_edited"] = True
    SourceVersion.objects.filter(pk=hub.pk).update(metadata_json=hub.metadata_json)
    assert "databases/db/query" in collect_tree(blocks, rows={"db": [written, plain, nested]})[1]


@pytest.mark.django_db(transaction=True)
def test_notion_has_no_page_count_limit(collect_tree):
    children = [str(UUID(int=i)) for i in range(1, 61)]
    blocks = {page: [_paragraph("본문")] for page in children}
    blocks[NOTION_UUID] = [dict(_child(page), has_children=False) for page in children]
    assert collect_tree(blocks)[0] == 61


@pytest.fixture
def collect_notion(monkeypatch, settings, tmp_path):
    settings.ROOT_URLCONF = __name__
    settings.DEV_BYPASS_AUTH = True
    settings.LOCAL_MEDIA_ROOT = tmp_path
    client = APIClient()

    def collect(edited, blocks, *, origin=None):
        calls = []

        def get(_client, url, **_kwargs):
            if url == f"https://api.notion.com/v1/pages/{NOTION_UUID}":
                calls.append("page")
                return httpx.Response(200, json={"url": NOTION_URL, "last_edited_time": edited})
            if url == "https://api.notion.com/v1/blocks/origin/children":
                calls.append("origin")
                return origin
            assert url == f"https://api.notion.com/v1/blocks/{NOTION_UUID}/children"
            calls.append("blocks")
            return httpx.Response(200, json={"results": blocks, "has_more": False})

        monkeypatch.setattr(httpx.Client, "get", get)
        res = client.post(
            "/api/sources/notion/",
            {"notion_token": SENTINEL_TOKEN, "page_url": NOTION_URL},
            format="json",
        )
        assert res.status_code == 202
        job = _wait_job(res.json()["job_id"])
        assert job.status == Job.Status.SUCCEEDED
        assert job.result_summary["documents_collected"] == 1
        assert job.result_summary["source_document_ids"] == [str(SourceDocument.objects.get().pk)]
        return job.result_summary["versions_created"], calls

    return collect


@pytest.mark.django_db(transaction=True)
def test_notion_recollection_checks_access_then_skips_unchanged_blocks(collect_notion):
    first_edit = "2024-12-08T09:00:00.000Z"
    second_edit = "2024-12-08T09:10:00.000Z"
    metadata_edit = "2024-12-08T09:20:00.000Z"
    draft = [_paragraph("초안")]
    revised = [_paragraph("수정본")]

    assert collect_notion(first_edit, draft) == (1, ["page", "blocks"])
    assert collect_notion(first_edit, draft) == (0, ["page"])
    assert collect_notion(second_edit, revised) == (1, ["page", "blocks"])
    assert collect_notion(second_edit, revised) == (0, ["page"])
    # 본문이 같으면 새 버전이 없어 블록 정보가 옛 시각에 머문다. 건너뛰지 않고 다시 읽는다.
    assert collect_notion(metadata_edit, revised) == (0, ["page", "blocks"])
    assert collect_notion(metadata_edit, revised) == (0, ["page", "blocks"])

    versions = SourceVersion.objects.order_by("version_no")
    assert [(v.version_no, v.metadata_json["last_edited_time"]) for v in versions] == [
        (1, first_edit),
        (2, second_edit),
    ]
    assert list(
        SourceChunk.objects.order_by("source_version__version_no").values_list(
            "body_text", flat=True
        )
    ) == ["초안", "수정본"]

    # 수정 시각이 없으면 매번 내용을 비교한다.
    assert collect_notion(None, [_paragraph("시각 없는 초안")]) == (1, ["page", "blocks"])
    assert collect_notion(None, [_paragraph("시각 없는 수정본")]) == (1, ["page", "blocks"])


@pytest.mark.django_db(transaction=True)
def test_notion_rechecks_until_the_edit_minute_has_passed(collect_notion, monkeypatch):
    now = datetime(2026, 12, 8, 9, 0, 10, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)
    edited = "2026-12-08T09:00:00.000Z"

    assert collect_notion(edited, [_paragraph("초안")]) == (1, ["page", "blocks"])
    now += timedelta(seconds=15)
    assert collect_notion(edited, [_paragraph("두 번째")]) == (1, ["page", "blocks"])
    assert collect_notion(edited, [_paragraph("두 번째")]) == (0, ["page", "blocks"])
    # 09:00:59에 한 번 더 고쳤다면 09:01에 처음으로 그 결과를 확인할 수 있다.
    now += timedelta(minutes=1)
    assert collect_notion(edited, [_paragraph("최종")]) == (1, ["page", "blocks"])
    assert collect_notion(edited, [_paragraph("최종")]) == (0, ["page"])


@pytest.mark.django_db(transaction=True)
def test_notion_rechecks_synced_block_when_origin_access_returns(collect_notion):
    edited = "2024-12-08T09:00:00.000Z"
    blocks = [
        _paragraph("본문"),
        {
            "id": "copy",
            "type": "synced_block",
            "synced_block": {"synced_from": {"block_id": "origin"}},
        },
    ]
    denied = httpx.Response(403)
    shared = httpx.Response(200, json={"results": [_paragraph("복구된 원문")]})

    assert collect_notion(edited, blocks, origin=denied) == (1, ["page", "blocks", "origin"])
    assert collect_notion(edited, blocks, origin=shared) == (1, ["page", "blocks", "origin"])
    assert "복구된 원문" in SourceVersion.objects.get(version_no=2).body_md


@pytest.mark.django_db(transaction=True)
def test_notion_rechecks_synced_block_after_same_minute_revert(collect_notion, monkeypatch):
    now = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)
    synced = {
        "id": "copy",
        "type": "synced_block",
        "synced_block": {"synced_from": {"block_id": "origin"}},
    }
    original = [_paragraph("x"), synced]
    edited = "2026-12-08T09:00:00.000Z"

    def origin(text):
        return httpx.Response(200, json={"results": [_paragraph(text)]})

    assert collect_notion("2026-12-08T07:00:00.000Z", original, origin=origin("원문1"))[0] == 1
    now = datetime(2026, 12, 8, 9, 0, 10, tzinfo=UTC)
    assert collect_notion(edited, [_paragraph("y")]) == (1, ["page", "blocks"])
    # 같은 분에 첫 버전과 똑같이 되돌리면 해시가 같아 새 버전이 없다.
    now += timedelta(seconds=80)
    assert collect_notion(edited, original, origin=origin("원문1"))[0] == 0
    now += timedelta(minutes=4)
    assert collect_notion(edited, original, origin=origin("원문2")) == (
        1,
        ["page", "blocks", "origin"],
    )


@pytest.mark.django_db(transaction=True)
def test_notion_rechecks_synced_block_added_without_body_change(collect_notion):
    blocks = [
        _paragraph("본문"),
        {
            "id": "copy",
            "type": "synced_block",
            "synced_block": {"synced_from": {"block_id": "origin"}},
        },
    ]
    added = "2024-12-08T09:10:00.000Z"
    denied = httpx.Response(403)
    shared = httpx.Response(200, json={"results": [_paragraph("복구된 원문")]})

    assert collect_notion("2024-12-08T09:00:00.000Z", blocks[:1]) == (1, ["page", "blocks"])
    assert collect_notion(added, blocks, origin=denied) == (0, ["page", "blocks", "origin"])
    assert collect_notion(added, blocks, origin=shared) == (1, ["page", "blocks", "origin"])


@pytest.mark.django_db(transaction=True)
def test_notion_rechecks_image_switched_to_external_with_same_bytes(collect_notion, monkeypatch):
    url = "https://example.com/image.png"
    data = b"first"

    def blocks(image_type):
        return [
            {"id": "img", "type": "image", "image": {"type": image_type, image_type: {"url": url}}}
        ]

    def fetch(url, **_kwargs):
        return FetchedResource(url=url, content=data, content_type="image/png")

    monkeypatch.setattr("collector.ingest.notion.safe_fetch_bytes", fetch)
    switched = "2024-12-08T09:10:00.000Z"
    assert collect_notion("2024-12-08T09:00:00.000Z", blocks("file")) == (1, ["page", "blocks"])
    assert collect_notion(switched, blocks("external")) == (0, ["page", "blocks"])
    data = b"replaced"
    assert collect_notion(switched, blocks("external")) == (1, ["page", "blocks"])


@pytest.mark.django_db(transaction=True)
def test_notion_rereads_page_collected_before_markdown_tables(collect_notion):
    edited = "2024-12-08T09:00:00.000Z"
    row = {
        "type": "table_row",
        "table_row": {"cells": [[{"plain_text": "A"}], [{"plain_text": "B"}]]},
    }
    table = {
        "id": "origin",
        "type": "table",
        "has_children": True,
        "table": {"has_column_header": True},
    }
    rows = httpx.Response(200, json={"results": [row], "has_more": False})
    legacy = save_source_version(
        SourceIngestDraft(
            source_type=SourceDocument.SourceType.NOTION,
            external_id=NOTION_HEX_ID,
            title="Untitled Notion Page",
            original_url=NOTION_URL,
            body_md="A | B",
            content_hash=compute_content_hash("A | B"),
            chunks=(ChunkDraft(locator="tbl", body_text="A | B", ordinal=1),),
            metadata_json={
                "block_types": {"table": 1},
                "local_images": [],
                "last_edited_time": edited,
            },
        )
    )
    assert legacy.created_version

    assert collect_notion(edited, [table], origin=rows)[0] == 1
    assert "| --- | --- |" in SourceVersion.objects.get(version_no=2).body_md


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("image_type", ["external", "file"])
def test_notion_rechecks_only_external_images(collect_notion, image_type, monkeypatch):
    edited = "2024-12-08T09:00:00.000Z"
    url = "https://example.com/image.png"
    image = {"type": image_type, image_type: {"url": url}}
    blocks = [{"id": "img", "type": "image", "image": image}]
    data = b"first"

    def fetch(url, **_kwargs):
        return FetchedResource(url=url, content=data, content_type="image/png")

    monkeypatch.setattr("collector.ingest.notion.safe_fetch_bytes", fetch)
    assert collect_notion(edited, blocks) == (1, ["page", "blocks"])
    if image_type == "external":
        data = b"replaced"
        assert collect_notion(edited, blocks) == (1, ["page", "blocks"])
    else:
        assert collect_notion(edited, blocks) == (0, ["page"])


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=True)
@pytest.mark.django_db
@pytest.mark.parametrize(
    ("notion_status", "expected_status", "expected_code"),
    [
        (401, 400, "NOTION_AUTH_ERROR"),
        (403, 400, "NOTION_AUTH_ERROR"),
        (404, 400, "NOTION_AUTH_ERROR"),
        (502, 502, "NOTION_UPSTREAM_ERROR"),
    ],
)
def test_notion_collect_preflight_failure_creates_no_job(
    monkeypatch,
    notion_status,
    expected_status,
    expected_code,
):
    denied = httpx.Response(notion_status, json={"message": f"denied {SENTINEL_TOKEN}"})
    monkeypatch.setattr(httpx.Client, "get", lambda *_args, **_kwargs: denied)

    res = APIClient().post(
        "/api/sources/notion/",
        {"notion_token": SENTINEL_TOKEN, "page_url": NOTION_URL},
        format="json",
    )

    assert res.status_code == expected_status
    assert set(res.json()) == {"error_code", "message", "detail"}
    assert res.json()["error_code"] == expected_code
    assert SENTINEL_TOKEN not in res.content.decode()
    assert Job.objects.count() == 0


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=True)
@pytest.mark.django_db(transaction=True)
def test_upload_text_blocks_duplicate_across_crlf_and_lf():
    client = APIClient()
    first = client.post(
        "/api/sources/upload/",
        {"source_type": "text", "title": "RAG 메모", "text": "첫 문단\n\n둘째 문단"},
        format="json",
    )
    assert first.status_code == 202
    job = _wait_job(first.json()["job_id"])
    assert job.status == Job.Status.SUCCEEDED
    doc_id = job.result_summary["source_document_ids"][0]

    # CRLF로 동일한 본문 재등록 시 409 DUPLICATE_SOURCE 반환 및 중복 미생성
    dup = client.post(
        "/api/sources/upload/",
        {"source_type": "text", "title": "다른 제목", "text": "첫 문단\r\n\r\n둘째 문단"},
        format="json",
    )
    assert dup.status_code == 409
    assert dup.json() == {
        "error_code": "DUPLICATE_SOURCE",
        "message": "이미 동일한 내용의 원문이 수집되어 있습니다.",
        "detail": {"document_id": doc_id},
    }
    assert SourceVersion.objects.count() == 1
    assert Job.objects.count() == 1


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=True)
@pytest.mark.django_db(transaction=True)
def test_upload_text_keeps_leading_and_trailing_whitespace():
    client = APIClient()
    for text in ("본문", "  본문\n"):
        response = client.post(
            "/api/sources/upload/",
            {"source_type": "text", "title": "공백", "text": text},
            format="json",
        )
        # content_hash는 임의 trim 없이 계산하므로 앞뒤 공백만 달라도 다른 원문이다(409 아님)
        assert response.status_code == 202
        assert _wait_job(response.json()["job_id"]).status == Job.Status.SUCCEEDED

    assert set(SourceVersion.objects.values_list("content_hash", flat=True)) == {
        compute_content_hash("본문"),
        compute_content_hash("  본문\n"),
    }


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=True)
@pytest.mark.django_db(transaction=True)
def test_upload_url_creates_immutable_v2_on_content_change(monkeypatch):
    pages = {
        "v1": b"<html><body><article><p>Initial article body</p></article></body></html>",
        "v2": b"<html><body><article><p>Updated article body</p></article></body></html>",
    }
    current = {"key": "v1"}

    def fake_safe_fetch(url, **_kw):
        return FetchedResource(
            url=url,
            content=pages[current["key"]],
            content_type="text/html; charset=utf-8",
        )

    monkeypatch.setattr("collector.ingest.extractors.safe_fetch_bytes", fake_safe_fetch)

    client = APIClient()
    url = "https://example.com/articles/rrf"

    res1 = client.post(
        "/api/sources/upload/",
        {"source_type": "url", "title": "RRF 글", "url": url},
        format="json",
    )
    assert res1.status_code == 202
    job1 = _wait_job(res1.json()["job_id"])
    assert job1.status == Job.Status.SUCCEEDED
    doc_id = job1.result_summary["source_document_ids"][0]

    v1 = SourceVersion.objects.get(document_id=doc_id, version_no=1)
    v1_chunks = list(
        SourceChunk.objects.filter(source_version=v1).values_list("locator", "body_text")
    )

    # 동일 URL + 동일 본문 -> 409 DUPLICATE_SOURCE
    res_dup = client.post(
        "/api/sources/upload/",
        {"source_type": "url", "title": "RRF 글", "url": url},
        format="json",
    )
    assert res_dup.status_code == 409
    assert res_dup.json()["error_code"] == "DUPLICATE_SOURCE"
    assert res_dup.json()["detail"] == {"document_id": doc_id}

    # 동일 URL + 본문 수정 -> 동일 문서에 새 불변 버전 v2 생성
    current["key"] = "v2"
    res2 = client.post(
        "/api/sources/upload/",
        {"source_type": "url", "title": "RRF 글 개정", "url": url},
        format="json",
    )
    assert res2.status_code == 202
    job2 = _wait_job(res2.json()["job_id"])
    assert job2.status == Job.Status.SUCCEEDED
    assert job2.result_summary == {
        "documents_collected": 1,
        "versions_created": 1,
        "source_document_ids": [doc_id],
    }

    assert SourceDocument.objects.count() == 1
    assert SourceVersion.objects.filter(document_id=doc_id).count() == 2

    # v1 본문·해시·청크가 전혀 수정되지 않았는지 확인 (불변성)
    v1_after = SourceVersion.objects.get(pk=v1.pk)
    assert v1_after.body_md == v1.body_md
    assert v1_after.content_hash == v1.content_hash
    assert (
        list(
            SourceChunk.objects.filter(source_version=v1_after).values_list("locator", "body_text")
        )
        == v1_chunks
    )

    v2 = SourceVersion.objects.get(document_id=doc_id, version_no=2)
    assert "Updated article body" in v2.body_md
    assert SourceChunk.objects.filter(source_version=v2).count() == 1


@override_settings(ROOT_URLCONF=__name__, DEV_BYPASS_AUTH=True)
@pytest.mark.django_db(transaction=True)
def test_upload_pdf_multipart_succeeds_and_blocks_duplicate():
    pdf_bytes = _build_minimal_pdf_bytes(["Chunk size 200 tokens"])
    client = APIClient()

    upload_file = SimpleUploadedFile("chunk.pdf", pdf_bytes, content_type="application/pdf")
    res = client.post(
        "/api/sources/upload/",
        {"source_type": "pdf", "title": "청크 논문", "file": upload_file},
        format="multipart",
    )
    assert res.status_code == 202
    job = _wait_job(res.json()["job_id"])
    assert job.status == Job.Status.SUCCEEDED
    doc_id = job.result_summary["source_document_ids"][0]

    chunk = SourceChunk.objects.get(source_version__document_id=doc_id)
    assert chunk.locator == "page:1:p:1"
    assert "Chunk size 200 tokens" in chunk.body_text

    dup_file = SimpleUploadedFile("copy.pdf", pdf_bytes, content_type="application/pdf")
    dup = client.post(
        "/api/sources/upload/",
        {"source_type": "pdf", "title": "복사본", "file": dup_file},
        format="multipart",
    )
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "DUPLICATE_SOURCE"
    assert dup.json()["detail"] == {"document_id": doc_id}


@pytest.mark.django_db(transaction=True)
def test_save_source_version_concurrent_duplicate_returns_versions_created_zero():
    draft = extract_text_source(title="중복 경합", text="동시 요청 테스트 본문")

    first = save_source_version(draft)
    second = save_source_version(draft)

    assert first.created_version is True
    assert second.created_version is False
    assert first.document.id == second.document.id
    assert first.version.id == second.version.id
    assert SourceVersion.objects.filter(document=first.document).count() == 1

    summary = build_collect_result_summary([second])
    assert summary == {
        "documents_collected": 1,
        "versions_created": 0,
        "source_document_ids": [str(first.document.id)],
    }
    # JSON 직렬화 가능 검증 (UUID 객체 누출 방지)
    json.dumps(summary)


@pytest.mark.django_db(transaction=True)
def test_preview_read_only_and_select_child(monkeypatch, settings, django_assert_num_queries):
    settings.ROOT_URLCONF = __name__
    settings.DEV_BYPASS_AUTH = True
    child = str(UUID(int=1))
    calls = []

    def get(self, url, **kwargs):
        calls.append(url)
        if "/pages/" in url:
            return httpx.Response(
                200, json={"properties": {}, "last_edited_time": "2024-01-01T00:00:00Z"}
            )
        if child in url:
            return httpx.Response(
                200,
                json={
                    "results": [_paragraph("골라서 가져온 문서입니다."), _child(str(UUID(int=2)))]
                },
            )
        if NOTION_UUID in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        _child(child),
                        _child(child),
                        {
                            "type": "image",
                            "image": {"external": {"url": "https://invalid.example/a.png"}},
                        },
                    ]
                },
            )
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(httpx.Client, "get", get)
    body = {"notion_token": SENTINEL_TOKEN, "page_url": NOTION_URL}
    client = APIClient()
    url = "/api/sources/notion/"
    with django_assert_num_queries(1) as queries:
        res = client.post(url + "preview/", body, format="json")
    assert queries[0]["sql"].startswith("SELECT")
    assert res.status_code == 200
    # 첫 응답은 루트와 바로 아래까지만, 나머지는 서명된 next_cursor로 이어 찾는다
    first = res.json()
    assert [p["depth"] for p in first["pages"]] == [0, 1]
    assert [p["parent_id"] for p in first["pages"]] == [None, NOTION_HEX_ID]
    assert first["limit_reached"] is True and first["stop_reason"] is None
    with django_assert_num_queries(1):
        rest = client.post(
            url + "preview/", {**body, "cursor": first["next_cursor"]}, format="json"
        ).json()
    assert [(p["depth"], p["parent_id"]) for p in rest["pages"]] == [(2, UUID(child).hex)]
    assert rest["limit_reached"] is False and rest["next_cursor"] is None
    # 이어 찾기는 루트를 다시 확인하지 않는다
    assert sum("/pages/" in u for u in calls) == 1
    assert not Job.objects.exists()
    assert not SourceDocument.objects.exists()
    calls.clear()
    for invalid in [[], None, ["bad"]]:
        assert (
            client.post(url, {**body, "selected_page_ids": invalid}, format="json").status_code
            == 400
        )
    assert not calls
    job = _wait_job(
        client.post(url, {**body, "selected_page_ids": [child]}, format="json").json()["job_id"]
    )
    assert job.result_summary["documents_collected"] == 1
    assert SourceDocument.objects.get().external_id == UUID(child).hex
    assert [u for u in calls if "/blocks/" in u] == [
        f"https://api.notion.com/v1/blocks/{child}/children"
    ]
    assert client.post(url + "preview/", body, format="json").json()["pages"][1][
        "already_collected"
    ]

    SourceDocument.objects.update(archived_at=timezone.now())
    visible = _preview_all(client, body)
    assert [p["page_id"] for p in visible] == [NOTION_HEX_ID, UUID(int=2).hex]
    calls.clear()
    retry = _wait_job(
        client.post(url, {**body, "selected_page_ids": [child]}, format="json").json()["job_id"]
    )
    assert retry.result_summary["skipped_page_ids"] == [UUID(child).hex]
    assert retry.result_summary["pages"] == []
    assert not any("/blocks/" in u for u in calls)
    assert SourceVersion.objects.count() == 1


@pytest.mark.django_db
def test_preview_depth_limit_and_time_budget(monkeypatch):
    from types import SimpleNamespace

    from collector import services
    from collector.exceptions import NotionUpstreamError
    from collector.ingest.notion import NotionTimeBudgetError

    root = NotionPageMeta(NOTION_HEX_ID, NOTION_UUID, "루트", NOTION_URL)
    monkeypatch.setattr(services, "preflight_notion_page", lambda **kw: root)
    args = {"notion_token": "test", "page_url": NOTION_URL}
    reads = []

    def one_child(*, block_id, **kw):
        reads.append(block_id)
        return (
            [{"id": str(UUID(int=len(reads))), "title": "하위", "last_edited_time": None}],
            [],
            None,
        )

    monkeypatch.setattr(services, "read_notion_children", one_child)
    tree, pages = services.preview_notion(**args), []
    while True:
        pages += tree["pages"]
        if not tree["next_cursor"]:
            break
        tree = services.preview_notion(**args, cursor=tree["next_cursor"])
    # 깊이 3 페이지는 찾기만 하고 그 아래는 읽지 않는다
    assert [p["depth"] for p in pages] == [0, 1, 2, 3]
    assert len(reads) == 3

    # 개수 상한은 없다. 첫 응답에 루트 바로 아래 59개가 모두 실린다
    many = [
        {"id": str(UUID(int=i)), "title": "하위", "last_edited_time": None} for i in range(1, 60)
    ]
    monkeypatch.setattr(services, "read_notion_children", lambda **kw: (many, [], None))
    assert len(services.preview_notion(**args)["pages"]) == 60

    # 예산을 다 쓰면 오류 대신 찾은 목록과 이어 찾을 값을 돌려준다(루트 안 토글이 끝없이 이어짐)
    now = [0.0]
    monkeypatch.setattr(services, "time", SimpleNamespace(monotonic=lambda: now[0]))

    def slow_toggles(*, block_id, **kw):
        now[0] += 7.0
        return [], [("blocks", f"{block_id}-t")], None

    monkeypatch.setattr(services, "read_notion_children", slow_toggles)
    tree = services.preview_notion(**args)
    assert [p["depth"] for p in tree["pages"]] == [0]
    assert tree["next_cursor"] and tree["stop_reason"] is None and tree["retry_after"] is None

    # 한도 대기가 예산을 넘거나 응답 하나가 늦으면 이유를 알리고 멈춘다. 이어 값은 같은 자리다
    for reason in ("rate_limited", "timeout", "deadline"):

        def budget(reason=reason, **kw):
            raise NotionTimeBudgetError(reason, "Notion API 요청 제한 시간을 초과했습니다.")

        monkeypatch.setattr(services, "read_notion_children", budget)
        again = services.preview_notion(**args, cursor=tree["next_cursor"])
        assert again["pages"] == []
        assert services._load_preview_frontier(
            again["next_cursor"], NOTION_HEX_ID
        ) == services._load_preview_frontier(tree["next_cursor"], NOTION_HEX_ID)
        assert again["stop_reason"] == (None if reason == "deadline" else reason)
        assert (again["retry_after"] or 0) >= (1 if reason == "rate_limited" else 0)

    # 그 밖의 Notion 오류(5xx·연결)는 부분 성공으로 바꾸지 않는다
    def upstream(**kw):
        raise NotionUpstreamError()

    monkeypatch.setattr(services, "read_notion_children", upstream)
    with pytest.raises(NotionUpstreamError):
        services.preview_notion(**args, cursor=tree["next_cursor"])


@pytest.mark.django_db(transaction=True)
def test_preview_and_select_collect_includes_database_rows_and_nested_children(
    monkeypatch, settings, django_assert_num_queries
):
    settings.ROOT_URLCONF = __name__
    settings.DEV_BYPASS_AUTH = True
    written_row, nested_row, leaf = (str(UUID(int=i)) for i in (1, 2, 3))
    titles = {
        NOTION_UUID: "Learning Logs",
        written_row: "행 본문",
        nested_row: "일자 기록",
        leaf: "하위 학습 노트",
    }
    edited = {
        NOTION_UUID: "2024-01-01T00:00:00Z",
        written_row: "2024-01-02T00:00:00Z",
        nested_row: "2024-01-03T00:00:00Z",
        leaf: "2024-01-04T00:00:00Z",
    }
    calls = []

    def request(_client, method, url, **kwargs):
        path = url.removeprefix("https://api.notion.com/v1/")
        calls.append((method, path))
        if path == "databases/db/query":
            assert method == "POST"
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": row_id,
                            "properties": {
                                "title": {
                                    "type": "title",
                                    "title": [{"plain_text": titles[row_id]}],
                                }
                            },
                            "last_edited_time": edited[row_id],
                        }
                        for row_id in (written_row, nested_row)
                    ],
                    "has_more": False,
                },
            )
        assert method == "GET"
        if path.startswith("pages/"):
            page_id = path.removeprefix("pages/")
            return httpx.Response(
                200,
                json={
                    "properties": {
                        "title": {"type": "title", "title": [{"plain_text": titles[page_id]}]}
                    },
                    "last_edited_time": edited[page_id],
                },
            )
        block_id = path.split("/")[1]
        if block_id == NOTION_UUID:
            return httpx.Response(
                200,
                json={
                    "results": [{"id": "db", "type": "child_database", "has_children": False}],
                    "has_more": False,
                },
            )
        if block_id == written_row:
            return httpx.Response(
                200, json={"results": [_paragraph("본문이 있는 행")], "has_more": False}
            )
        if block_id == nested_row:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": leaf,
                            "type": "child_page",
                            "child_page": {"title": titles[leaf]},
                            "last_edited_time": edited[leaf],
                            "has_children": False,
                        }
                    ],
                    "has_more": False,
                },
            )
        if block_id == leaf:
            return httpx.Response(
                200, json={"results": [_paragraph("하위 페이지 본문")], "has_more": False}
            )
        return httpx.Response(200, json={"results": [], "has_more": False})

    monkeypatch.setattr(httpx.Client, "request", request)
    body = {"notion_token": SENTINEL_TOKEN, "page_url": NOTION_URL}
    client = APIClient()
    url = "/api/sources/notion/"
    with django_assert_num_queries(1) as queries:
        res = client.post(url + "preview/", body, format="json")
    assert queries[0]["sql"].startswith("SELECT")
    assert res.status_code == 200
    assert res.json()["limit_reached"] is True
    pages = _preview_all(client, body)
    assert not Job.objects.exists()
    assert not SourceDocument.objects.exists()
    assert [(p["page_id"], p["title"], p["depth"], p["last_edited_time"]) for p in pages] == [
        (NOTION_HEX_ID, "Learning Logs", 0, edited[NOTION_UUID]),
        (UUID(written_row).hex, "행 본문", 1, edited[written_row]),
        (UUID(nested_row).hex, "일자 기록", 1, edited[nested_row]),
        (UUID(leaf).hex, "하위 학습 노트", 2, edited[leaf]),
    ]
    assert all(len(p["path"]) == p["depth"] + 1 for p in pages)
    assert ("GET", f"pages/{written_row}") not in calls
    assert ("GET", f"pages/{nested_row}") not in calls

    job = _wait_job(
        client.post(
            url,
            {**body, "selected_page_ids": [written_row, nested_row, leaf]},
            format="json",
        ).json()["job_id"]
    )
    assert job.status == Job.Status.SUCCEEDED
    summary = job.result_summary
    assert summary["documents_collected"] == 2
    assert set(SourceDocument.objects.values_list("external_id", flat=True)) == {
        UUID(written_row).hex,
        UUID(leaf).hex,
    }
    assert summary["skipped_page_ids"] == [UUID(nested_row).hex]


@pytest.mark.django_db(transaction=True)
def test_notion_extracts_property_only_database_as_table_chunk(monkeypatch, settings):
    settings.ROOT_URLCONF = __name__
    settings.DEV_BYPASS_AUTH = True
    row1, row2 = (str(UUID(int=i)) for i in (1, 2))
    db_rows = [
        {
            "id": row1,
            "last_edited_time": "2024-01-01T00:00:00Z",
            "properties": {
                "이름": {"type": "title", "title": [{"plain_text": "BM25"}]},
                "분류": {"type": "select", "select": {"name": "검색"}},
                "태그": {"type": "multi_select", "multi_select": [{"name": "키워드"}]},
                "점수": {"type": "number", "number": 8},
                "날짜": {"type": "date", "date": {"start": "2026-12-01"}},
                "완료": {"type": "checkbox", "checkbox": True},
                "메모": {"type": "rich_text", "rich_text": [{"plain_text": "희소 검색"}]},
                "빈열": {"type": "rich_text", "rich_text": []},
            },
        },
        {
            "id": row2,
            "last_edited_time": "2024-01-02T00:00:00Z",
            "properties": {
                "이름": {"type": "title", "title": [{"plain_text": "RRF"}]},
                "분류": {"type": "select", "select": {"name": "결합"}},
                "태그": {"type": "multi_select", "multi_select": [{"name": "랭킹"}]},
                "점수": {"type": "number", "number": 60},
                "날짜": {
                    "type": "date",
                    "date": {"start": "2026-12-02", "end": "2026-12-03"},
                },
                "완료": {"type": "checkbox", "checkbox": False},
                "메모": {"type": "rich_text", "rich_text": [{"plain_text": "순위|합산"}]},
                "빈열": {"type": "rich_text", "rich_text": []},
            },
        },
    ]

    def request(_client, method, url, **kwargs):
        path = url.removeprefix("https://api.notion.com/v1/")
        if path == "databases/db/query":
            assert method == "POST"
            return httpx.Response(200, json={"results": db_rows, "has_more": False})
        assert method == "GET"
        if path == f"pages/{NOTION_UUID}":
            return httpx.Response(
                200,
                json={
                    "properties": {
                        "title": {"type": "title", "title": [{"plain_text": "학습 허브"}]}
                    },
                    "last_edited_time": "2024-01-01T00:00:00Z",
                },
            )
        if path.startswith("pages/"):
            return httpx.Response(
                200,
                json={"properties": {}, "last_edited_time": "2024-01-01T00:00:00Z"},
            )
        if path == f"blocks/{NOTION_UUID}/children":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "db",
                            "type": "child_database",
                            "child_database": {"title": "학습 용어집"},
                            "has_children": False,
                        }
                    ],
                    "has_more": False,
                },
            )
        return httpx.Response(200, json={"results": [], "has_more": False})

    monkeypatch.setattr(httpx.Client, "request", request)
    res = APIClient().post(
        "/api/sources/notion/",
        {"notion_token": SENTINEL_TOKEN, "page_url": NOTION_URL},
        format="json",
    )
    assert res.status_code == 202
    job = _wait_job(res.json()["job_id"])
    assert job.status == Job.Status.SUCCEEDED
    assert SourceDocument.objects.count() == 1

    hub = SourceVersion.objects.get()
    assert "### 학습 용어집" in hub.body_md
    assert "| 이름 | 분류 | 태그 | 점수 | 날짜 | 완료 | 메모 |" in hub.body_md
    assert "| --- | --- | --- | --- | --- | --- | --- |" in hub.body_md
    assert (
        "| RRF | 결합 | 랭킹 | 60 | 2026-12-02 ~ 2026-12-03 | false | 순위\\|합산 |" in hub.body_md
    )
    assert "빈열" not in hub.body_md

    chunk = SourceChunk.objects.get(source_version=hub)
    assert chunk.body_text.splitlines() == [
        "학습 용어집",
        "이름 | 분류 | 태그 | 점수 | 날짜 | 완료 | 메모",
        "BM25 | 검색 | 키워드 | 8 | 2026-12-01 | true | 희소 검색",
        "RRF | 결합 | 랭킹 | 60 | 2026-12-02 ~ 2026-12-03 | false | 순위|합산",
    ]
