"""허용된 로컬 폴더의 Markdown 파일을 훑어 원문 버전으로 수집한다 (docs/SPEC.md §7.1).

절대 경로·본문·예외 문구는 반환값과 로그에 싣지 않는다.
항목은 허용 폴더 안의 상대 경로로만 가리킨다.
"""

from __future__ import annotations

import hashlib
import logging
import os
import stat
import unicodedata
from collections import Counter
from dataclasses import dataclass

from django.conf import settings

from collector.exceptions import InvalidSourceInputError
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
    id: str  # 폴더 ID. API에 나가는 유일한 식별자
    name: str  # 표시 이름. 지금은 id와 같다
    root: str  # 절대 경로. API 응답·Job·로그에 절대 싣지 않는다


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


def collect_local_folder(folder: LocalFolder) -> dict:
    """폴더를 한 번 훑어 분류 규칙 1~16대로 수집하고 result_summary를 돌려준다."""
    root = os.path.realpath(folder.root)
    results: list[tuple[str, str, str | None]] = []  # (relative_path, outcome, reason)
    candidates: list[tuple[str, str, int]] = []  # (relative_path, 디스크 경로, lstat 크기)
    _walk(root, "", results, candidates)
    # 규칙 7: NFC로 같은 이름이 된 파일은 어느 쪽이 그 문서인지 알 수 없어 모두 읽지 않고 뺀다
    names = Counter(relative_path for relative_path, _, _ in candidates)
    for relative_path, _, _ in candidates:
        if names[relative_path] > 1:
            results.append((relative_path, "excluded", "name_conflict"))
    candidates = [candidate for candidate in candidates if names[candidate[0]] == 1]

    max_files = settings.LOCAL_SOURCE_MAX_FILES
    max_bytes = settings.LOCAL_SOURCE_MAX_TOTAL_BYTES
    accepted = total = 0
    limited = False
    document_ids: list[str] = []
    for relative_path, path, size in sorted(candidates):
        limited = limited or accepted + 1 > max_files or total + size > max_bytes
        if limited:
            results.append((relative_path, "excluded", "scan_limit"))
            continue
        accepted += 1
        try:
            data = _read(root, path)
        except OSError as exc:
            _log_failure("read_error", exc)
            data = None
        # 훑은 뒤 커진 파일도 합계 상한을 넘기지 않게 실제로 읽은 바이트로 다시 잰다
        if data is not None and total + len(data) > max_bytes:
            limited = True
            results.append((relative_path, "excluded", "scan_limit"))
            continue
        total += len(data or b"")
        outcome, reason, document_id = _collect_file(folder, relative_path, data)
        results.append((relative_path, outcome, reason))
        if document_id is not None:
            document_ids.append(document_id)

    counts = Counter(outcome for _, outcome, _ in results)
    issues = [
        {"relative_path": relative_path, "outcome": outcome, "reason": reason}
        for relative_path, outcome, reason in sorted(results)
        if outcome in ISSUE_OUTCOMES
    ]
    return {
        "folder_id": folder.id,
        "documents_collected": len(document_ids),
        "versions_created": len(document_ids),
        "source_document_ids": document_ids,
        "counts": {"scanned": len(results), **{key: counts[key] for key in OUTCOMES}},
        "limit_reached": limited,
        "issues": issues[:MAX_ISSUES],
        "issues_truncated": len(issues) > MAX_ISSUES,
    }


def _walk(
    directory: str,
    prefix: str,
    results: list[tuple[str, str, str | None]],
    candidates: list[tuple[str, str, int]],
) -> None:
    """규칙 1~6으로 제외할 항목을 results에, 통과한 파일을 candidates에 담는다."""
    with os.scandir(directory) as entries:
        for entry in entries:
            # macOS는 파일 이름을 NFD로 준다. 정체성과 표시는 NFC, 열기는 디스크 이름으로 한다
            # UTF-8이 아닌 이름의 바이트(surrogateescape)는 U+FFFD로 바꿔 JSON에 실을 수 있게 한다
            shown = os.fsencode(entry.name).decode("utf-8", "replace")
            relative_path = unicodedata.normalize("NFC", prefix + shown)
            if entry.is_symlink():
                results.append((relative_path, "excluded", "symlink"))
            elif shown != entry.name:
                results.append((relative_path, "excluded", "invalid_name"))
            elif entry.name.startswith("."):
                results.append((relative_path, "excluded", "hidden"))
            elif entry.is_dir(follow_symlinks=False):
                _walk(entry.path, relative_path + "/", results, candidates)
            elif not entry.is_file(follow_symlinks=False):
                results.append((relative_path, "excluded", "not_regular_file"))
            elif not entry.name.lower().endswith(".md"):
                results.append((relative_path, "excluded", "not_markdown"))
            else:
                try:
                    size = entry.stat(follow_symlinks=False).st_size
                except OSError as exc:
                    _log_failure("read_error", exc)
                    results.append((relative_path, "failed", "read_error"))
                    continue
                if size > MAX_TEXT_BYTES:
                    results.append((relative_path, "excluded", "too_large"))
                else:
                    candidates.append((relative_path, entry.path, size))


def _collect_file(
    folder: LocalFolder, relative_path: str, data: bytes | None
) -> tuple[str, str | None, str | None]:
    """규칙 9~16. data가 None이면 읽기 실패다. (outcome, reason, 새 버전을 만든 문서 ID)."""
    if data is None:
        return "failed", "read_error", None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "failed", "not_utf8", None
    body_md = normalize_newlines(text)
    if not body_md.strip():
        return "failed", "empty", None

    content_hash = compute_content_hash(body_md)
    identity = f"{folder.id}/{relative_path}".encode()
    external_id = "local:" + hashlib.sha256(identity).hexdigest()
    document = SourceDocument.objects.filter(
        source_type=SourceDocument.SourceType.LOCAL_FILE, external_id=external_id
    ).first()
    if document is not None:
        versions = SourceVersion.objects.filter(document=document)
        latest_hash = (
            versions.order_by("-version_no").values_list("content_hash", flat=True).first()
        )
        if latest_hash == content_hash:
            return "unchanged", None, None
        # shortcut: 과거 버전으로 되돌린 파일은 저장하지 않고 알리기만 한다. 복원 구조는 Run 2
        if versions.filter(content_hash=content_hash).exists():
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
        },
    )
    try:
        result = save_source_version(draft)
    except Exception as exc:  # 한 파일의 저장 실패가 나머지 파일 수집을 막지 않게 한다
        _log_failure("save_error", exc)
        return "failed", "save_error", None
    return ("created" if document is None else "updated"), None, str(result.document.id)


def _read(root: str, path: str) -> bytes | None:
    """링크를 따라가지 않고 연다. 일반 파일이 아니거나, 1MiB를 넘거나, 루트 밖이면 None."""
    # O_NONBLOCK: 훑은 뒤 FIFO로 바뀐 항목을 열 때 멈추지 않게 한다(일반 파일에는 영향 없음)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        opened = os.fstat(file.fileno())
        real = os.path.realpath(path)
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_size > MAX_TEXT_BYTES
            or os.path.commonpath([root, real]) != root
            or not os.path.samestat(opened, os.stat(real))
        ):
            return None
        data = file.read(MAX_TEXT_BYTES + 1)
    return data if len(data) <= MAX_TEXT_BYTES else None


def _log_failure(reason: str, exc: Exception) -> None:
    # 예외 문구에는 경로·본문이 들어 있으므로 종류와 사유 코드만 남긴다
    logger.warning("local folder file failed: reason=%s error=%s", reason, type(exc).__name__)
