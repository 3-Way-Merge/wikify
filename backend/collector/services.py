"""collector 앱 수집 오케스트레이션 서비스 계층."""

from __future__ import annotations

import logging
import math
import os
import time
from collections import deque
from collections.abc import Collection
from datetime import timedelta
from uuid import UUID

import httpx
from django.conf import settings
from django.core import signing
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from collector.exceptions import (
    DuplicateSourceError,
    DuplicateTopicError,
    InvalidSourceInputError,
    NotionAuthError,
    NotionPageAccessError,
    NotionUpstreamError,
    SourceArchivedError,
    SourceDeleteBlockedError,
    SourceFetchError,
)
from collector.ingest.extractors import (
    extract_pdf_source,
    extract_text_source,
    extract_url_source,
)
from collector.ingest.local_folder import allowed_folders, collect_local_folder, get_folder
from collector.ingest.normalization import compute_job_input_hash, parse_notion_page_id
from collector.ingest.notion import (
    MAX_TOTAL_BLOCKS,
    NotionTimeBudgetError,
    build_notion_ingest_draft,
    notion_slot_delay,
    preflight_notion_page,
    read_notion_children,
)
from collector.ingest.research import create_research_draft
from collector.ingest.storage import (
    build_collect_result_summary,
    find_duplicate_document,
    save_source_version,
)
from collector.ingest.types import NotionPageMeta, SaveSourceResult, SourceIngestDraft
from collector.models import SourceChunk, SourceDocument, SourceVersion, Topic
from wiki import credentials
from wiki.compaction import (
    linked_source_chunks,
    recompact_without_archived_sources,
    remove_orphan_pages,
)
from wiki.jobs import SOURCE_LOCK, WIKI_WRITE_JOB_TYPES, has_active_job, start_job, start_job_once
from wiki.locks import advisory_xact_lock
from wiki.models import Job, WikiCitation, WikiPage
from wiki.review.services import delete_proposals_citing, reject_proposals_citing
from wiki.versions import current_version

logger = logging.getLogger(__name__)

MAX_NOTION_PAGE_DEPTH = 3
# 미리보기 요청 하나의 시간 예산. 다 쓰면 찾은 목록과 next_cursor를 돌려주고 화면이 곧바로 이어
# 요청한다. 짧을수록 목록이 자주 늘고, 사용자가 중간에 수집을 눌러도 남은 미리보기 요청이 공용
# 제한기를 오래 나눠 쓰지 않는다. 늘린다고 찾는 양이 늘지는 않는다(걸음은 Notion API 1회).
PREVIEW_DEADLINE_SECONDS = 20.0
# 남은 시간이 이 이하면 다음 걸음을 시작하지 않는다. 시작해도 응답 제한 시간이 짧아 버려지기 쉽다.
PREVIEW_SOFT_MARGIN_SECONDS = 2.0
# 첫 요청은 이 깊이의 페이지까지만 찾고 바로 돌려준다. 큰 트리에서도 몇 초 안에 고를 수 있다.
PREVIEW_FIRST_DEPTH = 1
PREVIEW_CURSOR_SALT = "collector.notion-preview"
PREVIEW_CURSOR_INVALID = (
    "하위 페이지 이어 불러오기 정보가 올바르지 않습니다. 하위 페이지를 처음부터 다시 확인하세요."
)


def _edit_minute_passed(page: NotionPageMeta) -> bool:
    # Notion의 last_edited_time은 분 단위라, 그 분이 끝나기 전에 읽은 본문은 또 바뀔 수 있다.
    edited = parse_datetime(page.last_edited_time or "")
    if edited is None or timezone.is_naive(edited):
        return False
    return timezone.now() >= edited.replace(second=0, microsecond=0) + timedelta(minutes=1)


