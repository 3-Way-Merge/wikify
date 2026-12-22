"""collector 앱 수집 오케스트레이션 서비스 계층."""

from __future__ import annotations

import logging
import os
import time
from collections import deque
from datetime import timedelta
from uuid import UUID

import httpx
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from collector.exceptions import (
    DuplicateSourceError,
    DuplicateTopicError,
    InvalidSourceInputError,
    NotionPageAccessError,
    NotionUpstreamError,
    SourceArchivedError,
    SourceDeleteBlockedError,
)
from collector.ingest.extractors import (
    extract_pdf_source,
    extract_text_source,
    extract_url_source,
)
from collector.ingest.local_folder import allowed_folders, collect_local_folder, get_folder
from collector.ingest.normalization import compute_job_input_hash
from collector.ingest.notion import (
    build_notion_ingest_draft,
    fetch_notion_blocks_recursive,
    preflight_notion_page,
)
from collector.ingest.storage import (
    build_collect_result_summary,
    find_duplicate_document,
    save_source_version,
)
from collector.ingest.types import NotionPageMeta, SaveSourceResult
from collector.models import SourceChunk, SourceDocument, SourceVersion, Topic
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


def _child_entries(blocks):
    for block in blocks:
        b_type = block.get("type")
        if b_type == "child_page":
            yield (
                UUID(block["id"]).hex,
                block["child_page"]["title"],
                block.get("last_edited_time"),
            )
        elif b_type == "child_database":
            for row in block.get("_row_pages", []):
                yield (
                    UUID(row["id"]).hex,
                    row["title"],
                    row.get("last_edited_time"),
                )
        else:
            yield from _child_entries(block.get("_children", []))


def preview_notion(*, notion_token: str, page_url: str):
    deadline = time.monotonic() + 60

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise NotionUpstreamError()
        return seconds

    with httpx.Client(follow_redirects=False) as client:
        root = preflight_notion_page(
            notion_token=notion_token,
            page_url=page_url,
            client=client,
            deadline_seconds=remaining(),
        )
        pages = [
            {
                "page_id": root.external_id,
                "title": root.title,
                "path": [root.title],
                "depth": 0,
                "last_edited_time": root.last_edited_time,
            }
        ]
        seen = {root.external_id}
        # 발견 순서대로 추가한 목록 자체가 BFS 큐다.
        for parent in pages:
            if parent["depth"] >= MAX_NOTION_PAGE_DEPTH:
                break
            blocks = fetch_notion_blocks_recursive(
                notion_token=notion_token,
                root_block_id=str(UUID(parent["page_id"])),
                deadline_seconds=remaining(),
                client=client,
            )
            for page_id, title, last_edited_time in _child_entries(blocks):
                if page_id in seen:
                    continue
                seen.add(page_id)
                pages.append(
                    {
                        "page_id": page_id,
                        "title": title,
                        "path": [*parent["path"], title],
                        "depth": parent["depth"] + 1,
                        "last_edited_time": last_edited_time,
                    }
                )
    existing = dict(
        SourceDocument.objects.filter(source_type="notion", external_id__in=seen).values_list(
            "external_id", "archived_at"
        )
    )
    visible = [page for page in pages if existing.get(page["page_id"]) is None]
    for page in visible:
        page["already_collected"] = page["page_id"] in existing
    remaining()
    return {"pages": visible, "limit_reached": False}


def start_notion_collect(
    *, notion_token: str, page_url: str, selected_page_ids: list[str] | None = None
) -> Job:
    """Notion preflight 검증 후 비동기 블록 수집·저장 Job을 시작한다."""
    page_meta = preflight_notion_page(notion_token=notion_token, page_url=page_url)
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
                            deadline_seconds=30.0,
                        )
                    latest = _unchanged_notion_version(page)
                    if latest:
                        results.append(
                            SaveSourceResult(latest.document, latest, created_version=False)
                        )
                        continue

                    settled = _edit_minute_passed(page)
                    draft = build_notion_ingest_draft(
                        notion_token=notion_token, page_meta=page, notion_client=client
                    )
                except NotionPageAccessError:
                    if recursive and depth == 0:
                        raise
                    skipped.append(page_id)
                    continue

                meta = draft.metadata_json
                child_ids = meta.pop("child_page_ids", [])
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

                # 하위 목록·동기화 원본·외부 이미지는 페이지 수정 시각과 무관하게 바뀐다.
                meta["skip_until_edited"] = (
                    settled
                    and not child_ids
                    and not meta.get("block_types", {}).get("synced_block")
                    and not meta.get("has_external_images")
                )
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

        summary = build_collect_result_summary(results)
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

    위키가 한 번도 인용하지 않은 원문은 행을 지운다. 인용된 원문은 과거 버전의 출처가 가리키고
    있어(`WikiCitation` PROTECT) `archived_at`만 찍어 숨긴다. 현재 버전이 이 원문을 인용하는 문서 중
    남은 원문이 없는 문서(고아)는 `orphans`대로 숨기거나(`hide`) 이력째 지우고(`purge`), 남은 원문이
    있는 문서는 다시 구성하는 제안 Job을 시작한다. `purge`로 인용이 모두 사라진 숨긴 원문(이 원문과,
    고아의 이력이 인용하던 앞서 숨긴 원문)은 행도 지운다 (docs/SPEC.md §4.4).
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
        if not citations.exists():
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


def refresh_tracked_sources(*, include_urls: bool = True) -> dict[str, int]:
    """컴파일된 로컬 `.md` 원문과 URL 원문의 변경분을 재수집해 새 `SourceVersion`을 만든다.

    로컬 파일은 위키가 인용한 문서(사용자가 컴파일한 문서)만 다시 읽는다. 가져오기만 했거나
    한 번도 가져오지 않은 파일은 읽지 않는다. 개별 폴더·URL 실패는 경고 로그만 남기고 계속한다.
    절대 경로와 예외 문구는 로그에 싣지 않는다.
    """
    counts = {"local_updated": 0, "url_updated": 0}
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
