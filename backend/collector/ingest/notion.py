"""Notion API preflight·재귀 블록 수집·Markdown 변환·이미지 로컬 영구 저장."""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections import Counter
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx

from collector.exceptions import (
    InvalidSourceInputError,
    NotionAuthError,
    NotionPageAccessError,
    NotionUpstreamError,
    SourceFetchError,
)
from collector.ingest.media import persist_image_bytes
from collector.ingest.normalization import (
    MAX_EXTERNAL_ID_LENGTH,
    compute_content_hash,
    normalize_newlines,
    parse_notion_page_id,
)
from collector.ingest.security import safe_fetch_bytes
from collector.ingest.types import (
    ChunkDraft,
    CompiledNotionContent,
    NotionPageMeta,
    SourceIngestDraft,
)
from collector.models import SourceDocument

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
PREFLIGHT_DEADLINE_SECONDS = 5.0
BLOCKS_DEADLINE_SECONDS = 90.0
IMAGE_FETCH_DEADLINE_SECONDS = 10.0
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MiB
MAX_BLOCK_DEPTH = 6
MAX_TOTAL_BLOCKS = 2000
# Notion 요청 한도(integration당 평균 초당 3회)는 프로세스 전체가 나눠 쓰므로 제한기도 하나다.
# 간격 0.38초는 그 한도보다 조금 느리게 보낸다.
MIN_REQUEST_INTERVAL_SECONDS = 0.38
MAX_RATE_LIMIT_RETRIES = 3
# Retry-After가 아주 크면 공용 대기 시각이 그만큼 밀려 모든 Notion 요청이 막히므로 상한을 둔다.
MAX_RETRY_AFTER_SECONDS = 60.0
MAX_RESPONSE_SECONDS = 10.0  # 응답 하나를 기다리는 상한
# 공용 차례를 이보다 오래 기다려야 하면 평소 간격이 아니라 요청 한도(429 대기) 때문이다
RATE_LIMIT_WAIT_SECONDS = 1.0
UNTITLED_PAGE_TITLE = "Untitled Notion Page"
_rate_lock = threading.Lock()
_next_allowed_at = 0.0  # time.monotonic() 기준
_sleep = time.sleep  # 테스트가 실제로 잠들지 않도록 바꿔 끼운다

ImagePersister = Callable[[str], tuple[str, str]]


class NotionTimeBudgetError(NotionUpstreamError):
    """호출자의 제한 시간 안에 Notion 요청을 끝내지 못함. 응답은 그대로 502다.

    `reason`: `deadline`(제한 시간이 다 됨), `rate_limited`(공용 제한기·429 대기가 제한 시간을
    넘김), `timeout`(응답 하나가 10초 안에 오지 않음). 미리보기는 루트를 확인한 뒤 이 오류를 만나면
    찾은 목록을 버리지 않고 이어 불러오기로 넘긴다.
    """

    # Job은 예외 문구 대신 클래스에 고정된 문구만 남긴다(wiki/jobs.py). 일시 오류와 구별되게 한다
    default_detail = "Notion API 제한 시간 안에 페이지를 읽지 못했습니다. 잠시 뒤 다시 시도하세요."

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _notion_headers(notion_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {notion_token}",
        "Notion-Version": NOTION_VERSION,
    }


def _extract_page_title(page_payload: dict[str, Any]) -> str:
    properties = page_payload.get("properties")
    if isinstance(properties, dict):
        for prop in properties.values():
            if isinstance(prop, dict) and prop.get("type") == "title":
                title_items = prop.get("title") or []
                text = "".join(item.get("plain_text", "") for item in title_items).strip()
                if text:
                    return text
    # 데이터베이스는 제목이 속성이 아니라 최상위 title(rich_text 배열)에 있다
    top_title = page_payload.get("title")
    if isinstance(top_title, list):
        text = "".join(
            item.get("plain_text", "") for item in top_title if isinstance(item, dict)
        ).strip()
        if text:
            return text
    return UNTITLED_PAGE_TITLE


def _row_entry(row: dict[str, Any]) -> dict[str, Any]:
    """DB query 결과의 행(페이지 객체) 하나를 행 메타로 줄인다."""
    edited = row.get("last_edited_time")
    properties = row.get("properties")
    return {
        "id": str(row["id"]),
        "title": _extract_page_title(row),
        "last_edited_time": edited if isinstance(edited, str) else None,
        "properties": properties if isinstance(properties, dict) else {},
    }