def _unchanged_notion_version(page: NotionPageMeta) -> SourceVersion | None:
    latest = (
        SourceVersion.objects.filter(
            document__source_type=SourceDocument.SourceType.NOTION,
            document__external_id=page.external_id,
            # 삭제한 원문은 결과에 싣지 않도록 저장 단계(SourceArchivedError)까지 보낸다
            document__archived_at__isnull=True,
        )
        .select_related("document")
        .order_by("-version_no")
        .first()
    )
    meta = (latest.metadata_json if latest else None) or {}
    # 수집 당시 그 버전에 남긴 기록만 믿는다. 본문이 같아 새 버전이 없으면 다시 읽는다.
    if (
        page.last_edited_time
        and meta.get("last_edited_time") == page.last_edited_time
        and meta.get("skip_until_edited") is True
        # 분리 수집 도입 전에 하위 본문까지 합쳐 저장한 버전은 다시 읽는다.
        and not meta.get("block_types", {}).get("child_page")
        # DB 행 수집 도입 전에 행을 건너뛴 채 저장한 버전도 다시 읽는다.
        and not meta.get("block_types", {}).get("child_database")
    ):
        return latest
    return None


def _read_notion_page(
    token: str, page: NotionPageMeta, client: httpx.Client, known_locators: Collection[str] = ()
) -> tuple[SourceIngestDraft, list[str]]:
    """본문을 읽어 (저장 초안, 하위 페이지 ID)를 돌려준다. 다음에 건너뛸 수 있는지도 기록한다."""
    settled = _edit_minute_passed(page)
    draft = build_notion_ingest_draft(
        notion_token=token, page_meta=page, notion_client=client, known_locators=known_locators
    )
    meta = draft.metadata_json
    child_ids = meta.pop("child_page_ids", [])
    # 하위 목록·동기화 원본·외부 이미지는 페이지 수정 시각과 무관하게 바뀐다.
    meta["skip_until_edited"] = (
        settled
        and not child_ids
        and not meta.get("block_types", {}).get("synced_block")
        and not meta.get("has_external_images")
    )
    return draft, child_ids


def _load_preview_frontier(cursor: str, root_id: str) -> list[dict]:
    """서버가 서명한 이어 불러오기 값에서 아직 읽지 않은 컨테이너 목록을 꺼낸다.

    서명은 서버만 만들 수 있어 깊이·경로·읽을 블록을 클라이언트가 바꿀 수 없다.
    """
    try:
        state = signing.loads(cursor, salt=PREVIEW_CURSOR_SALT)
    except signing.BadSignature as exc:
        raise InvalidSourceInputError(PREVIEW_CURSOR_INVALID) from exc
    # 다른 루트로 만든 값을 섞어 쓰지 못하게 한다
    if state.get("root") != root_id:
        raise InvalidSourceInputError(PREVIEW_CURSOR_INVALID)
    return state["frontier"]


