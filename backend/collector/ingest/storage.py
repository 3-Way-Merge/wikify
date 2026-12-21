"""불변 SourceVersion·SourceChunk 원자적 저장 및 content_hash 중복 판정 서비스."""

from __future__ import annotations

from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Max

from collector.exceptions import SourceArchivedError
from collector.ingest.types import SaveSourceResult, SourceIngestDraft
from collector.models import SourceChunk, SourceDocument, SourceVersion


def find_duplicate_document(
    source_type: str,
    external_id: str,
    content_hash: str,
) -> SourceDocument | None:
    """이미 커밋된 동일 (source_type, external_id, content_hash) 원문이 있으면 반환한다."""
    existing_version = (
        SourceVersion.objects.select_related("document")
        .filter(
            document__source_type=source_type,
            document__external_id=external_id,
            content_hash=content_hash,
        )
        .first()
    )
    return existing_version.document if existing_version is not None else None


def save_source_version(draft: SourceIngestDraft) -> SaveSourceResult:
    """SourceDocument 확보 후 행 잠금 아래 불변 SourceVersion과 SourceChunk를 INSERT한다.

    - 네트워크·이미지 다운로드 등 외부 I/O는 반드시 이 함수 호출 전에 끝내야 한다.
    - SourceVersion은 절대 UPDATE하지 않으며, 동일 (document, content_hash)가 이미
      존재하면 새 버전을 만들지 않고 created_version=False로 멱등 반환한다.
    - 삭제해 숨긴 문서(`archived_at`)에는 버전을 붙이지 않고 SourceArchivedError를 낸다.
    """
    with transaction.atomic():
        doc = (
            SourceDocument.objects.select_for_update()
            .filter(source_type=draft.source_type, external_id=draft.external_id)
            .first()
        )
        if doc is None:
            try:
                with transaction.atomic():
                    doc = SourceDocument.objects.create(
                        source_type=draft.source_type,
                        external_id=draft.external_id,
                        title=draft.title,
                        original_url=draft.original_url,
                    )
            except IntegrityError:
                doc = SourceDocument.objects.select_for_update().get(
                    source_type=draft.source_type,
                    external_id=draft.external_id,
                )

        if doc.archived_at is not None:
            # 삭제한 원문은 상위 페이지·폴더를 다시 수집해도 되살리지 않는다
            raise SourceArchivedError()

        existing = SourceVersion.objects.filter(
            document=doc,
            content_hash=draft.content_hash,
        ).first()
        if existing is not None:
            return SaveSourceResult(
                document=doc,
                version=existing,
                created_version=False,
            )

        max_version = (
            SourceVersion.objects.filter(document=doc).aggregate(max_v=Max("version_no"))["max_v"]
            or 0
        )
        next_version_no = max_version + 1

        version = SourceVersion.objects.create(
            document=doc,
            version_no=next_version_no,
            content_hash=draft.content_hash,
            body_md=draft.body_md,
            metadata_json=draft.metadata_json,
        )

        if draft.chunks:
            SourceChunk.objects.bulk_create(
                [
                    SourceChunk(
                        source_version=version,
                        locator=chunk.locator,
                        body_text=chunk.body_text,
                        ordinal=chunk.ordinal,
                    )
                    for chunk in draft.chunks
                ]
            )

        update_fields: list[str] = []
        if draft.title and doc.title != draft.title:
            doc.title = draft.title
            update_fields.append("title")
        if draft.original_url and doc.original_url != draft.original_url:
            doc.original_url = draft.original_url
            update_fields.append("original_url")
        if update_fields:
            doc.save(update_fields=update_fields)

        return SaveSourceResult(
            document=doc,
            version=version,
            created_version=True,
        )


def build_collect_result_summary(results: list[SaveSourceResult]) -> dict[str, Any]:
    """Job.result_summary 규격(docs/DB_SPEC.md §10)에 맞춘 JSON 직렬화 안전 요약을 만든다."""
    return {
        "documents_collected": len(results),
        "versions_created": sum(1 for item in results if item.created_version),
        "source_document_ids": [str(item.document.id) for item in results],
    }