def _handle_notion_status(response: httpx.Response) -> None:
    status = response.status_code
    if status == 200:
        return
    if status == 401:
        raise NotionAuthError()
    if status in (403, 404):
        raise NotionPageAccessError()
    if status == 429 or status >= 500:
        raise NotionUpstreamError()
    raise InvalidSourceInputError("Notion 페이지 요청이 올바르지 않습니다.")


def _rate_limit_delay(response: httpx.Response, attempt: int) -> float:
    try:
        seconds = float(response.headers.get("Retry-After", ""))
    except ValueError:
        seconds = math.nan
    if math.isfinite(seconds) and seconds >= 0:
        return min(seconds, MAX_RETRY_AFTER_SECONDS) + 0.5
    return 2.0 * 2**attempt


def _notion_request(
    client: httpx.Client, method: str, url: str, *, deadline: float, **kwargs: Any
) -> httpx.Response:
    """공용 제한기를 거쳐 Notion API를 부르고, 429는 Retry-After만큼 쉬고 최대 3번 다시 시도한다."""
    global _next_allowed_at
    # Client.request 대신 get/post로 보내야 두 방식의 기존 테스트 monkeypatch가 모두 걸린다.
    send = client.post if method == "POST" else client.get
    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        with _rate_lock:
            now = time.monotonic()
            start = max(now, _next_allowed_at)
            # 평소 간격(0.38초)만큼 기다리다 넘는 것은 제한 시간이 다 된 것이다
            if now >= deadline or (start >= deadline and start - now <= RATE_LIMIT_WAIT_SECONDS):
                raise NotionTimeBudgetError("deadline", "Notion API 요청 제한 시간을 초과했습니다.")
            if start >= deadline:
                # 앞선 요청들의 429 대기가 이 요청의 제한 시간 뒤까지 공용 차례를 밀어 두었다
                raise NotionTimeBudgetError(
                    "rate_limited",
                    "Notion API 요청 한도 때문에 제한 시간 안에 요청하지 못했습니다. "
                    "잠시 뒤 다시 시도하세요.",
                )
            _next_allowed_at = start + MIN_REQUEST_INTERVAL_SECONDS
        if start > now:
            _sleep(start - now)
        timeout = min(deadline - start, MAX_RESPONSE_SECONDS)
        try:
            response = send(url, timeout=timeout, **kwargs)
        except httpx.TimeoutException as exc:
            reason = "timeout" if timeout == MAX_RESPONSE_SECONDS else "deadline"
            raise NotionTimeBudgetError(reason, "Notion API 응답 시간이 초과되었습니다.") from exc
        except httpx.HTTPError as exc:
            raise NotionUpstreamError("Notion API 연결 중 오류가 발생했습니다.") from exc
        if response.status_code != 429:
            return response
        delay = _rate_limit_delay(response, attempt)
        now = time.monotonic()
        # 한도는 공용이라 이 요청이 포기하더라도 다른 요청도 Retry-After만큼 물러나게 한다.
        with _rate_lock:
            _next_allowed_at = max(_next_allowed_at, now + delay)
        # 다시 시도해도 계속 429이거나, 기다려도 제한 시간 안에 못 끝나면 헛되이 잠들지 않고 멈춘다.
        if attempt == MAX_RATE_LIMIT_RETRIES or now + delay >= deadline:
            raise NotionTimeBudgetError(
                "rate_limited", "Notion API 요청 한도를 초과했습니다. 잠시 뒤 다시 시도하세요."
            )
    raise AssertionError("unreachable")  # 반복은 반환하거나 예외로만 끝난다


def notion_slot_delay() -> float:
    """공용 제한기의 다음 차례까지 남은 초. 앞선 429의 Retry-After 대기를 포함한다."""
    with _rate_lock:
        return max(0.0, _next_allowed_at - time.monotonic())