def preview_notion(
    *, notion_token: str, page_url: str, cursor: str | None = None
) -> dict[str, object]:
    """루트 아래 하위 페이지(깊이 0~3) 메타데이터만 찾는다. DB 쓰기·Job·이미지 다운로드는 없다.

    한 걸음은 Notion API 1회(컨테이너 결과 한 쪽)다. 첫 요청은 루트와 바로 아래 페이지(깊이 1)까지만
    찾아 곧바로 고를 수 있게 돌려준다. 남은 일은 아직 읽지 않은 컨테이너와 그 cursor를 서명한
    `next_cursor`로 돌려주고, 클라이언트가 그 값을 `cursor`로 다시 보내면 이어 찾는다. 서버에 남기는
    상태는 없고, 끝나지 않은 걸음은 다음 요청이 처음부터 다시 읽으므로 건너뛰는 컨테이너가 없다.
    시간 예산·요청 한도·응답 지연으로 멈추면 오류 대신 찾은 목록과 `stop_reason`을 돌려준다. 루트
    확인 실패와 그 밖의 Notion 오류(인증·권한·5xx·연결)는 그대로 오류다(docs/SPEC.md §2).
    """
    deadline = time.monotonic() + PREVIEW_DEADLINE_SECONDS

    def left() -> float:
        return deadline - time.monotonic()

    pages: list[dict] = []
    with httpx.Client(follow_redirects=False) as client:
        if cursor is None:
            # 앞선 429 대기로 제한기가 밀려 있으면 예산 안에서 기다린다. 그래도 못 하면 오류다
            root = preflight_notion_page(
                notion_token=notion_token,
                page_url=page_url,
                client=client,
                deadline_seconds=PREVIEW_DEADLINE_SECONDS - PREVIEW_SOFT_MARGIN_SECONDS,
                allow_database=True,
            )
            root_id = root.external_id
            pages.append(
                {
                    "page_id": root_id,
                    "parent_id": None,
                    "title": root.title,
                    "path": [root.title],
                    "depth": 0,
                    "last_edited_time": root.last_edited_time,
                }
            )
            frontier = [
                {
                    "page_id": root_id,
                    "path": [root.title],
                    "depth": 0,
                    "kind": "database" if root.is_database else "blocks",
                    "block_id": root.canonical_page_id,
                    "cursor": None,
                }
            ]
        else:
            # 이어 찾기는 루트를 다시 확인하지 않는다. 토큰이 틀렸거나 권한이 사라졌으면 첫
            # 걸음이 같은 인증·권한 오류를 낸다
            root_id = parse_notion_page_id(page_url)[0]
            frontier = _load_preview_frontier(cursor, root_id)
        queue = deque(frontier)
        seen = {root_id}
        # 이번 요청에서 큐에 넣은 컨테이너. 같은 동기화 원본을 두 번 읽거나 순환하지 않게 한다
        queued = {item["block_id"] for item in queue}
        skipped_database_ids = []
        moved = False  # 이번 요청이 컨테이너를 하나라도 끝냈는지
        stop_reason = None
        while queue and left() > PREVIEW_SOFT_MARGIN_SECONDS:
            item = queue[0]
            # 첫 요청은 루트 안(토글·DB·다음 쪽 포함)만 읽고 깊이 1 목록을 바로 돌려준다
            if cursor is None and item["depth"] >= PREVIEW_FIRST_DEPTH:
                break
            try:
                found, containers, next_cursor = read_notion_children(
                    notion_token=notion_token,
                    kind=item["kind"],
                    block_id=item["block_id"],
                    cursor=item["cursor"],
                    deadline=deadline,
                    client=client,
                )
            except NotionTimeBudgetError as exc:
                if exc.reason == "rate_limited":
                    stop_reason = exc.reason
                else:
                    # 늦은 컨테이너는 뒤로 보내 다음 요청이 다른 가지를 먼저 찾는다. 하나도 끝내지
                    # 못한 요청이면 이유를 알리고 멈춰 끝없이 이어 요청하지 않게 한다
                    queue.rotate(-1)
                    stop_reason = None if moved else "timeout"
                break
            except (NotionPageAccessError, InvalidSourceInputError):
                # 지워졌거나 연결이 끊긴 하위 페이지·블록(403·404)과 API가 읽어 주지 않는 블록(400,
                # AI 블록·링크된 DB 뷰 등)은 건너뛴다. 루트 자체와 읽던 DB의 다음 쪽 거절은 오류다
                if UUID(item["block_id"]).hex == root_id or (
                    item["kind"] == "database" and item["cursor"]
                ):
                    raise
                if item["kind"] == "database":
                    skipped_database_ids.append(item["block_id"])
                queue.popleft()
                moved = True
                continue
            queue.popleft()
            moved = True
            owner = {"page_id": item["page_id"], "path": item["path"], "depth": item["depth"]}
            same_page = [
                {**owner, "kind": kind, "block_id": block_id, "cursor": None}
                for kind, block_id in containers
                if block_id not in queued
            ]
            queued.update(entry["block_id"] for entry in same_page)
            if next_cursor:
                same_page.append({**item, "cursor": next_cursor})
            # 같은 페이지 안(토글·DB·다음 쪽)은 문서 순서대로 먼저 읽고, 하위 페이지는 뒤에 둔다
            queue.extendleft(reversed(same_page))
            for entry in found:
                page_id = UUID(entry["id"]).hex
                if page_id in seen:
                    continue
                seen.add(page_id)
                page = {
                    "page_id": page_id,
                    "parent_id": item["page_id"],
                    "title": entry["title"],
                    "path": [*item["path"], entry["title"]],
                    "depth": item["depth"] + 1,
                    "last_edited_time": entry["last_edited_time"],
                }
                pages.append(page)
                # 깊이 3 페이지는 하위를 읽지 않는다
                if page["depth"] < MAX_NOTION_PAGE_DEPTH:
                    queue.append(
                        {
                            "page_id": page_id,
                            "path": page["path"],
                            "depth": page["depth"],
                            "kind": "blocks",
                            "block_id": entry["id"],
                            "cursor": None,
                        }
                    )
    next_cursor = (
        signing.dumps(
            {"root": root_id, "frontier": list(queue)},
            salt=PREVIEW_CURSOR_SALT,
            compress=True,
        )
        if queue
        else None
    )
    existing = dict(
        SourceDocument.objects.filter(source_type="notion", external_id__in=seen).values_list(
            "external_id", "archived_at"
        )
    )
    visible = [page for page in pages if existing.get(page["page_id"]) is None]
    for page in visible:
        page["already_collected"] = page["page_id"] in existing
    return {
        "pages": visible,
        "limit_reached": next_cursor is not None,
        "next_cursor": next_cursor,
        "stop_reason": stop_reason,
        # 거절돼 행이 목록에 없는 하위 DB. 동기화 블록 안의 DB는 응답마다 다시 올 수 있어 id로 준다
        "skipped_database_ids": skipped_database_ids,
        # 요청 한도로 멈췄을 때 공용 제한기가 다시 열릴 때까지 남은 초. 그 전에 이어 요청하면
        # Notion을 부르지 않고 같은 자리에서 다시 멈춘다
        "retry_after": (
            max(1, math.ceil(notion_slot_delay())) if stop_reason == "rate_limited" else None
        ),
    }


