"""F02: Notion API·단건(URL/PDF/텍스트) 수집, 정규화, 불변 저장 패키지."""

from collector.ingest.extractors import (
    extract_pdf_source,
    extract_text_source,
    extract_url_source,
    split_paragraphs_to_chunks,
)
from collector.ingest.media import persist_image_bytes, resolve_media_root
from collector.ingest.normalization import (
    compute_content_hash,
    compute_job_input_hash,
    format_canonical_uuid,
    normalize_newlines,
    normalize_url,
    parse_notion_page_id,
)
from collector.ingest.notion import (
    build_notion_ingest_draft,
    compile_notion_blocks,
    fetch_notion_blocks_recursive,
    preflight_notion_page,
)
from collector.ingest.storage import (
    build_collect_result_summary,
    find_duplicate_document,
    save_source_version,
)
from collector.ingest.types import (
    ChunkDraft,
    CompiledNotionContent,
    NotionPageMeta,
    SaveSourceResult,
    SourceIngestDraft,
)

__all__ = [
    "ChunkDraft",
    "CompiledNotionContent",
    "NotionPageMeta",
    "SaveSourceResult",
    "SourceIngestDraft",
    "build_collect_result_summary",
    "build_notion_ingest_draft",
    "compile_notion_blocks",
    "compute_content_hash",
    "compute_job_input_hash",
    "extract_pdf_source",
    "extract_text_source",
    "extract_url_source",
    "fetch_notion_blocks_recursive",
    "find_duplicate_document",
    "format_canonical_uuid",
    "normalize_newlines",
    "normalize_url",
    "parse_notion_page_id",
    "persist_image_bytes",
    "preflight_notion_page",
    "resolve_media_root",
    "save_source_version",
    "split_paragraphs_to_chunks",
]