def preflight_notion_page(
    *,
    notion_token: str,
    page_url: str,
    deadline_seconds: float = PREFLIGHT_DEADLINE_SECONDS,
    client: httpx.Client | None = None,
    allow_database: bool = False,
) -> NotionPageMeta:
    """고정 Notion API 호스트에서 페이지 접근 권한과 수정 시각을 확인한다.

    `allow_database=True`(사용자가 입력한 루트만)면 pages API가 `400`/`404`로 거절할 때
    풀페이지 데이터베이스로 보고 `GET /v1/databases/{id}`를 한 번 더 부른다.
    """
    token = notion_token.strip()
    if not token:
        raise NotionAuthError()

    external_id, canonical_page_id = parse_notion_page_id(page_url)

    owns_client = client is None
    http_client = client or httpx.Client(follow_redirects=False)
    deadline = time.monotonic() + deadline_seconds

    try:
        response = _notion_request(
            http_client,
            "GET",
            f"{NOTION_API_BASE}/pages/{canonical_page_id}",
            deadline=deadline,
            headers=_notion_headers(token),
        )
        is_database = allow_database and response.status_code in (400, 404)
        if is_database:
            response = _notion_request(
                http_client,
                "GET",
                f"{NOTION_API_BASE}/databases/{canonical_page_id}",
                deadline=deadline,
                headers=_notion_headers(token),
            )
        _handle_notion_status(response)

        try:
            payload = response.json()
        except ValueError as exc:
            raise NotionUpstreamError("Notion API 응답을 해석할 수 없습니다.") from exc

        title = _extract_page_title(payload)
        raw_url = payload.get("url")
        if isinstance(raw_url, str) and raw_url.startswith("https://") and len(raw_url) <= 255:
            original_url = raw_url
        else:
            original_url = page_url.strip()

        last_edited = payload.get("last_edited_time")
        return NotionPageMeta(
            external_id=external_id,
            canonical_page_id=canonical_page_id,
            title=title,
            original_url=original_url,
            last_edited_time=last_edited if isinstance(last_edited, str) else None,
            is_database=is_database,
        )
    finally:
        if owns_client:
            http_client.close()