def start_notion_collect(
    *, notion_token: str, page_url: str, selected_page_ids: list[str] | None = None
) -> Job:
    """Notion preflight 검증 후 비동기 블록 수집·저장 Job을 시작한다."""
    page_meta = preflight_notion_page(
        notion_token=notion_token, page_url=page_url, allow_database=True
    )
    # 자격 정보(notion_token)는 input_hash 재료로 절대 사용하지 않는다
    input_hash = compute_job_input_hash(
        SourceDocument.SourceType.NOTION,
        page_meta.external_id,
        page_meta.last_edited_time or "",
        "tree" if selected_page_ids is None else ",".join(sorted(selected_page_ids)),
    )

    def _collect() -> dict[str, object]:
        recursive = selected_page_ids is None
        queue = deque([(page_meta.external_id, 0)])
        skipped = []
        if not recursive:
            hidden = set(
                SourceDocument.objects.filter(
                    source_type="notion",
                    external_id__in=selected_page_ids,
                    archived_at__isnull=False,
                ).values_list("external_id", flat=True)
            )
            skipped = [i for i in selected_page_ids if i in hidden]
            queue = deque((i, 0) for i in selected_page_ids if i not in hidden)
        visited = {page_meta.external_id}
        results = []
        failed: list[str] = []
        first_error: Exception | None = None
        with httpx.Client(follow_redirects=False) as client:
            while queue:
                page_id, depth = queue.popleft()
                try:
                    page = page_meta
                    if page_id != page_meta.external_id:
                        page = preflight_notion_page(
                            notion_token=notion_token,
                            page_url=f"https://www.notion.so/{page_id}",
                            client=client,
                            deadline_seconds=90.0,
                        )
                    latest = _unchanged_notion_version(page)
                    if latest:
                        results.append(
                            SaveSourceResult(latest.document, latest, created_version=False)
                        )
                        continue

                    draft, child_ids = _read_notion_page(notion_token, page, client)
                except NotionPageAccessError:
                    if recursive and depth == 0:
                        raise
                    skipped.append(page_id)
                    continue
                except (NotionUpstreamError, SourceFetchError, InvalidSourceInputError) as exc:
                    reason = getattr(exc, "reason", type(exc).__name__)
                    # 한 페이지가 느리거나(제한 시간·한도·응답 지연) Notion·이미지 쪽이 실패해도
                    # 이미 저장한 페이지는 그대로 두고 나머지를 계속 수집한다. 인증 오류(401)는
                    # 모든 페이지가 같으므로 Job 전체를 실패시킨다
                    if recursive and depth == 0:
                        raise
                    logger.warning("Notion 페이지 수집 실패 page=%s reason=%s", page_id, reason)
                    failed.append(page_id)
                    first_error = first_error or exc
                    continue

                if not recursive and not draft.chunks:
                    skipped.append(page_id)
                    continue
                if not draft.chunks and not child_ids:
                    if depth == 0:
                        raise InvalidSourceInputError(
                            "Notion 페이지에 수집할 본문 블록이 없습니다."
                        )
                    # 본문도 하위 페이지도 없는 페이지(속성만 있는 단순 DB 행)는
                    # 원문으로 만들지 않는다.
                    continue

                try:
                    results.append(save_source_version(draft))
                except SourceArchivedError:
                    # 삭제한 페이지는 되살리지 않는다. 하위 페이지는 별도 원문이라 계속 탐색한다
                    if not recursive:
                        skipped.append(page_id)
                        continue
                    if depth == 0 and not child_ids:
                        raise

                if recursive and depth < MAX_NOTION_PAGE_DEPTH:
                    for child_id in child_ids:
                        if child_id not in visited:
                            visited.add(child_id)
                            queue.append((child_id, depth + 1))

        if first_error is not None and not results:
            # 하나도 못 가져왔으면 부분 성공이 아니라 실패다
            raise first_error
        summary = build_collect_result_summary(results)
        # 재귀 수집이면 이 페이지 아래의 하위 페이지도 찾지 못했다
        summary["failed_page_ids"] = failed
        if not recursive:
            summary["skipped_page_ids"] = skipped
            summary["pages"] = [
                {
                    "page_id": r.document.external_id,
                    "source_document_id": str(r.document.pk),
                    "source_version_id": str(r.version.pk),
                }
                for r in results
            ]
        return summary

    return start_job(Job.JobType.COLLECT, input_hash, _collect)


