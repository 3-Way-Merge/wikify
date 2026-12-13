"""SSRF 방어·전체 deadline·크기 제한을 적용한 안전한 외부 HTTP 조회 유틸리티."""

from __future__ import annotations

import contextlib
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


def _default_resolve_ips(hostname: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except UnicodeError as exc:  # 빈 라벨·63자를 넘는 라벨은 IDNA 인코딩에서 실패한다
        raise InvalidSourceInputError("유효한 호스트명이 없는 URL입니다.") from exc
    except OSError as exc:
        raise SourceFetchError("외부 호스트 주소를 확인할 수 없습니다.") from exc

    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            ips.append(str(sockaddr[0]))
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


def validate_outbound_url(
    raw_url: str,
    resolver: AddressResolver | None = None,
) -> tuple[str, list[str]]:
    """외부 요청 전 scheme, userinfo, DNS 해석 IPv4/IPv6 전체의 SSRF 안전성을 검증한다.

    검증한 URL과 그때 확인한 주소 목록을 돌려준다. 연결은 이 주소로 해야 DNS를 다시 묻지 않는다.
    """
    parsed = split_url(raw_url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise InvalidSourceInputError("http 또는 https URL만 요청할 수 있습니다.")
    if parsed.username or parsed.password:
        raise InvalidSourceInputError("URL에 사용자 인증 정보를 포함할 수 없습니다.")
    if not parsed.hostname:
        raise InvalidSourceInputError("유효한 호스트명이 없는 URL입니다.")

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise InvalidSourceInputError("URL 포트 번호가 올바르지 않습니다.") from exc

    # 주소는 실제 요청과 같은 이름(httpx의 IDNA2008 표기)으로 확인한다. straße.de 같은 이름은
    # 파이썬의 IDNA2003 인코딩과 달라, 다른 이름으로 확인하면 엉뚱한 주소에 연결된다
    try:
        hostname = httpx.URL(raw_url.strip()).raw_host.decode("ascii")
    except httpx.InvalidURL as exc:
        raise InvalidSourceInputError("URL 형식이 올바르지 않습니다.") from exc
    if hostname in ("localhost", "localhost.localdomain") or hostname.endswith(".local"):
        raise InvalidSourceInputError("내부 네트워크 주소는 수집할 수 없습니다.")

    # 리터럴 IP인 경우 직접 검사
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        ips = (resolver or _default_resolve_ips)(hostname, port)
    else:
        ips = [hostname]

    for ip_str in ips:
        if _is_forbidden_ip(ip_str):
            raise InvalidSourceInputError("내부 또는 비공개 네트워크 주소는 수집할 수 없습니다.")

    return raw_url.strip(), ips


def _send_pinned(
    client: httpx.Client, target: httpx.URL, ips: list[str], timeout: httpx.Timeout
) -> httpx.Response:
    """검증 때 확인한 주소로 바로 연결해 DNS를 다시 묻지 않는다(DNS rebinding 방지).

    Host 헤더와 TLS SNI·인증서 검증은 원래 호스트 이름으로 한다. 연결이 거부되거나 닿지 않으면
    socket.create_connection처럼 다음 주소로 넘어간다(IPv6 경로가 없는 컨테이너 등).
    시간 초과는 남은 deadline을 쓰므로 넘어가지 않는다.
    """
    for index, ip in enumerate(ips):
        request = client.build_request(
            "GET",
            target.copy_with(host=ip),
            headers={"Host": target.netloc.decode("ascii")},
            extensions={"sni_hostname": target.raw_host.decode("ascii")},
            timeout=timeout,
        )
        try:
            return client.send(request, stream=True)
        except httpx.ConnectError:
            if index == len(ips) - 1:
                raise
    raise SourceFetchError("외부 호스트 주소를 확인할 수 없습니다.")  # ips가 비었을 때


def safe_fetch_bytes(
    url: str,
    *,
    max_bytes: int,
    deadline_seconds: float,
    client: httpx.Client | None = None,
    resolver: AddressResolver | None = None,
    max_redirects: int = MAX_REDIRECTS,
) -> FetchedResource:
    """SSRF 검증·리다이렉트 hop 재검증·전체 deadline·스트리밍 바이트 상한을 적용해 조회한다."""
    deadline = time.monotonic() + deadline_seconds
    current_url, ips = validate_outbound_url(url, resolver=resolver)

    owns_client = client is None
    http_client = client or httpx.Client(
        follow_redirects=False,
        headers={"User-Agent": DEFAULT_USER_AGENT},
    )

    try:
        for _ in range(max_redirects + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SourceFetchError("외부 원문 조회 제한 시간을 초과했습니다.")

            per_op = min(remaining, 3.0)
            timeout = httpx.Timeout(connect=per_op, read=per_op, write=per_op, pool=per_op)
            target = httpx.URL(current_url)
            try:
                with contextlib.closing(
                    _send_pinned(http_client, target, ips, timeout)
                ) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise SourceFetchError("리다이렉트 대상이 비어 있습니다.")
                        next_url = urljoin(current_url, location)
                        current_url, ips = validate_outbound_url(next_url, resolver=resolver)
                        continue

                    if response.status_code >= 400:
                        raise SourceFetchError(
                            f"외부 원문 서버가 오류 응답({response.status_code})을 반환했습니다."
                        )

                    content_length = response.headers.get("content-length")
                    if content_length and content_length.isdigit():
                        if int(content_length) > max_bytes:
                            raise InvalidSourceInputError("원문 크기가 허용 상한을 초과했습니다.")

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in response.iter_bytes(chunk_size=16384):
                        if time.monotonic() > deadline:
                            raise SourceFetchError("외부 원문 다운로드 제한 시간을 초과했습니다.")
                        total += len(chunk)
                        if total > max_bytes:
                            raise InvalidSourceInputError("원문 크기가 허용 상한을 초과했습니다.")
                        chunks.append(chunk)

                    content_type = response.headers.get("content-type", "")
                    return FetchedResource(
                        url=current_url,
                        content=b"".join(chunks),
                        content_type=content_type,
                    )
            except (InvalidSourceInputError, SourceFetchError):
                raise
            except httpx.TimeoutException as exc:
                raise SourceFetchError("외부 원문 조회 제한 시간을 초과했습니다.") from exc
            except (httpx.InvalidURL, ValueError) as exc:
                # 응답의 Location을 읽을 수 없을 때: httpx가 다음 요청을 만들다 내는 InvalidURL·IDNA
                # 오류, 또는 httpx는 받았지만 urljoin(urlsplit)이 거부하는 주소
                raise SourceFetchError("리다이렉트 주소가 올바르지 않습니다.") from exc
            except httpx.HTTPError as exc:
                raise SourceFetchError(
                    "외부 원문을 가져오는 중 네트워크 오류가 발생했습니다."
                ) from exc

        raise SourceFetchError("리다이렉트 횟수가 허용 상한을 초과했습니다.")
    finally:
        if owns_client:
            http_client.close()
