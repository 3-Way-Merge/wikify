"""collector 앱 수집 오케스트레이션 서비스 계층."""

from __future__ import annotations

from collector.exceptions import DuplicateSourceError, InvalidSourceInputError
from collector.ingest.extractors import (
    extract_pdf_source,
    extract_text_source,
    extract_url_source,
)
from collector.ingest.normalization import compute_job_input_hash
from collector.ingest.notion import build_notion_ingest_draft, preflight_notion_page
from collector.ingest.storage import (
    build_collect_result_summary,
    find_duplicate_document,
    save_source_version,
)
from collector.models import SourceDocument
from wiki.jobs import start_job
from wiki.models import Job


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