def start_upload_collect(
    *,
    source_type: str,
    title: str | None = None,
    url: str | None = None,
    text: str | None = None,
    pdf_bytes: bytes | None = None,
) -> Job:
    """단건 URL·PDF·텍스트를 제한 추출·중복 precheck한 뒤 비동기 저장 Job을 시작한다."""
    if source_type == SourceDocument.SourceType.URL:
        if not url:
            raise InvalidSourceInputError("url 입력이 필요합니다.")
        draft = extract_url_source(url=url, title=title)
    elif source_type == SourceDocument.SourceType.TEXT:
        if not title or not text:
            raise InvalidSourceInputError("title과 text 입력이 필요합니다.")
        draft = extract_text_source(title=title, text=text)
    elif source_type == SourceDocument.SourceType.PDF:
        if not title or pdf_bytes is None:
            raise InvalidSourceInputError("title과 file 입력이 필요합니다.")
        draft = extract_pdf_source(title=title, pdf_bytes=pdf_bytes)
    else:
        raise InvalidSourceInputError("지원하지 않는 source_type입니다.")

    if SourceDocument.objects.filter(
        source_type=draft.source_type, external_id=draft.external_id, archived_at__isnull=False
    ).exists():
        # 중복 안내(409 DUPLICATE_SOURCE)가 숨긴 문서를 화면 목록에 되돌리지 않게 먼저 막는다
        raise SourceArchivedError()

    duplicate = find_duplicate_document(
        draft.source_type,
        draft.external_id,
        draft.content_hash,
    )
    if duplicate is not None:
        raise DuplicateSourceError({"document_id": str(duplicate.id)})

    input_hash = compute_job_input_hash(
        draft.source_type,
        draft.external_id,
        draft.content_hash,
    )

    def _save() -> dict[str, object]:
        result = save_source_version(draft)
        return build_collect_result_summary([result])

    return start_job(Job.JobType.COLLECT, input_hash, _save)


