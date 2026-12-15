"""외부 URL 기본 안전 검증(http/https · 사설 IP 차단)과 크기·시간 제한 스트리밍 조회.

DNS rebinding IP pinning 등 멀티테넌트 방어는 `docs/ARCHIVE_POST_MVP.md` §4로 이연했다.
"""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

from collector.exceptions import InvalidSourceInputError, SourceFetchError
from collector.ingest.normalization import split_url

MAX_REDIRECTS = 3
DEFAULT_USER_AGENT = "LLM-Wiki-Collector/1.0"

AddressResolver = Callable[[str, int], list[str]]


@dataclass(frozen=True)
class FetchedResource:
    url: str
    content: bytes
    content_type: str


def _resolve_ips(hostname: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except (UnicodeError, OSError) as exc:
        raise SourceFetchError("외부 호스트 주소를 확인할 수 없습니다.") from exc
    ips = [str(info[4][0]) for info in infos if info[4]]
    if not ips:
        raise SourceFetchError("외부 호스트 주소를 확인할 수 없습니다.")
    return ips


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_outbound_url(raw_url: str, resolver: AddressResolver | None = None) -> str:
    """http/https 스킴, userinfo 제외, 사설·루프백 IP 차단을 검사하고 정규 URL을 돌려준다."""
    url = raw_url.strip()
    parsed = split_url(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise InvalidSourceInputError("http 또는 https URL만 요청할 수 있습니다.")
    if parsed.username or parsed.password or not parsed.hostname:
        raise InvalidSourceInputError("올바르지 않은 URL입니다.")
    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise InvalidSourceInputError("URL 포트 번호가 올바르지 않습니다.") from exc

    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise InvalidSourceInputError("내부 네트워크 주소는 수집할 수 없습니다.")
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        ips = (resolver or _resolve_ips)(host, port)
    if any(_is_forbidden_ip(ip) for ip in ips):
        raise InvalidSourceInputError("내부 또는 비공개 네트워크 주소는 수집할 수 없습니다.")
    return url


def safe_fetch_bytes(
    url: str,
    *,
    max_bytes: int,
    deadline_seconds: float,
    client: httpx.Client | None = None,
    resolver: AddressResolver | None = None,
    max_redirects: int = MAX_REDIRECTS,
) -> FetchedResource:
    """기본 SSRF 검증, 리다이렉트 재검증, 타임아웃, 바이트 상한을 적용해 조회한다."""
    deadline = time.monotonic() + deadline_seconds
    current_url = validate_outbound_url(url, resolver=resolver)
    owns_client = client is None
    http_client = client or httpx.Client(
        follow_redirects=False, headers={"User-Agent": DEFAULT_USER_AGENT}
    )
    try:
        for _ in range(max_redirects + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SourceFetchError("외부 원문 조회 제한 시간을 초과했습니다.")
            try:
                with http_client.stream("GET", current_url, timeout=min(remaining, 5.0)) as res:
                    if res.status_code in (301, 302, 303, 307, 308):
                        location = res.headers.get("location")
                        if not location:
                            raise SourceFetchError("리다이렉트 대상이 비어 있습니다.")
                        current_url = validate_outbound_url(
                            urljoin(current_url, location), resolver=resolver
                        )
                        continue
                    if res.status_code >= 400:
                        raise SourceFetchError(
                            f"외부 원문 서버가 오류 응답({res.status_code})을 반환했습니다."
                        )
                    chunks, total = [], 0
                    for chunk in res.iter_bytes(chunk_size=16384):
                        if time.monotonic() > deadline:
                            raise SourceFetchError("외부 원문 다운로드 제한 시간을 초과했습니다.")
                        total += len(chunk)
                        if total > max_bytes:
                            raise InvalidSourceInputError("원문 크기가 허용 상한을 초과했습니다.")
                        chunks.append(chunk)
                    return FetchedResource(
                        url=current_url,
                        content=b"".join(chunks),
                        content_type=res.headers.get("content-type", ""),
                    )
            except (InvalidSourceInputError, SourceFetchError):
                raise
            except httpx.TimeoutException as exc:
                raise SourceFetchError("외부 원문 조회 제한 시간을 초과했습니다.") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise SourceFetchError("외부 원문을 가져오는 중 오류가 발생했습니다.") from exc
        raise SourceFetchError("리다이렉트 횟수가 허용 상한을 초과했습니다.")
    finally:
        if owns_client:
            http_client.close()
