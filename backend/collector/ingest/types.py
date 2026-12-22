"""수집 파이프라인 내부 데이터 전송 객체(DTO)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from collector.models import SourceDocument, SourceVersion


@dataclass(frozen=True)
class ChunkDraft:
    locator: str
    body_text: str
    ordinal: int


@dataclass(frozen=True)
class SourceIngestDraft:
    source_type: str
    external_id: str
    title: str
    original_url: str | None
    body_md: str
    content_hash: str
    chunks: tuple[ChunkDraft, ...]
    metadata_json: dict[str, Any] | None = None


@dataclass(frozen=True)
class SaveSourceResult:
    document: SourceDocument
    version: SourceVersion
    created_version: bool


@dataclass(frozen=True)
class NotionPageMeta:
    external_id: str
    canonical_page_id: str
    title: str
    original_url: str
    last_edited_time: str | None = None
    # 풀페이지 데이터베이스 URL을 루트로 받은 경우 (`GET /v1/databases/{id}`로 확인)
    is_database: bool = False


@dataclass(frozen=True)
class CompiledNotionContent:
    body_md: str
    chunks: tuple[ChunkDraft, ...]
    metadata_json: dict[str, Any] = field(default_factory=dict)