def start_local_folder_collect(*, folder_id: str) -> Job:
    """허용 폴더 가져오기 Job을 시작한다. 같은 폴더의 Job이 대기·실행 중이면 그 Job을 돌려준다."""
    folder = get_folder(folder_id)
    input_hash = compute_job_input_hash(SourceDocument.SourceType.LOCAL_FILE, folder.id)
    return start_job_once(Job.JobType.COLLECT, input_hash, lambda: collect_local_folder(folder))


def start_research_draft(*, owner_id: str, topic: str, use_web_search: bool = True) -> Job:
    """주제를 조사해 원문용 Markdown 초안을 만드는 비동기 Job을 시작한다."""
    clean_topic = " ".join(topic.split()).strip()
    if not clean_topic:
        raise InvalidSourceInputError("정리할 주제를 입력해 주세요.")
    input_hash = compute_job_input_hash(
        "research_draft",
        owner_id,
        clean_topic,
        "web" if use_web_search else "llm",
        *credentials.chat_identity(),
        str(settings.USE_MOCK_LLM),
    )
    return start_job_once(
        Job.JobType.COLLECT,
        input_hash,
        lambda: create_research_draft(
            owner_id=owner_id, topic=clean_topic, use_web_search=use_web_search
        ),
    )


def compact_database() -> None:
    """완전 삭제 뒤 DB 파일에서 지운 행의 흔적을 없앤다(SQLite, 실측).

    VACUUM은 빈 페이지(이 기능 전에 지운 행 포함)를 버리고 파일을 새로 쓰고, TRUNCATE 체크포인트는
    WAL 프레임에 남은 사본을 비운다. 다른 연결이 읽고 있으면 busy=1이라 잠시 뒤 다시 한다.
    """
    if connection.vendor != "sqlite":
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute("VACUUM")
            for _ in range(10):
                if cursor.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0:
                    return
                time.sleep(0.1)
    except DatabaseError as exc:
        # 행 삭제는 이미 커밋됐다. 파일 정리 실패로 삭제 응답을 500으로 만들지 않는다
        logger.warning("Compacting database after source purge failed with %s", type(exc).__name__)
        return
    logger.warning("WAL checkpoint stayed busy after source purge")


def _row_ids(document: SourceDocument) -> tuple[set[str], set[str]]:
    """원문의 (청크 id, 버전 id). 제안의 `candidate_json`은 이 id로만 원문을 가리킨다."""
    chunks = SourceChunk.objects.filter(source_version__document=document)
    versions = SourceVersion.objects.filter(document=document)
    return (
        {str(pk) for pk in chunks.values_list("pk", flat=True)},
        {str(pk) for pk in versions.values_list("pk", flat=True)},
    )


def _drop_rows(document: SourceDocument, *, purge: bool) -> None:
    """인용이 하나도 없는 원문의 행(청크 → 버전 → 문서)을 지운다.

    그 원문에서 나온 제안은 닫는다. 완전 삭제면 거절된 제안에도 원문 문장이 남으므로 지운다.
    """
    (delete_proposals_citing if purge else reject_proposals_citing)(*_row_ids(document))
    SourceChunk.objects.filter(source_version__document=document).delete()
    SourceVersion.objects.filter(document=document).delete()
    document.delete()