def fetch_notion_blocks_recursive(
    *,
    notion_token: str,
    root_block_id: str,
    deadline_seconds: float = BLOCKS_DEADLINE_SECONDS,
    max_depth: int = MAX_BLOCK_DEPTH,
    max_blocks: int = MAX_TOTAL_BLOCKS,
    client: httpx.Client | None = None,
    root_is_database: bool = False,
    known_locators: Collection[str] = (),
) -> list[dict[str, Any]]:
    """모든 부모 페이지네이션(has_more/next_cursor)과 has_children 재귀 순회를 수행한다.

    `root_is_database`면 루트가 풀페이지 DB라 블록 대신 행 목록을 합성 `child_database` 블록
    하나로 돌려준다. `known_locators`는 지난 버전의 청크 위치다. 표를 읽은 적이 있는 DB가 거기 있다.
    """
    token = notion_token.strip()
    deadline = time.monotonic() + deadline_seconds
    owns_client = client is None
    http_client = client or httpx.Client(follow_redirects=False)
    visited_count = 0

    def _query_database_rows(database_id: str) -> list[dict[str, Any]]:
        """DB 행(페이지) 메타 목록. 링크된 뷰·미공유 DB(400/403/404)는 그 DB만 건너뛴다.

        루트 DB, 읽던 DB의 다음 쪽, 지난 버전에 표가 있던 DB의 거절은 오류다. 행이 빠진 본문을
        새 버전으로 저장하지 않는다.
        """
        rows: list[dict[str, Any]] = []
        body: dict[str, Any] = {"page_size": 100}
        while True:
            response = _notion_request(
                http_client,
                "POST",
                f"{NOTION_API_BASE}/databases/{database_id}/query",
                deadline=deadline,
                headers=_notion_headers(token),
                json=body,
            )
            skippable = (
                database_id != root_block_id
                and "start_cursor" not in body
                and database_id.replace("-", "") not in known_locators
            )
            if skippable and response.status_code in (400, 403, 404):
                return []
            _handle_notion_status(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise NotionUpstreamError("Notion 블록 응답을 해석할 수 없습니다.") from exc
            rows.extend(_row_entry(row) for row in data.get("results", []) if row.get("id"))
            if not data.get("has_more") or not data.get("next_cursor"):
                return rows
            body["start_cursor"] = data["next_cursor"]

    def _fetch_children(
        block_id: str,
        depth: int,
        ancestors: frozenset[str],
        *,
        allow_missing: bool = False,
    ) -> list[dict[str, Any]]:
        nonlocal visited_count
        if depth > max_depth or visited_count >= max_blocks:
            return []

        collected: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            params: dict[str, Any] = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor

            response = _notion_request(
                http_client,
                "GET",
                f"{NOTION_API_BASE}/blocks/{block_id}/children",
                deadline=deadline,
                headers=_notion_headers(token),
                params=params,
            )
            if allow_missing and response.status_code in (403, 404):
                return []
            _handle_notion_status(response)

            try:
                data = response.json()
            except ValueError as exc:
                raise NotionUpstreamError("Notion 블록 응답을 해석할 수 없습니다.") from exc

            for raw_block in data.get("results", []):
                if visited_count >= max_blocks:
                    break
                visited_count += 1
                block = dict(raw_block)
                b_id = str(block.get("id", ""))
                b_type = block.get("type", "")
                block["_children"] = []

                if b_type == "synced_block":
                    synced_payload = block.get("synced_block") or {}
                    synced_from = synced_payload.get("synced_from")
                    if isinstance(synced_from, dict) and synced_from.get("block_id"):
                        origin_id = str(synced_from["block_id"])
                        if origin_id not in ancestors:
                            block["_children"] = _fetch_children(
                                origin_id,
                                depth + 1,
                                ancestors | {b_id, origin_id},
                                allow_missing=True,
                            )
                    elif block.get("has_children") and b_id and b_id not in ancestors:
                        block["_children"] = _fetch_children(
                            b_id,
                            depth + 1,
                            ancestors | {b_id},
                        )
                elif b_type == "child_database" and b_id:
                    block["_row_pages"] = _query_database_rows(b_id)
                elif (
                    b_type not in ("child_page", "child_database")
                    and block.get("has_children")
                    and b_id
                    and b_id not in ancestors
                ):
                    block["_children"] = _fetch_children(
                        b_id,
                        depth + 1,
                        ancestors | {b_id},
                    )

                collected.append(block)

            if not data.get("has_more") or visited_count >= max_blocks:
                break
            cursor = data.get("next_cursor")
            if not cursor:
                break

        return collected

    try:
        if root_is_database:
            # 풀페이지 DB에는 blocks/{id}/children이 없다. 페이지 안 DB와 같은 경로(미리보기 행
            # 목록·속성 표 청크·본문 있는 행 개별 수집)를 타도록 합성 블록으로 감싼다.
            # 제목은 문서 제목(# ...)과 겹치므로 비워 둔다.
            return [
                {
                    "id": root_block_id,
                    "type": "child_database",
                    "child_database": {"title": ""},
                    "_children": [],
                    "_row_pages": _query_database_rows(root_block_id),
                }
            ]
        return _fetch_children(root_block_id, 0, frozenset({root_block_id}))
    finally:
        if owns_client:
            http_client.close()


def read_notion_children(
    *,
    notion_token: str,
    kind: str,
    block_id: str,
    cursor: str | None,
    deadline: float,
    client: httpx.Client,
) -> tuple[list[dict[str, Any]], list[tuple[str, str]], str | None]:
    """미리보기 한 걸음: 컨테이너 하나의 결과 한 쪽(최대 100개)만 Notion API 1회로 읽는다.

    `kind`는 `blocks`(페이지·블록 본문), `synced`(동기화 원본), `database`(DB 행). 돌려주는 값은
    (찾은 하위 페이지 `[{id, title, last_edited_time}]`, 같은 페이지 안에서 더 읽을 컨테이너
    `[(kind, block_id)]`, 이 컨테이너의 다음 cursor)이다. 거절된 컨테이너를 건너뛸지는 호출자가
    정한다. 표의 자식은 `table_row`뿐이라 페이지를 담을 수 없어 읽지 않는다.
    """
    headers = _notion_headers(notion_token.strip())
    paging: dict[str, Any] = {"page_size": 100}
    if cursor:
        paging["start_cursor"] = cursor
    if kind == "database":
        url = f"{NOTION_API_BASE}/databases/{block_id}/query"
        response = _notion_request(
            client, "POST", url, deadline=deadline, headers=headers, json=paging
        )
    else:
        url = f"{NOTION_API_BASE}/blocks/{block_id}/children"
        response = _notion_request(
            client, "GET", url, deadline=deadline, headers=headers, params=paging
        )
    _handle_notion_status(response)
    try:
        data = response.json()
    except ValueError as exc:
        raise NotionUpstreamError("Notion 블록 응답을 해석할 수 없습니다.") from exc

    pages: list[dict[str, Any]] = []
    containers: list[tuple[str, str]] = []
    for item in data.get("results", []):
        item_id = str(item.get("id") or "")
        if not item_id:
            continue
        if kind == "database":
            pages.append(_row_entry(item))
            continue
        item_type = item.get("type")
        if item_type == "child_page":
            edited = item.get("last_edited_time")
            pages.append(
                {
                    "id": item_id,
                    "title": str((item.get("child_page") or {}).get("title") or "").strip()
                    or UNTITLED_PAGE_TITLE,
                    "last_edited_time": edited if isinstance(edited, str) else None,
                }
            )
        elif item_type == "child_database":
            containers.append(("database", item_id))
        elif item_type == "synced_block":
            origin = ((item.get("synced_block") or {}).get("synced_from") or {}).get("block_id")
            if origin:
                containers.append(("synced", str(origin)))
            elif item.get("has_children"):
                containers.append(("blocks", item_id))
        elif item_type != "table" and item.get("has_children"):
            containers.append(("blocks", item_id))
    next_cursor = data.get("next_cursor") if data.get("has_more") else None
    return pages, containers, next_cursor if isinstance(next_cursor, str) else None


def render_rich_text(
    rich_text: list[dict[str, Any]] | None,
    *,
    preserve_links: bool = True,
    preserve_whitespace: bool = False,
) -> str:
    """Notion rich_text 배열을 텍스트/Markdown 링크로 변환한다."""
    if not rich_text:
        return ""

    parts: list[str] = []
    for item in rich_text:
        if not isinstance(item, dict):
            continue
        plain = item.get("plain_text")
        if plain is None:
            text_obj = item.get("text")
            plain = text_obj.get("content", "") if isinstance(text_obj, dict) else ""
        text_str = str(plain)

        href = item.get("href")
        if not href and isinstance(item.get("text"), dict):
            link = item["text"].get("link")
            if isinstance(link, dict):
                href = link.get("url")

        if preserve_links and href and text_str.strip():
            parts.append(f"[{text_str}]({href})")
        else:
            parts.append(text_str)

    joined = "".join(parts)
    if preserve_whitespace:
        return normalize_newlines(joined)
    return normalize_newlines(joined).strip()


def _extract_image_url(image_payload: dict[str, Any]) -> str | None:
    img_type = image_payload.get("type")
    if img_type == "file" and isinstance(image_payload.get("file"), dict):
        url = image_payload["file"].get("url")
        return str(url) if url else None
    if img_type == "external" and isinstance(image_payload.get("external"), dict):
        url = image_payload["external"].get("url")
        return str(url) if url else None
    return None


def _default_image_persister(media_root: Path | None = None) -> ImagePersister:
    def _persist(image_url: str) -> tuple[str, str]:
        resource = safe_fetch_bytes(
            image_url,
            max_bytes=MAX_IMAGE_BYTES,
            deadline_seconds=IMAGE_FETCH_DEADLINE_SECONDS,
        )
        return persist_image_bytes(
            resource.content,
            content_type=resource.content_type,
            source_url=resource.url,
            media_root=media_root,
        )

    return _persist


def _make_unique_locator(
    raw_block_id: str,
    occurrence_path: str,
    used_locators: set[str],
) -> str:
    base = raw_block_id.replace("-", "").strip().lower() or "block"
    if base not in used_locators and len(base) <= MAX_EXTERNAL_ID_LENGTH:
        used_locators.add(base)
        return base

    path_hash = hashlib.sha256(occurrence_path.encode("utf-8")).hexdigest()[:12]
    candidate = f"{base[: MAX_EXTERNAL_ID_LENGTH - 13]}:{path_hash}"
    counter = 1
    while candidate in used_locators:
        suffix = f":{path_hash}:{counter}"
        candidate = f"{base[: MAX_EXTERNAL_ID_LENGTH - len(suffix)]}{suffix}"
        counter += 1
    used_locators.add(candidate)
    return candidate


def _render_table(table_block: dict[str, Any]) -> tuple[str, str]:
    rows: list[list[str]] = []
    for child in table_block.get("_children", []):
        if child.get("type") != "table_row":
            continue
        cells = (child.get("table_row") or {}).get("cells") or []
        rows.append([render_rich_text(cell).replace("\n", " ") for cell in cells])
    if not any(any(row) for row in rows):
        return "", ""

    # 인용용 청크에는 Markdown 구분선과 이스케이프 문자를 넣지 않는다.
    plain = "\n".join(" | ".join(row) for row in rows)
    width = len(rows[0])
    if not (table_block.get("table") or {}).get("has_column_header"):
        rows.insert(0, [""] * width)
    rows.insert(1, ["---"] * width)
    markdown = "\n".join(
        "| " + " | ".join(cell.replace("|", r"\|") for cell in row) + " |" for row in rows
    )
    return markdown, plain


def _render_property_value(prop: Any) -> str:
    if not isinstance(prop, dict):
        return ""
    ptype = prop.get("type")
    val = prop.get(ptype)
    text = ""
    if ptype in ("title", "rich_text"):
        text = render_rich_text(val, preserve_links=False)
    elif ptype == "number":
        text = "" if val is None else str(val)
    elif ptype in ("select", "status", "created_by", "last_edited_by"):
        text = str(val.get("name") or "") if isinstance(val, dict) else ""
    elif ptype in ("multi_select", "people", "files"):
        if isinstance(val, list):
            text = ", ".join(
                str(x.get("name") or "").strip()
                for x in val
                if isinstance(x, dict) and str(x.get("name") or "").strip()
            )
    elif ptype == "date":
        if isinstance(val, dict):
            start = str(val.get("start") or "")
            end = str(val.get("end") or "")
            text = f"{start} ~ {end}" if start and end else start
    elif ptype == "checkbox":
        text = "" if val is None else ("true" if val else "false")
    elif ptype in ("url", "email", "phone_number", "created_time", "last_edited_time"):
        text = str(val).strip() if val else ""
    elif ptype == "unique_id":
        if isinstance(val, dict) and val.get("number") is not None:
            prefix = str(val.get("prefix") or "")
            text = f"{prefix}-{val['number']}" if prefix else str(val["number"])
    elif ptype == "formula":
        if isinstance(val, dict):
            ftype = val.get("type")
            if ftype == "string":
                text = str(val.get("string") or "")
            elif ftype == "boolean":
                text = "" if val.get("boolean") is None else ("true" if val["boolean"] else "false")
            elif ftype:
                text = _render_property_value({"type": ftype, ftype: val.get(ftype)})
    elif ptype == "rollup" and isinstance(val, dict):
        rtype = val.get("type")
        if rtype == "array" and isinstance(val.get("array"), list):
            items = [_render_property_value(item) for item in val["array"]]
            text = ", ".join(item for item in items if item)
        elif rtype:
            text = _render_property_value({"type": rtype, rtype: val.get(rtype)})
    return normalize_newlines(text).replace("\n", " ").strip()


def _render_database_table(db_block: dict[str, Any]) -> tuple[str, str]:
    rows = db_block.get("_row_pages") or []
    if not rows:
        return "", ""

    title_cols: list[str] = []
    other_cols: list[str] = []
    seen_cols: set[str] = set()
    for row in rows:
        props = row.get("properties") or {}
        for col, prop in props.items():
            if col in seen_cols:
                continue
            seen_cols.add(col)
            if isinstance(prop, dict) and prop.get("type") == "title":
                title_cols.append(col)
            else:
                other_cols.append(col)
    columns = [*title_cols, *other_cols]
    if not columns:
        return "", ""

    matrix = [
        [_render_property_value((row.get("properties") or {}).get(col)) for col in columns]
        for row in rows
    ]
    kept_indices = [idx for idx in range(len(columns)) if any(r[idx] for r in matrix)]
    if not kept_indices:
        return "", ""

    headers = [columns[idx] for idx in kept_indices]
    data_rows = [[r[idx] for idx in kept_indices] for r in matrix]
    data_rows = [r for r in data_rows if any(r)]
    if not data_rows:
        return "", ""

    db_title = str((db_block.get("child_database") or {}).get("title") or "").strip()
    plain_lines = [" | ".join(headers), *(" | ".join(r) for r in data_rows)]
    if db_title:
        plain_lines.insert(0, db_title)
    plain = "\n".join(plain_lines)

    table_rows = [headers, ["---"] * len(headers), *data_rows]
    md_table = "\n".join(
        "| " + " | ".join(cell.replace("|", r"\|") for cell in row) + " |" for row in table_rows
    )
    markdown = f"### {db_title}\n\n{md_table}" if db_title else md_table
    return markdown, plain


def compile_notion_blocks(
    blocks: list[dict[str, Any]],
    *,
    title: str = "",
    last_edited_time: str | None = None,
    image_persister: ImagePersister | None = None,
) -> CompiledNotionContent:
    """재귀 조회된 Notion 블록 트리를 순서 유지 Markdown·ChunkDraft·허용 메타데이터로 변환한다."""
    persist_fn = image_persister or _default_image_persister()

    md_parts: list[str] = []
    chunks: list[ChunkDraft] = []
    used_locators: set[str] = set()
    block_types: Counter[str] = Counter()
    child_page_ids: list[str] = []
    local_images: list[str] = []
    has_external_images = False
    first_paragraph = None
    block_count = 0

    def _add_chunk(block_id: str, occurrence_path: str, text: str) -> None:
        clean = normalize_newlines(text).strip()
        if not clean:
            return
        locator = _make_unique_locator(block_id, occurrence_path, used_locators)
        chunks.append(ChunkDraft(locator=locator, body_text=clean, ordinal=len(chunks) + 1))

    def _walk(
        siblings: list[dict[str, Any]],
        *,
        path_prefix: str,
        list_depth: int,
    ) -> list[str]:
        nonlocal block_count, has_external_images, first_paragraph
        rendered_sections: list[str] = []
        numbered_index = 0

        for idx, block in enumerate(siblings):
            b_type = str(block.get("type") or "unsupported")
            b_id = str(block.get("id") or f"idx-{idx}")
            occ_path = f"{path_prefix}/{idx}:{b_id}"
            payload = block.get(b_type) if isinstance(block.get(b_type), dict) else {}
            children: list[dict[str, Any]] = block.get("_children") or []

            block_count += 1
            block_types[b_type] += 1

            if b_type != "numbered_list_item":
                numbered_index = 0

            if b_type == "child_page":
                child_page_ids.append(UUID(b_id).hex)
                continue
            if b_type == "child_database":
                # 속성 표는 부모 페이지 본문·청크로 포함하고, 본문·하위 페이지가 있는 행은
                # 별도 원문으로 수집한다.
                db_md, db_plain = _render_database_table(block)
                if db_md:
                    rendered_sections.append(db_md)
                    _add_chunk(b_id, occ_path, db_plain)
                child_page_ids.extend(UUID(row["id"]).hex for row in block.get("_row_pages", []))
                continue

            if b_type in ("heading_1", "heading_2", "heading_3"):
                level = int(b_type.rsplit("_", 1)[1])
                text = render_rich_text(payload.get("rich_text"), preserve_links=True)
                if text:
                    rendered_sections.append(f"{'#' * level} {text}")
                    _add_chunk(b_id, occ_path, text)
                if children:
                    rendered_sections.extend(
                        _walk(children, path_prefix=occ_path, list_depth=list_depth)
                    )
                continue

            if b_type == "paragraph":
                text = render_rich_text(payload.get("rich_text"), preserve_links=True)
                if text:
                    if first_paragraph is None and text.strip():
                        first_paragraph = len(chunks) + 1
                    rendered_sections.append(text)
                    _add_chunk(b_id, occ_path, text)
                if children:
                    rendered_sections.extend(
                        _walk(children, path_prefix=occ_path, list_depth=list_depth)
                    )
                continue

            if b_type == "bulleted_list_item":
                text = render_rich_text(payload.get("rich_text"), preserve_links=True)
                indent = "  " * list_depth
                if text:
                    rendered_sections.append(f"{indent}- {text}")
                    _add_chunk(b_id, occ_path, text)
                if children:
                    rendered_sections.extend(
                        _walk(children, path_prefix=occ_path, list_depth=list_depth + 1)
                    )
                continue

            if b_type == "numbered_list_item":
                numbered_index += 1
                text = render_rich_text(payload.get("rich_text"), preserve_links=True)
                indent = "  " * list_depth
                if text:
                    rendered_sections.append(f"{indent}{numbered_index}. {text}")
                    _add_chunk(b_id, occ_path, text)
                if children:
                    rendered_sections.extend(
                        _walk(children, path_prefix=occ_path, list_depth=list_depth + 1)
                    )
                continue

            if b_type == "code":
                code_text = render_rich_text(
                    payload.get("rich_text"),
                    preserve_links=False,
                    preserve_whitespace=True,
                )
                language = str(payload.get("language") or "").strip()
                if language == "plain text":
                    language = ""
                if code_text:
                    rendered_sections.append(f"```{language}\n{code_text}\n```")
                    _add_chunk(b_id, occ_path, code_text)
                continue

            if b_type == "toggle":
                summary = render_rich_text(payload.get("rich_text"), preserve_links=True)
                if summary:
                    _add_chunk(b_id, occ_path, summary)
                child_parts = (
                    _walk(children, path_prefix=occ_path, list_depth=list_depth) if children else []
                )
                if summary or child_parts:
                    inner = "\n\n".join(child_parts)
                    if inner:
                        rendered_sections.append(
                            f"<details>\n<summary>{summary}</summary>\n\n{inner}\n\n</details>"
                        )
                    else:
                        rendered_sections.append(
                            f"<details>\n<summary>{summary}</summary>\n</details>"
                        )
                continue

            if b_type == "image":
                image_url = _extract_image_url(payload)
                if not image_url:
                    raise SourceFetchError("Notion 이미지 블록에 유효한 URL이 없습니다.")
                if payload.get("type") == "external":
                    has_external_images = True
                caption = render_rich_text(payload.get("caption"), preserve_links=False)
                public_url, relative_path = persist_fn(image_url)
                if relative_path not in local_images:
                    local_images.append(relative_path)
                md_img = f"![{caption}]({public_url})"
                rendered_sections.append(md_img)
                _add_chunk(b_id, occ_path, caption or md_img)
                continue

            if b_type == "table":
                table_md, table_plain = _render_table(block)
                # table_row 자식 블록 타입 통계도 함께 집계
                for child in children:
                    block_count += 1
                    block_types[str(child.get("type") or "table_row")] += 1
                if table_md:
                    rendered_sections.append(table_md)
                    _add_chunk(b_id, occ_path, table_plain)
                continue

            if b_type == "synced_block":
                if children:
                    rendered_sections.extend(
                        _walk(children, path_prefix=occ_path, list_depth=list_depth)
                    )
                continue

            if b_type == "divider":
                rendered_sections.append("---")
                continue

            # 특수 블록 평문 폴백: callout, heading_4, quote, to_do, 기타 블록
            fallback_text = render_rich_text(payload.get("rich_text"), preserve_links=True)
            if fallback_text:
                rendered_sections.append(fallback_text)
                _add_chunk(b_id, occ_path, fallback_text)
            if children:
                rendered_sections.extend(
                    _walk(children, path_prefix=occ_path, list_depth=list_depth)
                )

        return rendered_sections

    if title.strip():
        md_parts.append(f"# {title.strip()}")

    body_sections = _walk(blocks, path_prefix="root", list_depth=0)
    md_parts.extend(body_sections)
    body_md = normalize_newlines("\n\n".join(part for part in md_parts if part))

    metadata: dict[str, Any] = {
        "block_count": block_count,
        "block_types": dict(sorted(block_types.items())),
        "local_images": local_images,
    }
    metadata["first_paragraph_ordinal"] = first_paragraph
    if child_page_ids:
        metadata["child_page_ids"] = child_page_ids
    if local_images:
        metadata["has_external_images"] = has_external_images
    if last_edited_time:
        metadata["last_edited_time"] = last_edited_time

    return CompiledNotionContent(
        body_md=body_md,
        chunks=tuple(chunks),
        metadata_json=metadata,
    )


def build_notion_ingest_draft(
    *,
    notion_token: str,
    page_meta: NotionPageMeta,
    notion_client: httpx.Client | None = None,
    image_persister: ImagePersister | None = None,
    known_locators: Collection[str] = (),
) -> SourceIngestDraft:
    """preflight가 완료된 Notion 페이지의 블록을 재귀 수집해 저장 초안으로 컴파일한다."""
    blocks = fetch_notion_blocks_recursive(
        notion_token=notion_token,
        root_block_id=page_meta.canonical_page_id,
        client=notion_client,
        root_is_database=page_meta.is_database,
        known_locators=known_locators,
    )
    compiled = compile_notion_blocks(
        blocks,
        title=page_meta.title,
        last_edited_time=page_meta.last_edited_time,
        image_persister=image_persister,
    )
    content_hash = compute_content_hash(compiled.body_md)
    return SourceIngestDraft(
        source_type=SourceDocument.SourceType.NOTION,
        external_id=page_meta.external_id,
        title=page_meta.title,
        original_url=page_meta.original_url,
        body_md=compiled.body_md,
        content_hash=content_hash,
        chunks=compiled.chunks,
        metadata_json=compiled.metadata_json,
    )
