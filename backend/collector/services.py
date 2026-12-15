"""collector 앱 수집 오케스트레이션 서비스 계층."""

from __future__ import annotations

from collections import deque
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from collector.exceptions import (
    DuplicateSourceError,
    DuplicateTopicError,
    InvalidSourceInputError,
    NotionPageAccessError,
)
from collector.ingest.extractors import (
    extract_pdf_source,
    extract_text_source,
    extract_url_source,
)
from collector.ingest.local_folder import collect_local_folder, get_folder
from collector.ingest.normalization import compute_job_input_hash
from collector.ingest.notion import build_notion_ingest_draft, preflight_notion_page
from collector.ingest.storage import (
    build_collect_result_summary,
    find_duplicate_document,
    save_source_version,
)
from collector.ingest.types import NotionPageMeta, SaveSourceResult
from collector.models import SourceDocument, SourceVersion, Topic
from wiki.jobs import start_job, start_job_once
from wiki.models import Job

MAX_NOTION_PAGES = 50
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
    ):
        return latest
    return None


def start_notion_collect(*, notion_token: str, page_url: str) -> Job:
    """Notion preflight 검증 후 비동기 블록 수집·저장 Job을 시작한다."""
    page_meta = preflight_notion_page(notion_token=notion_token, page_url=page_url)
    # 자격 정보(notion_token)는 input_hash 재료로 절대 사용하지 않는다
    input_hash = compute_job_input_hash(
        SourceDocument.SourceType.NOTION,
        page_meta.external_id,
        page_meta.last_edited_time or "",
    )

    def _collect() -> dict[str, object]:
        queue = deque([(page_meta.external_id, 0)])
        visited = {page_meta.external_id}
        results = []
        while queue:
            page_id, depth = queue.popleft()
            try:
                page = page_meta
                if depth:
                    page = preflight_notion_page(
                        notion_token=notion_token, page_url=f"https://www.notion.so/{page_id}"
                    )
                latest = _unchanged_notion_version(page)
                if latest:
                    results.append(SaveSourceResult(latest.document, latest, created_version=False))
                    continue

                settled = _edit_minute_passed(page)
                draft = build_notion_ingest_draft(notion_token=notion_token, page_meta=page)
            except NotionPageAccessError:
                if depth == 0:
                    raise
                continue

            meta = draft.metadata_json
            child_ids = meta.pop("child_page_ids", [])
            if depth == 0 and not draft.chunks and not child_ids:
                raise InvalidSourceInputError("Notion 페이지에 수집할 본문 블록이 없습니다.")

            # 하위 목록·동기화 원본·외부 이미지는 페이지 수정 시각과 무관하게 바뀐다.
            meta["skip_until_edited"] = (
                settled
                and not child_ids
                and not meta.get("block_types", {}).get("synced_block")
                and not meta.get("has_external_images")
            )
            results.append(save_source_version(draft))

            if depth < MAX_NOTION_PAGE_DEPTH:
                for child_id in child_ids:
                    if len(visited) >= MAX_NOTION_PAGES:
                        break
                    if child_id not in visited:
                        visited.add(child_id)
                        queue.append((child_id, depth + 1))

        return build_collect_result_summary(results)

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


def create_topic(*, keyword: str, channel: str, exclude_rules: str | None = None) -> Topic:
    """관심 토픽을 등록한다. 같은 (keyword, channel)이 있으면 409를 낸다."""
    # 사전 조회만으로는 두 워커의 동시 등록을 못 막으므로 DB 유니크 제약 위반으로 판정한다
    try:
        with transaction.atomic():
            return Topic.objects.create(
                keyword=keyword, channel=channel, exclude_rules=exclude_rules
            )
    except IntegrityError as exc:
        raise DuplicateTopicError() from exc
