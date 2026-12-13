"""Notion 이미지 로컬 영구 저장(bytes SHA-256 안정 경로, 원자적 쓰기)."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings

from collector.exceptions import InvalidSourceInputError

NOTION_IMAGES_SUBDIR = "notion_images"
MEDIA_URL_PREFIX = "/media"

_CONTENT_TYPE_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
    "image/avif": ".avif",
}
_ALLOWED_EXTS = frozenset(_CONTENT_TYPE_TO_EXT.values())


def resolve_media_root(media_root: Path | None = None) -> Path:
    """settings.LOCAL_MEDIA_ROOT를 cwd에 무관하게 안정적인 절대 경로로 해석한다."""
    if media_root is not None:
        return Path(media_root).resolve()

    raw = getattr(settings, "LOCAL_MEDIA_ROOT", "./backend/media")
    path = Path(raw)
    if not path.is_absolute():
        # settings.BASE_DIR는 <repo>/backend 이므로 프로젝트 루트(<repo>) 기준으로 고정
        repo_root = Path(settings.BASE_DIR).parent
        path = repo_root / path
    return path.resolve()


def _detect_image_extension(content_type: str | None, source_url: str) -> str:
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if mime:
        if mime in _CONTENT_TYPE_TO_EXT:
            return _CONTENT_TYPE_TO_EXT[mime]
        if not mime.startswith("image/") and mime != "application/octet-stream":
            raise InvalidSourceInputError("유효한 이미지 형식이 아닙니다.")

    url_path = urlsplit(source_url).path.lower()
    suffix = Path(url_path).suffix
    if suffix in _ALLOWED_EXTS:
        return ".jpg" if suffix == ".jpeg" else suffix
    return ".png"


def persist_image_bytes(
    data: bytes,
    *,
    content_type: str | None,
    source_url: str,
    media_root: Path | None = None,
) -> tuple[str, str]:
    """이미지 바이트를 bytes SHA-256 기반 안정 상대 경로로 원자적 저장한다.

    Returns:
        (markdown용 공개 경로 예: '/media/notion_images/<sha>.png',
         metadata용 상대 경로 예: 'notion_images/<sha>.png')
    """
    if not data:
        raise InvalidSourceInputError("비어 있는 이미지 파일은 저장할 수 없습니다.")

    ext = _detect_image_extension(content_type, source_url)
    digest = hashlib.sha256(data).hexdigest()

    root = resolve_media_root(media_root)
    target_dir = (root / NOTION_IMAGES_SUBDIR).resolve()
    if not target_dir.is_relative_to(root):
        raise InvalidSourceInputError("허용되지 않은 미디어 저장 경로입니다.")

    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = (target_dir / f"{digest}{ext}").resolve()
    if not target_path.is_relative_to(target_dir):
        raise InvalidSourceInputError("허용되지 않은 이미지 파일 경로입니다.")

    if not target_path.exists():
        fd, tmp_name = tempfile.mkstemp(prefix=".img-", suffix=ext, dir=target_dir)
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp_path, target_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    relative_path = f"{NOTION_IMAGES_SUBDIR}/{digest}{ext}"
    public_url = f"{MEDIA_URL_PREFIX}/{relative_path}"
    return public_url, relative_path
