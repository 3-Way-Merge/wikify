"""허용된 로컬 폴더의 Markdown 파일을 읽어 원문 버전으로 수집한다 (docs/SPEC.md §7.1).

절대 경로·본문은 응답과 로그에 싣지 않고 상대 경로만 사용한다.
저빈도 OS 엣지케이스는 `docs/ARCHIVE_POST_MVP.md` §3 참조.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass

from django.conf import settings

from collector.exceptions import InvalidSourceInputError, SourceArchivedError
from collector.ingest.extractors import MAX_TEXT_BYTES, split_paragraphs_to_chunks
from collector.ingest.normalization import compute_content_hash, normalize_newlines
from collector.ingest.storage import save_source_version
from collector.ingest.types import SourceIngestDraft
from collector.models import SourceDocument, SourceVersion

logger = logging.getLogger(__name__)

MAX_ISSUES = 100
OUTCOMES = ("created", "updated", "unchanged", "restored_unsupported", "excluded", "failed")
ISSUE_OUTCOMES = ("excluded", "failed", "restored_unsupported")


@dataclass(frozen=True)
class LocalFolder:
    id: str
    name: str
    root: str


def allowed_folders() -> list[LocalFolder]:
    return [
        LocalFolder(id=folder_id, name=folder_id, root=root)
        for folder_id, root in settings.LOCAL_SOURCE_ROOTS.items()
    ]


def get_folder(folder_id: str) -> LocalFolder:
    for folder in allowed_folders():
        if folder.id == folder_id:
            return folder
    raise InvalidSourceInputError("등록되지 않은 로컬 폴더입니다.")


def _external_id(folder: LocalFolder, relative_path: str) -> str:
    return "local:" + hashlib.sha256(f"{folder.id}/{relative_path}".encode()).hexdigest()


def collect_local_folder(folder: LocalFolder, tracked: set[str] | None = None) -> dict:
    """허용 폴더의 `.md` 파일을 훑어 원문 버전으로 저장하고 result_summary를 돌려준다.

    `tracked`(external_id 집합)를 주면 그 문서의 파일만 다시 읽고 새 문서는 만들지 않는다.
    """
    root = os.path.realpath(folder.root)
    results: list[tuple[str, str, str | None]] = []
    candidates: list[tuple[str, str, int, int]] = []
    _scan(root, "", results, candidates)
    if tracked is not None:
        candidates = [c for c in candidates if _external_id(folder, c[0]) in tracked]

    max_files = settings.LOCAL_SOURCE_MAX_FILES
    max_bytes = settings.LOCAL_SOURCE_MAX_TOTAL_BYTES
    accepted = total = 0
    limited = False
    document_ids: list[str] = []

    for rel_path, path, size, mtime_ns in sorted(candidates):
        if limited or accepted + 1 > max_files or total + size > max_bytes:
            limited = True
            results.append((rel_path, "excluded", "scan_limit"))
            continue
        accepted += 1
        outcome, reason, doc_id = _import_file(folder, root, rel_path, path, size, mtime_ns)
        total += size
        results.append((rel_path, outcome, reason))
        if doc_id is not None:
            document_ids.append(doc_id)

    counts = Counter(outcome for _, outcome, _ in results)
    issues = [
        {"relative_path": rel, "outcome": outcome, "reason": reason}
        for rel, outcome, reason in sorted(results)
        if outcome in ISSUE_OUTCOMES
    ]
    return {
        "folder_id": folder.id,
        "documents_collected": len(document_ids),
        "versions_created": len(document_ids),
        "source_document_ids": document_ids,
        "counts": {"scanned": len(results), **{k: counts[k] for k in OUTCOMES}},
        "limit_reached": limited,
        "issues": issues[:MAX_ISSUES],
        "issues_truncated": len(issues) > MAX_ISSUES,
    }


def _scan(directory: str, prefix: str, results: list, candidates: list) -> None:
    with os.scandir(directory) as entries:
        for entry in entries:
            rel = unicodedata.normalize("NFC", f"{prefix}{entry.name}")
            if entry.is_symlink():
                results.append((rel, "excluded", "symlink"))
            elif entry.name.startswith("."):
                results.append((rel, "excluded", "hidden"))
            elif entry.is_dir(follow_symlinks=False):
                _scan(entry.path, f"{rel}/", results, candidates)
            elif not entry.is_file(follow_symlinks=False):
                results.append((rel, "excluded", "not_regular_file"))
            elif not entry.name.lower().endswith(".md"):
                results.append((rel, "excluded", "not_markdown"))
            else:
                st = entry.stat(follow_symlinks=False)
                if st.st_size > MAX_TEXT_BYTES:
                    results.append((rel, "excluded", "too_large"))
                else:
                    candidates.append((rel, entry.path, st.st_size, st.st_mtime_ns))


def _import_file(
    folder: LocalFolder, root: str, relative_path: str, path: str, size: int, mtime_ns: int
) -> tuple[str, str | None, str | None]:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        return "failed", "read_error", None
    external_id = _external_id(folder, relative_path)
    existing = SourceDocument.objects.filter(
        source_type=SourceDocument.SourceType.LOCAL_FILE, external_id=external_id
    ).first()
    if existing is not None:
        if existing.archived_at is not None:
            return "excluded", "archived", None
        latest = SourceVersion.objects.filter(document=existing).order_by("-version_no").first()
        meta = (latest.metadata_json if latest else None) or {}
        # 1초 이내 연속 수정(racy mtime)만 본문을 다시 읽어 해시로 확인한다
        if (
            meta.get("size") == size
            and meta.get("mtime_ns") == mtime_ns
            and time.time_ns() - mtime_ns >= 1_000_000_000
        ):
            return "unchanged", None, None

    try:
        with open(real, "rb") as handle:
            data = handle.read(MAX_TEXT_BYTES + 1)
    except OSError as exc:
        logger.warning("Local folder file read failed (%s)", type(exc).__name__)
        return "failed", "read_error", None
    if len(data) > MAX_TEXT_BYTES:
        return "failed", "read_error", None
    try:
        body_md = normalize_newlines(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return "failed", "not_utf8", None
    if not body_md.strip():
        return "failed", "empty", None

    content_hash = compute_content_hash(body_md)
    if existing is not None:
        latest = SourceVersion.objects.filter(document=existing).order_by("-version_no").first()
        if latest is not None and latest.content_hash == content_hash:
            return "unchanged", None, None
        if SourceVersion.objects.filter(document=existing, content_hash=content_hash).exists():
            return "restored_unsupported", "restored_unsupported", None

    chunks = split_paragraphs_to_chunks(body_md)
    draft = SourceIngestDraft(
        source_type=SourceDocument.SourceType.LOCAL_FILE,
        external_id=external_id,
        title=relative_path,
        original_url=None,
        body_md=body_md,
        content_hash=content_hash,
        chunks=chunks,
        metadata_json={
            "folder_id": folder.id,
            "relative_path": relative_path,
            "chunk_count": len(chunks),
            "size": size,
            "mtime_ns": mtime_ns,
        },
    )
    try:
        saved = save_source_version(draft)
    except SourceArchivedError:
        return "excluded", "archived", None
    except Exception as exc:
        logger.warning("Local folder file save failed (%s)", type(exc).__name__)
        return "failed", "save_error", None
    outcome = "created" if existing is None else "updated"
    return outcome, None, str(saved.document.id)
