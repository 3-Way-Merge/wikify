"""원문 본문 정규화, SHA-256 해시, URL 및 Notion 페이지 ID 파싱 유틸리티."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import SplitResult, urlsplit, urlunsplit

from collector.exceptions import InvalidSourceInputError

MAX_EXTERNAL_ID_LENGTH = 255
_NOTION_EXACT_HOSTS = frozenset({"notion.so", "www.notion.so", "app.notion.com"})
_HEX32_AT_END_RE = re.compile(r"(?:^|-)([0-9a-fA-F]{32})$")
_UUID_AT_END_RE = re.compile(
    r"(?:^|-)([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$"
)


def normalize_newlines(text: str) -> str:
    """CRLF와 단독 CR을 LF(\\n)로 통일한다. 임의 공백 축약이나 trim은 수행하지 않는다."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compute_content_hash(body_md: str) -> str:
    """LF 정규화된 본문의 UTF-8 SHA-256 16진수 해시를 계산한다."""
    normalized = normalize_newlines(body_md)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_job_input_hash(*parts: str) -> str:
    """비자격 입력 식별자들로 Job.input_hash(64자 이하 SHA-256)를 생성한다."""
    joined = "\x1f".join(parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def split_url(raw_url: str) -> SplitResult:
    """urlsplit이 깨진 IPv6 주소(`http://[::1`) 등에서 내는 ValueError를 400 입력 오류로 바꾼다."""
    try:
        return urlsplit(raw_url)
    except ValueError as exc:
        raise InvalidSourceInputError("URL 형식이 올바르지 않습니다.") from exc


def normalize_url(raw_url: str) -> str:
    """외부 URL을 정규화하고 길이(255자 이하)·스킴·호스트를 검증한다."""
    candidate = raw_url.strip()
    if not candidate:
        raise InvalidSourceInputError("URL은 비어 있을 수 없습니다.")

    parsed = split_url(candidate)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise InvalidSourceInputError("http 또는 https URL만 지원합니다.")
    if parsed.username or parsed.password:
        raise InvalidSourceInputError("URL에 사용자 인증 정보를 포함할 수 없습니다.")
    if not parsed.hostname:
        raise InvalidSourceInputError("유효한 호스트명이 없는 URL입니다.")

    host = parsed.hostname.lower()
    try:
        port = parsed.port
    except ValueError as exc:
        raise InvalidSourceInputError("URL 포트 번호가 올바르지 않습니다.") from exc

    is_default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    if ":" in host:
        host_display = f"[{host}]"
    else:
        host_display = host
    netloc = host_display if (port is None or is_default_port) else f"{host_display}:{port}"

    path = parsed.path or "/"
    normalized = urlunsplit((scheme, netloc, path, parsed.query, ""))
    if len(normalized) > MAX_EXTERNAL_ID_LENGTH:
        raise InvalidSourceInputError(
            f"정규화된 URL 길이는 {MAX_EXTERNAL_ID_LENGTH}자를 초과할 수 없습니다."
        )
    return normalized


def _is_allowed_notion_host(hostname: str) -> bool:
    if hostname in _NOTION_EXACT_HOSTS:
        return True
    if hostname.endswith(".notion.site"):
        subdomain = hostname[: -len(".notion.site")]
        return bool(subdomain) and not subdomain.startswith(".") and not subdomain.endswith(".")
    return False


def format_canonical_uuid(hex32: str) -> str:
    """32자리 소문자 hex를 하이픈 포함 표준 UUID 문자열로 변환한다."""
    clean = hex32.lower()
    return f"{clean[0:8]}-{clean[8:12]}-{clean[12:16]}-{clean[16:20]}-{clean[20:32]}"


def parse_notion_page_id(page_url: str) -> tuple[str, str]:
    """Notion 페이지 URL에서 (32자리 소문자 hex external_id, 하이픈 UUID)를 추출한다.

    허용 호스트: notion.so, www.notion.so, *.notion.site, app.notion.com
    쿼리 파라미터(?v=...)는 무시하고 마지막 path segment에서만 ID를 추출한다.
    """
    candidate = page_url.strip()
    if not candidate:
        raise InvalidSourceInputError("Notion 페이지 URL은 비어 있을 수 없습니다.")

    parsed = split_url(candidate)
    if parsed.scheme.lower() != "https":
        raise InvalidSourceInputError("Notion 페이지 URL은 https 형식이어야 합니다.")
    if parsed.username or parsed.password:
        raise InvalidSourceInputError("URL에 사용자 인증 정보를 포함할 수 없습니다.")

    hostname = (parsed.hostname or "").lower()
    if not _is_allowed_notion_host(hostname):
        raise InvalidSourceInputError("유효한 Notion 도메인 URL이 아닙니다.")

    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        raise InvalidSourceInputError("Notion 페이지 경로에서 페이지 ID를 찾을 수 없습니다.")

    last_segment = segments[-1]
    hex_match = _HEX32_AT_END_RE.search(last_segment)
    if hex_match:
        hex32 = hex_match.group(1).lower()
        return hex32, format_canonical_uuid(hex32)

    uuid_match = _UUID_AT_END_RE.search(last_segment)
    if uuid_match:
        canonical = uuid_match.group(1).lower()
        return canonical.replace("-", ""), canonical

    raise InvalidSourceInputError("Notion 페이지 URL에서 32자리 페이지 ID를 추출할 수 없습니다.")
