"""정규화·해시·Notion URL 파싱·SSRF 방어 단위테스트."""

from __future__ import annotations

import httpx
import pytest

from collector.exceptions import InvalidSourceInputError, SourceFetchError
from collector.ingest.normalization import (
    compute_content_hash,
    normalize_newlines,
    normalize_url,
    parse_notion_page_id,
)
from collector.ingest.security import safe_fetch_bytes, validate_outbound_url


def test_lf_normalization_and_content_hash_match_across_line_endings():
    lf = "# 제목\n\n첫째 문단  \n둘째 줄\n"
    crlf = "# 제목\r\n\r\n첫째 문단  \r\n둘째 줄\r\n"
    cr = "# 제목\r\r첫째 문단  \r둘째 줄\r"

    assert normalize_newlines(crlf) == lf
    assert normalize_newlines(cr) == lf
    assert compute_content_hash(lf) == compute_content_hash(crlf)
    assert compute_content_hash(lf) == compute_content_hash(cr)


@pytest.mark.parametrize(
    ("url", "expected_hex"),
    [
        (
            "https://app.notion.com/p/12-09-cs-db-v2-430207b56d5880469184c904c519ad2c",
            "430207b56d5880469184c904c519ad2c",
        ),
        (
            "https://www.notion.so/rag-study-notes-a0000000000040008000000000000001?pvs=4",
            "a0000000000040008000000000000001",
        ),
        (
            "https://notion.so/workspace/a0000000-0000-4000-8000-000000000002",
            "a0000000000040008000000000000002",
        ),
        (
            "https://my-team.notion.site/Notes-A0000000000040008000000000000003/",
            "a0000000000040008000000000000003",
        ),
    ],
)
def test_parse_notion_page_id_accepts_supported_hosts(url, expected_hex):
    external_id, canonical = parse_notion_page_id(url)
    assert external_id == expected_hex
    assert canonical.replace("-", "") == expected_hex
    assert len(canonical) == 36


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://www.notion.so/rag-a0000000000040008000000000000001",
        "https://evil-notion.so/rag-a0000000000040008000000000000001",
        "https://notion.so.evil.com/rag-a0000000000040008000000000000001",
        "https://user:pass@www.notion.so/a0000000000040008000000000000001",
        "https://www.notion.so/rag-study-notes?v=a0000000000040008000000000000001",
        "https://www.notion.so/",
        "https://.notion.site/a0000000000040008000000000000001",
    ],
)
def test_parse_notion_page_id_rejects_invalid_urls(bad_url):
    with pytest.raises(InvalidSourceInputError):
        parse_notion_page_id(bad_url)


def test_normalize_url_canonicalizes_and_rejects_oversized():
    assert (
        normalize_url("HTTPS://Example.COM:443/articles/rrf?lang=ko#section-1")
        == "https://example.com/articles/rrf?lang=ko"
    )
    assert normalize_url("http://example.com:80/a") == "http://example.com/a"

    too_long = "https://example.com/" + ("a" * 250)
    with pytest.raises(InvalidSourceInputError):
        normalize_url(too_long)

    with pytest.raises(InvalidSourceInputError):
        normalize_url("ftp://example.com/file.txt")


@pytest.mark.parametrize(
    ("url", "resolved_ips"),
    [
        ("http://127.0.0.1/secret", ["127.0.0.1"]),
        ("http://localhost:5432/", ["127.0.0.1"]),
        ("http://169.254.169.254/latest/meta-data/", ["169.254.169.254"]),
        ("http://10.0.0.1/internal", ["10.0.0.1"]),
        ("http://internal.example.com/", ["93.184.216.34", "192.168.1.10"]),
        ("http://ipv6.example.com/", ["::1"]),
        ("http://mapped.example.com/", ["::ffff:127.0.0.1"]),
        ("http://postgres.local/db", ["93.184.216.34"]),
        ("file:///etc/passwd", ["93.184.216.34"]),
        ("https://user:pass@example.com/", ["93.184.216.34"]),
    ],
)
def test_validate_outbound_url_blocks_ssrf_targets(url, resolved_ips):
    with pytest.raises(InvalidSourceInputError):
        validate_outbound_url(url, resolver=lambda _h, _p: resolved_ips)


def test_safe_fetch_bytes_blocks_redirect_to_private_ip():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "public.example.com":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
        return httpx.Response(200, content=b"should-not-reach")

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    try:
        with pytest.raises(InvalidSourceInputError):
            safe_fetch_bytes(
                "https://public.example.com/start",
                max_bytes=1024,
                deadline_seconds=5.0,
                client=client,
                resolver=lambda host, _p: (
                    ["93.184.216.34"] if host == "public.example.com" else ["127.0.0.1"]
                ),
            )
    finally:
        client.close()


