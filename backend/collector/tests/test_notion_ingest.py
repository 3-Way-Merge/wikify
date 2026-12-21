"""F02 체크포인트 #2: Notion API preflight·재귀 수집·Markdown 변환·이미지 로컬 저장 단위테스트."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from collector.exceptions import (
    InvalidSourceInputError,
    NotionAuthError,
    NotionUpstreamError,
    SourceFetchError,
)
from collector.ingest import notion
from collector.ingest.media import persist_image_bytes
from collector.ingest.normalization import compute_content_hash
from collector.ingest.notion import (
    compile_notion_blocks,
    fetch_notion_blocks_recursive,
    preflight_notion_page,
)

SENTINEL_TOKEN = "ntn_sentinel_do_not_leak_987654321"
PAGE_ID_HEX = "430207b56d5880469184c904c519ad2c"
PAGE_ID_UUID = "430207b5-6d58-8046-9184-c904c519ad2c"
PAGE_URL = f"https://app.notion.com/p/12-09-cs-db-v2-{PAGE_ID_HEX}"


def _rt(text: str, href: str | None = None) -> list[dict]:
    item: dict = {"plain_text": text, "text": {"content": text}}
    if href:
        item["href"] = href
        item["text"]["link"] = {"url": href}
    return [item]


def test_preflight_notion_page_succeeds_and_reads_metadata():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "id": PAGE_ID_UUID,
                "url": PAGE_URL,
                "last_edited_time": "2026-12-08T09:08:00.000Z",
                "properties": {
                    "title": {"type": "title", "title": _rt("12-09 cs스터디 - db v2")},
                },
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        meta = preflight_notion_page(
            notion_token=SENTINEL_TOKEN,
            page_url=PAGE_URL,
            client=client,
        )
    finally:
        client.close()

    assert meta.external_id == PAGE_ID_HEX
    assert meta.canonical_page_id == PAGE_ID_UUID
    assert meta.title == "12-09 cs스터디 - db v2"
    assert meta.last_edited_time == "2026-12-08T09:08:00.000Z"
    assert captured[0].url == f"https://api.notion.com/v1/pages/{PAGE_ID_UUID}"
    assert captured[0].headers["notion-version"] == "2022-06-28"


@pytest.mark.parametrize(
    ("status_code", "hint"),
    [(401, "Integration 토큰"), (403, "⋯ → 연결"), (404, "페이지 URL")],
)
def test_preflight_notion_page_maps_auth_and_not_found_to_400_without_token_leak(status_code, hint):
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                status_code,
                json={"code": "object_not_found", "message": f"denied {SENTINEL_TOKEN}"},
            )
        )
    )
    try:
        with pytest.raises(NotionAuthError) as exc_info:
            preflight_notion_page(
                notion_token=SENTINEL_TOKEN,
                page_url=PAGE_URL,
                client=client,
            )
    finally:
        client.close()

    assert exc_info.value.status_code == 400
    assert exc_info.value.default_code == "notion_auth_error"
    assert hint in str(exc_info.value.detail)
    assert SENTINEL_TOKEN not in str(exc_info.value.detail)


@pytest.mark.parametrize("status_code", [500, 502, 503])
def test_preflight_notion_page_maps_upstream_errors_to_502(status_code):
    client = httpx.Client(transport=httpx.MockTransport(lambda _req: httpx.Response(status_code)))
    try:
        with pytest.raises(NotionUpstreamError) as exc_info:
            preflight_notion_page(
                notion_token=SENTINEL_TOKEN,
                page_url=PAGE_URL,
                client=client,
            )
    finally:
        client.close()

    assert exc_info.value.status_code == 502


@pytest.fixture
def notion_clock(monkeypatch):
    """가짜 시계와 잠들기 기록. 잠든 만큼 시계가 흐르므로 실제로는 0초도 기다리지 않는다."""
    now = [1000.0]
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(notion, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(notion, "_sleep", sleep)
    return waits


def _preflight_with(responses: list[httpx.Response], **kwargs):
    attempts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return responses[min(len(attempts), len(responses)) - 1]

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        try:
            return preflight_notion_page(
                notion_token=SENTINEL_TOKEN, page_url=PAGE_URL, client=client, **kwargs
            ), attempts
        except NotionUpstreamError as exc:
            return exc, attempts


def test_notion_get_and_post_share_one_request_interval(monkeypatch, notion_clock):
    monkeypatch.setattr(notion, "MIN_REQUEST_INTERVAL_SECONDS", 0.38)
    children = {
        PAGE_ID_UUID: [
            {"id": "db1", "type": "child_database", "child_database": {"title": "DB"}},
            {"id": "p1", "type": "paragraph", "has_children": True, "paragraph": {"rich_text": []}},
        ],
        "p1": [],
    }
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if request.method == "POST":
            return httpx.Response(200, json={"results": [], "has_more": False})
        return httpx.Response(200, json={"results": children[request.url.path.split("/")[3]]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        fetch_notion_blocks_recursive(
            notion_token=SENTINEL_TOKEN, root_block_id=PAGE_ID_UUID, client=client
        )

    assert methods == ["GET", "POST", "GET"]
    assert notion_clock == pytest.approx([0.38, 0.38])


def test_notion_429_waits_retry_after_then_succeeds(notion_clock):
    meta, attempts = _preflight_with(
        [
            httpx.Response(429, headers={"Retry-After": "1"}),
            httpx.Response(200, json={"properties": {}}),
        ]
    )

    assert meta.canonical_page_id == PAGE_ID_UUID
    assert len(attempts) == 2
    assert notion_clock == pytest.approx([1.5])


def test_notion_429_caps_huge_retry_after_at_60_seconds(notion_clock):
    meta, attempts = _preflight_with(
        [
            httpx.Response(429, headers={"Retry-After": "3600"}),
            httpx.Response(200, json={"properties": {}}),
        ],
        deadline_seconds=90,
    )

    assert meta.canonical_page_id == PAGE_ID_UUID
    assert len(attempts) == 2
    assert notion_clock == pytest.approx([60.5])


@pytest.mark.parametrize("headers", [{}, {"Retry-After": "soon"}, {"Retry-After": "nan"}])
def test_notion_429_without_usable_retry_after_backs_off_then_fails(notion_clock, headers):
    error, attempts = _preflight_with([httpx.Response(429, headers=headers)], deadline_seconds=60)

    assert isinstance(error, NotionUpstreamError)
    assert len(attempts) == 4
    assert SENTINEL_TOKEN not in str(error.detail)
    assert notion_clock == pytest.approx([2, 4, 8])


def test_notion_429_fails_at_once_when_retry_after_passes_deadline(notion_clock):
    error, attempts = _preflight_with([httpx.Response(429, headers={"Retry-After": "30"})])
    # 한도는 공용이라 포기한 요청의 Retry-After 동안 다음 요청도 보내지 않고 끝난다
    after, after_attempts = _preflight_with([httpx.Response(200, json={"properties": {}})])

    assert isinstance(error, NotionUpstreamError)
    assert len(attempts) == 1
    assert SENTINEL_TOKEN not in str(error.detail)
    assert isinstance(after, NotionUpstreamError)
    assert after_attempts == []
    assert notion_clock == []


def test_fetch_notion_blocks_recursive_handles_pagination_toggle_headings_and_synced_cycles():
    pages_by_parent = {
        (PAGE_ID_UUID, None): {
            "results": [
                {
                    "id": "b1",
                    "type": "heading_3",
                    "has_children": True,
                    "heading_3": {"is_toggleable": True, "rich_text": _rt("토글 제목")},
                }
            ],
            "has_more": True,
            "next_cursor": "cur-2",
        },
        (PAGE_ID_UUID, "cur-2"): {
            "results": [
                {
                    "id": "sync-ref-1",
                    "type": "synced_block",
                    "has_children": True,
                    "synced_block": {"synced_from": {"block_id": "sync-origin"}},
                },
                {
                    "id": "sync-ref-2",
                    "type": "synced_block",
                    "has_children": True,
                    "synced_block": {"synced_from": {"block_id": "sync-origin"}},
                },
            ],
            "has_more": False,
            "next_cursor": None,
        },
        ("b1", None): {
            "results": [
                {
                    "id": "b1-child",
                    "type": "paragraph",
                    "has_children": False,
                    "paragraph": {"rich_text": _rt("토글 제목 내부 문단")},
                }
            ],
            "has_more": False,
            "next_cursor": None,
        },
        ("sync-origin", None): {
            "results": [
                {
                    "id": "sync-leaf",
                    "type": "paragraph",
                    "has_children": False,
                    "paragraph": {"rich_text": _rt("동기화 원본 문장")},
                },
                # 사이클 유도: 원본이 자기 자신을 다시 가리킴
                {
                    "id": "sync-loop",
                    "type": "synced_block",
                    "has_children": True,
                    "synced_block": {"synced_from": {"block_id": "sync-origin"}},
                },
            ],
            "has_more": False,
            "next_cursor": None,
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        block_id = request.url.path.split("/")[3]
        cursor = request.url.params.get("start_cursor")
        return httpx.Response(200, json=pages_by_parent[(block_id, cursor)])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        tree = fetch_notion_blocks_recursive(
            notion_token=SENTINEL_TOKEN,
            root_block_id=PAGE_ID_UUID,
            client=client,
        )
    finally:
        client.close()

    compiled = compile_notion_blocks(tree, title="테스트 페이지")
    assert "### 토글 제목" in compiled.body_md
    assert "토글 제목 내부 문단" in compiled.body_md
    assert compiled.body_md.count("동기화 원본 문장") == 2
    # 반복 출현한 synced block leaf도 고유 locator를 가져 UNIQUE 충돌이 나지 않는다
    locators = [c.locator for c in compiled.chunks]
    assert len(locators) == len(set(locators))
    assert all(len(loc) <= 255 for loc in locators)


def test_table_without_header_keeps_empty_cells_and_literal_pipes():
    table = {
        "id": "table-1",
        "type": "table",
        "table": {"table_width": 3, "has_column_header": False},
        "_children": [
            {
                "type": "table_row",
                "table_row": {"cells": [_rt("오렌지 | 귤"), [], _rt("150원")]},
            }
        ],
    }

    compiled = compile_notion_blocks([table])

    assert compiled.body_md == "|  |  |  |\n| --- | --- | --- |\n| 오렌지 \\| 귤 |  | 150원 |"
    assert compiled.chunks[0].body_text == "오렌지 | 귤 |  | 150원"


def test_toggle_ends_table_before_closing_tag():
    table = {
        "type": "table",
        "table": {"table_width": 2, "has_column_header": True},
        "_children": [
            {"type": "table_row", "table_row": {"cells": [_rt("항목"), _rt("수량")]}},
            {"type": "table_row", "table_row": {"cells": [_rt("사과"), _rt("2")]}},
        ],
    }
    toggle = {"type": "toggle", "toggle": {"rich_text": _rt("목록")}, "_children": [table]}

    body = compile_notion_blocks([toggle]).body_md

    assert body.endswith("| 항목 | 수량 |\n| --- | --- |\n| 사과 | 2 |\n\n</details>")


def test_compile_notion_blocks_preserves_order_links_code_fallbacks_and_stable_images(
    tmp_path: Path,
):
    png_bytes = b"\x89PNG\r\n\x1a\nfake-image-payload"

    def make_blocks(signed_image_url: str) -> list[dict]:
        return [
            {
                "id": "1001",
                "type": "heading_1",
                "heading_1": {"rich_text": _rt("섹션 1")},
                "_children": [],
            },
            {
                "id": "1002",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [
                        {"plain_text": "공식 ", "text": {"content": "공식 "}},
                        {
                            "plain_text": "문서",
                            "href": "https://example.com/docs",
                            "text": {
                                "content": "문서",
                                "link": {"url": "https://example.com/docs"},
                            },
                        },
                        {"plain_text": " 참고", "text": {"content": " 참고"}},
                    ]
                },
                "_children": [],
            },
            {
                "id": "1003",
                "type": "bulleted_list_item",
                "bulleted_list_item": {"rich_text": _rt("항목 A")},
                "_children": [
                    {
                        "id": "1003a",
                        "type": "numbered_list_item",
                        "numbered_list_item": {"rich_text": _rt("하위 번호 1")},
                        "_children": [],
                    }
                ],
            },
            {
                "id": "1004",
                "type": "code",
                "code": {
                    "language": "python",
                    "rich_text": _rt("  def f():\n      return 1\n"),
                },
                "_children": [],
            },
            {
                "id": "1005",
                "type": "toggle",
                "toggle": {"rich_text": _rt("토글 요약")},
                "_children": [
                    {
                        "id": "1005a",
                        "type": "heading_4",
                        "heading_4": {"rich_text": _rt("하위 H4 폴백")},
                        "_children": [],
                    }
                ],
            },
            {
                "id": "1006",
                "type": "table",
                "table": {"table_width": 2, "has_column_header": True},
                "_children": [
                    {
                        "id": "1006r1",
                        "type": "table_row",
                        "table_row": {"cells": [_rt("항목"), _rt("권장값")]},
                    },
                    {
                        "id": "1006r2",
                        "type": "table_row",
                        "table_row": {"cells": [_rt("청크"), _rt("500토큰")]},
                    },
                ],
            },
            {
                "id": "1007",
                "type": "callout",
                "callout": {"rich_text": _rt("주의 콜아웃")},
                "_children": [],
            },
            {
                "id": "1008",
                "type": "image",
                "image": {
                    "type": "file",
                    "file": {"url": signed_image_url},
                    "caption": _rt("아키텍처 그림"),
                },
                "_children": [],
            },
        ]

    def fake_persister(url: str) -> tuple[str, str]:
        return persist_image_bytes(
            png_bytes,
            content_type="image/png",
            source_url=url,
            media_root=tmp_path,
        )

    signed_url_1 = "https://s3.example.com/img.png?X-Amz-Signature=sig_first_hour"
    signed_url_2 = "https://s3.example.com/img.png?X-Amz-Signature=sig_second_hour"

    first = compile_notion_blocks(
        make_blocks(signed_url_1),
        title="종합 노트",
        last_edited_time="2026-12-08T09:08:00.000Z",
        image_persister=fake_persister,
    )
    second = compile_notion_blocks(
        make_blocks(signed_url_2),
        title="종합 노트",
        last_edited_time="2026-12-08T09:08:00.000Z",
        image_persister=fake_persister,
    )

    # 순서 유지 검증
    ordered_markers = [
        "# 종합 노트",
        "# 섹션 1",
        "공식 [문서](https://example.com/docs) 참고",
        "- 항목 A",
        "  1. 하위 번호 1",
        "```python\n  def f():\n      return 1\n\n```",
        "<summary>토글 요약</summary>",
        "하위 H4 폴백",
        "| 항목 | 권장값 |\n| --- | --- |\n| 청크 | 500토큰 |",
        "주의 콜아웃",
        "![아키텍처 그림](/media/notion_images/",
    ]
    positions = [first.body_md.index(marker) for marker in ordered_markers]
    assert positions == sorted(positions)
    table_chunk = next(chunk for chunk in first.chunks if chunk.locator == "1006")
    assert table_chunk.body_text == "항목 | 권장값\n청크 | 500토큰"

    # 이미지 로컬 파일 저장 및 만료 URL 치환 검증
    assert len(first.metadata_json["local_images"]) == 1
    rel_path = first.metadata_json["local_images"][0]
    assert (tmp_path / rel_path).read_bytes() == png_bytes
    assert "X-Amz-Signature" not in first.body_md
    assert "X-Amz-Signature" not in json.dumps(first.metadata_json)

    # 서명 URL이 달라도 동일 bytes 이미지면 안정 경로로 치환되어 content_hash 불변
    assert first.body_md == second.body_md
    assert compute_content_hash(first.body_md) == compute_content_hash(second.body_md)
    assert [c.ordinal for c in first.chunks] == list(range(1, len(first.chunks) + 1))


def test_compile_notion_blocks_fails_if_image_download_fails():
    blocks = [
        {
            "id": "img-1",
            "type": "image",
            "image": {
                "type": "external",
                "external": {"url": "https://cdn.example.com/missing.png"},
                "caption": _rt("실패 이미지"),
            },
            "_children": [],
        }
    ]

    def failing_persister(_url: str) -> tuple[str, str]:
        raise SourceFetchError("다운로드 실패")

    with pytest.raises(SourceFetchError):
        compile_notion_blocks(blocks, image_persister=failing_persister)


def test_persist_image_bytes_rejects_non_image_content_type(tmp_path: Path):
    with pytest.raises(InvalidSourceInputError):
        persist_image_bytes(
            b"<html>not an image</html>",
            content_type="text/html",
            source_url="https://example.com/a.png",
            media_root=tmp_path,
        )
