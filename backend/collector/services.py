"""collector 앱 수집 오케스트레이션 서비스 계층."""

from __future__ import annotations

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from collector.exceptions import (
    DuplicateSourceError,
    DuplicateTopicError,
    InvalidSourceInputError,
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


def _unchanged_notion_version(page: NotionPageMeta, input_hash: str) -> SourceVersion | None:
    edited = parse_datetime(page.last_edited_time or "")
    if edited is None or timezone.is_naive(edited):
        return None
    # 같은 분에 여러 번 편집할 수 있다. 그 분이 끝난 뒤 시작한 수집만 신뢰한다.
    minute_end = edited.replace(second=0, microsecond=0) + timedelta(minutes=1)
    if timezone.now() < minute_end:
        return None

    latest = (
        SourceVersion.objects.filter(
            document__source_type=SourceDocument.SourceType.NOTION,
            document__external_id=page.external_id,
            document__title=page.title,
        )
        .select_related("document")
        .only("document__id", "metadata_json", "created_at")
        .order_by("-version_no")
        .first()
    )
    if latest is None:
        return None
    meta = latest.metadata_json or {}
    # 본문이 같으면 새 버전이 없어, 최신 버전의 블록 정보가 옛 수정 시각의 것일 수 있다.
    # shortcut: 같은 분에 본문이 그대로거나 옛 버전으로 되돌아가며 생긴 동기화 블록은 놓친다,
    # 수집 시점의 블록 종류를 버전에 남기게 되면 교체.
    if meta.get("last_edited_time") != page.last_edited_time:
        return None
    # 동기화 원본과 외부 이미지는 페이지 밖에서 바뀐다. 출처 구분이 없는 옛 이미지도 재확인한다.
    if meta.get("block_types", {}).get("synced_block"):
        return None
    if meta.get("local_images") and meta.get("has_external_images") is not False:
        return None

    # 같은 페이지·수정 시각의 성공 기록은 본문 해시가 같아 새 버전이 없을 때도 남는다.
    if Job.objects.filter(
        job_type=Job.JobType.COLLECT,
        input_hash=input_hash,
        status=Job.Status.SUCCEEDED,
        started_at__gte=minute_end,
        finished_at__gte=latest.created_at,
    ).exists():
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
        # 표를 평문으로 저장하던 수집의 성공 기록을 미변경 근거로 쓰지 않는다.
        "markdown-table",
    )

    def _collect() -> dict[str, object]:
        latest = _unchanged_notion_version(page_meta, input_hash)
        if latest:
            result = SaveSourceResult(latest.document, latest, created_version=False)
            return build_collect_result_summary([result])

        draft = build_notion_ingest_draft(
            notion_token=notion_token,
            page_meta=page_meta,
        )
        result = save_source_version(draft)
        return build_collect_result_summary([result])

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