def test_safe_fetch_bytes_enforces_max_bytes_and_omits_auth_header():
    seen_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        return httpx.Response(200, content=b"x" * 2048, headers={"content-type": "text/plain"})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    try:
        with pytest.raises(InvalidSourceInputError):
            safe_fetch_bytes(
                "https://public.example.com/big",
                max_bytes=512,
                deadline_seconds=5.0,
                client=client,
                resolver=lambda _h, _p: ["93.184.216.34"],
            )
        assert seen_headers
        assert "authorization" not in {k.lower() for k in seen_headers[0]}
    finally:
        client.close()


def test_safe_fetch_bytes_raises_fetch_error_on_upstream_500():
    client = httpx.Client(
        transport=httpx.MockTransport(lambda _req: httpx.Response(503)),
        follow_redirects=False,
    )
    try:
        with pytest.raises(SourceFetchError):
            safe_fetch_bytes(
                "https://public.example.com/down",
                max_bytes=1024,
                deadline_seconds=5.0,
                client=client,
                resolver=lambda _h, _p: ["93.184.216.34"],
            )
    finally:
        client.close()


def test_safe_fetch_bytes_connects_to_the_address_it_checked():
    seen: list[tuple] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (
                request.url.host,
                request.url.port,
                request.headers["host"],
                request.extensions.get("sni_hostname"),
            )
        )
        return httpx.Response(200, content=b"ok", headers={"content-type": "text/plain"})

    # 두 번째로 물으면 내부 주소를 주는 DNS(rebinding). 검증한 주소로 연결해야 한다
    answers = iter([["93.184.216.34"], ["127.0.0.1"]])
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    try:
        resource = safe_fetch_bytes(
            "https://public.example.com:8443/a",
            max_bytes=1024,
            deadline_seconds=5.0,
            client=client,
            resolver=lambda _h, _p: next(answers),
        )
    finally:
        client.close()

    # Host 헤더와 TLS 인증서 검증(SNI)은 원래 호스트 이름으로 한다
    assert seen == [("93.184.216.34", 8443, "public.example.com:8443", "public.example.com")]
    assert resource.url == "https://public.example.com:8443/a"


@pytest.mark.parametrize("parse", [normalize_url, parse_notion_page_id, validate_outbound_url])
def test_broken_ipv6_url_is_an_input_error(parse):
    with pytest.raises(InvalidSourceInputError):
        parse("https://[::1")


@pytest.mark.parametrize(
    "location",
    [
        "http://a]b/",  # httpx는 받아들이지만 urljoin(urlsplit)은 ValueError를 내는 주소
        "javascript:alert(1)",  # httpx가 다음 요청을 만들다 InvalidURL을 내는 주소
        "http://xn--a.com/",  # httpx가 IDNA 오류를 내는 주소
    ],
)
def test_safe_fetch_bytes_rejects_broken_redirect_location(location):
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(302, headers={"location": location})
        ),
        follow_redirects=False,
    )
    try:
        with pytest.raises(SourceFetchError):
            safe_fetch_bytes(
                "https://public.example.com/start",
                max_bytes=1024,
                deadline_seconds=5.0,
                client=client,
                resolver=lambda _h, _p: ["93.184.216.34"],
            )
    finally:
        client.close()


def test_validate_outbound_url_resolves_the_name_the_request_uses():
    asked: list[str] = []

    def resolver(host: str, _port: int) -> list[str]:
        asked.append(host)
        return ["93.184.216.34"]

    validate_outbound_url("https://straße.de/", resolver=resolver)

    # Host·SNI로 보내는 IDNA2008 이름(xn--strae-oqa.de)과 같은 이름으로 주소를 확인한다
    assert asked == ["xn--strae-oqa.de"]


@pytest.mark.parametrize("url", ["http://a..example.com/", f"http://{'a' * 64}.example.com/"])
def test_malformed_host_label_is_an_input_error(url):
    # 기본 resolver가 IDNA 인코딩에서 내는 UnicodeError가 500으로 새지 않는다
    with pytest.raises(InvalidSourceInputError):
        validate_outbound_url(url)


def test_safe_fetch_bytes_tries_the_next_checked_address_when_one_is_unreachable():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if ":" in request.url.host:  # IPv6 경로가 없는 컨테이너
            raise httpx.ConnectError("Network is unreachable", request=request)
        return httpx.Response(200, content=b"ok", headers={"content-type": "text/plain"})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    try:
        resource = safe_fetch_bytes(
            "https://public.example.com/a",
            max_bytes=1024,
            deadline_seconds=5.0,
            client=client,
            resolver=lambda _h, _p: ["2606:2800:21f:cb07:6820:80da:af6b:8b2c", "93.184.216.34"],
        )
        assert resource.content == b"ok"
        assert seen == ["2606:2800:21f:cb07:6820:80da:af6b:8b2c", "93.184.216.34"]

        # 모든 주소가 닿지 않으면 502 SourceFetchError
        with pytest.raises(SourceFetchError):
            safe_fetch_bytes(
                "https://public.example.com/a",
                max_bytes=1024,
                deadline_seconds=5.0,
                client=client,
                resolver=lambda _h, _p: ["2606:2800:21f:cb07:6820:80da:af6b:8b2c"],
            )
    finally:
        client.close()