def delete_source(document_id, orphans: str = "hide") -> tuple[str, Job | None, int]:
    """원문을 삭제한다. 돌려주는 값은 (`"deleted"`|`"archived"`, 재구성 Job|None, 고아 문서 수).

    위키가 한 번도 인용하지 않은 원문은 행을 지운다(토픽이 모은 글은 `purge`일 때만). 인용된 원문은
    과거 버전의 출처가 가리키고 있어(`WikiCitation` PROTECT) `archived_at`만 찍어 숨긴다. 현재
    버전이 이 원문을 인용하는 문서 중 남은 원문이 없는 문서(고아)는 `orphans`대로 숨기거나(`hide`)
    이력째 지우고(`purge`), 남은 원문이 있는 문서는 다시 구성하는 제안 Job을 시작한다. `purge`로
    인용이 모두 사라진 숨긴 원문(이 원문과, 고아의 이력이 인용하던 앞서 숨긴 원문)은 행도 지운다
    (docs/SPEC.md §4.4).
    """
    purge = orphans == "purge"
    with transaction.atomic():
        advisory_xact_lock(SOURCE_LOCK)
        document = get_object_or_404(
            SourceDocument.objects.select_for_update(), pk=document_id, archived_at__isnull=True
        )
        citations = WikiCitation.objects.filter(source_chunk__source_version__document=document)
        if has_active_job(WIKI_WRITE_JOB_TYPES):
            # 실행 중인 작업은 시작할 때 읽은 청크로 인용을 쓴다. 그 사이에 지우면 저장이 실패하고,
            # 숨기면 작업이 끝나며 숨긴 원문을 현재 버전에 다시 인용한다
            raise SourceDeleteBlockedError()
        if purge:
            transaction.on_commit(compact_database)
        # 토픽이 모은 글은 행을 지우면 다음 수집에서 다시 들어온다
        keep_row = not purge and document.source_type == SourceDocument.SourceType.TOPIC_AUTO
        if not citations.exists() and not keep_row:
            _drop_rows(document, purge=purge)
            return "deleted", None, 0

        reject_proposals_citing(*_row_ids(document))
        document.archived_at = timezone.now()
        document.save(update_fields=["archived_at"])
        pages = list(
            WikiPage.objects.filter(
                pk__in=citations.filter(
                    wiki_version__version_no=F("wiki_version__wiki_page__current_version_no")
                ).values("wiki_version__wiki_page_id")
            ).order_by("title", "id")
        )
        # 숨긴 원문은 linked_source_chunks에서 빠지므로, 남은 청크가 없으면 고아다
        orphan_ids = [str(p.pk) for p in pages if not linked_source_chunks(current_version(p))]
        page_ids = [str(p.pk) for p in pages if str(p.pk) not in orphan_ids]
        title = document.title
        held = set(
            WikiCitation.objects.filter(
                wiki_version__wiki_page_id__in=orphan_ids,
                source_chunk__source_version__document__archived_at__isnull=False,
            ).values_list("source_chunk__source_version__document_id", flat=True)
        )
        remove_orphan_pages(orphan_ids, orphans, title)
        if purge:
            for archived in SourceDocument.objects.filter(pk__in=held):
                cited = WikiCitation.objects.filter(source_chunk__source_version__document=archived)
                if not cited.exists():
                    _drop_rows(archived, purge=True)
            if not SourceDocument.objects.filter(pk=document.pk).exists():
                return "deleted", None, len(orphan_ids)
        if not page_ids:
            return "archived", None, len(orphan_ids)
        job = start_job(
            Job.JobType.COMPACT,
            compute_job_input_hash("source_delete", str(document.id)),
            lambda: recompact_without_archived_sources(page_ids, title),
        )
        return "archived", job, len(orphan_ids)


def _refresh_notion_pages(token: str) -> int:
    """이미 수집한 Notion 원문만 다시 읽어 새 버전 수를 돌려준다. 새 하위 페이지는 만들지 않는다.

    지웠거나 연결이 끊긴 페이지처럼 한 문서만의 실패는 건너뛴다. 토큰이 틀렸거나 요청 한도에
    막히면 남은 문서도 같으므로 멈춘다.
    """
    updated = 0
    documents = SourceDocument.objects.filter(
        source_type=SourceDocument.SourceType.NOTION, archived_at__isnull=True
    ).order_by("collected_at", "id")
    with httpx.Client(follow_redirects=False) as client:
        for document in documents:
            try:
                page = preflight_notion_page(
                    notion_token=token,
                    page_url=f"https://www.notion.so/{document.external_id}",
                    client=client,
                    deadline_seconds=90.0,
                    allow_database=True,
                )
                if _unchanged_notion_version(page):
                    continue
                # 지난 버전에 표가 있던 DB가 거절되면 표가 빠진 버전 대신 이 문서를 건너뛴다
                latest = SourceVersion.objects.filter(document=document).order_by("-version_no")[:1]
                chunks = SourceChunk.objects.filter(source_version__in=latest)
                known = set(chunks.values_list("locator", flat=True))
                draft, _ = _read_notion_page(token, page, client, known)
                # 본문을 모두 지운 페이지는 빈 버전을 만들지 않는다(선택 수집과 같다). 블록 상한에서
                # 잘린 본문도 저장하지 않는다. 잘린 문단만 인용한 위키 문서가 근거를 잃고 숨는다
                if draft.chunks and draft.metadata_json["block_count"] < MAX_TOTAL_BLOCKS:
                    updated += save_source_version(draft).created_version
            except Exception as exc:
                logger.warning(
                    "Notion refresh failed for %s with %s", document.id, type(exc).__name__
                )
                # 페이지 접근 오류(403·404)는 NotionAuthError의 하위 클래스라 401만 고른다
                if type(exc) is NotionAuthError or getattr(exc, "reason", "") == "rate_limited":
                    break
    return updated


def refresh_tracked_sources(*, include_urls: bool = True) -> dict[str, int]:
    """컴파일된 로컬 `.md`, URL, 토큰이 있으면 Notion 원문의 변경분을 새 `SourceVersion`으로 만든다.

    로컬 파일은 위키가 인용한 문서(사용자가 컴파일한 문서)만 다시 읽는다. 가져오기만 했거나
    한 번도 가져오지 않은 파일은 읽지 않는다. 개별 폴더·URL 실패는 경고 로그만 남기고 계속한다.
    절대 경로와 예외 문구는 로그에 싣지 않는다.
    """
    counts = {"local_updated": 0, "url_updated": 0, "notion_updated": 0}
    tracked = set(
        SourceDocument.objects.filter(
            source_type=SourceDocument.SourceType.LOCAL_FILE,
            archived_at__isnull=True,
            pk__in=WikiCitation.objects.values("source_chunk__source_version__document_id"),
        ).values_list("external_id", flat=True)
    )
    for folder in allowed_folders() if tracked else []:
        if not os.path.isdir(folder.root):
            logger.warning("Local folder %s is unavailable for refresh", folder.id)
            continue
        try:
            summary = collect_local_folder(folder, tracked)
        except Exception as exc:
            logger.warning(
                "Local folder refresh failed for %s with %s", folder.id, type(exc).__name__
            )
            continue
        counts["local_updated"] += int(summary.get("versions_created", 0))
    if not include_urls:
        return counts
    urls = (
        SourceDocument.objects.filter(
            source_type=SourceDocument.SourceType.URL, archived_at__isnull=True
        )
        .exclude(original_url__isnull=True)
        .exclude(original_url="")
        .order_by("collected_at", "id")
    )
    for document in urls:
        try:
            draft = extract_url_source(url=document.original_url, title=document.title)
            if SourceVersion.objects.filter(
                document=document, content_hash=draft.content_hash
            ).exists():
                continue
            save_source_version(draft)
        except Exception as exc:
            logger.warning("URL refresh failed for %s with %s", document.id, type(exc).__name__)
            continue
        counts["url_updated"] += 1
    if settings.NOTION_API_TOKEN:
        counts["notion_updated"] = _refresh_notion_pages(settings.NOTION_API_TOKEN)
    return counts


def create_topic(
    *, keyword: str, channel: str, exclude_rules: str | None = None, feed_url: str | None = None
) -> Topic:
    """관심 토픽을 등록한다. 같은 (keyword, channel)이 있으면 409를 낸다."""
    # 사전 조회만으로는 두 워커의 동시 등록을 못 막으므로 DB 유니크 제약 위반으로 판정한다
    try:
        with transaction.atomic():
            return Topic.objects.create(
                keyword=keyword, channel=channel, exclude_rules=exclude_rules, feed_url=feed_url
            )
    except IntegrityError as exc:
        raise DuplicateTopicError() from exc
