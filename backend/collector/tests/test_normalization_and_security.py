"""원문 정규화, Notion URL 파싱, 외부 URL 기본 안전 검증 테스트."""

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
    assert normalize_newlines("a\r\nb\rc\n") == "a\nb\nc\n"
    assert compute_content_hash("hello\r\nworld") == compute_content_hash("hello\nworld")


def test_normalize_url_drops_fragment_and_default_port():
    assert (
        normalize_url("HTTPS://Example.COM:443/docs/rag?a=1#sec")
        == "https://example.com/docs/rag?a=1"
    )
    with pytest.raises(InvalidSourceInputError):
        normalize_url("ftp://example.com/file")


def test_parse_notion_page_id_accepts_standard_urls_and_rejects_other_hosts():
    raw = "a0000000000040008000000000000001"
    ext_id, formatted = parse_notion_page_id(f"https://www.notion.so/study-note-{raw}?pvs=4")
    assert ext_id == raw
    assert formatted == "a0000000-0000-4000-8000-000000000001"
    with pytest.raises(InvalidSourceInputError):
        parse_notion_page_id(f"https://evil.example/study-note-{raw}")


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://example.com/a",
        "http://user:pass@example.com/a",
        "http://localhost/admin",
        "http://127.0.0.1/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://[::1]/",
    ],
)
def test_validate_outbound_url_blocks_internal_and_invalid_targets(bad_url):
    with pytest.raises(InvalidSourceInputError):
        validate_outbound_url(bad_url, resolver=lambda host, port: ["93.184.216.34"])


def test_safe_fetch_bytes_follows_safe_redirect_and_blocks_private_redirect(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://example.com/start":
            return httpx.Response(302, headers={"Location": "https://example.com/final"})
        if str(request.url) == "https://example.com/bad-redir":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/secret"})
        return httpx.Response(200, content=b"hello world", headers={"Content-Type": "text/plain"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    res = safe_fetch_bytes(
        "https://example.com/start",
        max_bytes=1024,
        deadline_seconds=5.0,
        client=client,
        resolver=lambda host, port: ["93.184.216.34"],
    )
    assert res.url == "https://example.com/final"
    assert res.content == b"hello world"
    # httpx는 요청 URL을 쿼리의 토큰까지 INFO로 남긴다. 가리는 셸이 없는 웹 모드에서는 남기지 않는다
    assert "https://example.com" not in caplog.text

    with pytest.raises(InvalidSourceInputError):
        safe_fetch_bytes(
            "https://example.com/bad-redir",
            max_bytes=1024,
            deadline_seconds=5.0,
            client=client,
            resolver=lambda host, port: ["93.184.216.34"],
        )


def test_safe_fetch_bytes_enforces_max_bytes_and_http_error():
    def handler(request: httpx.Request) -> httpx.Response:
        if "big" in str(request.url):
            return httpx.Response(200, content=b"x" * 2048)
        return httpx.Response(500, content=b"error")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(InvalidSourceInputError):
        safe_fetch_bytes(
            "https://example.com/big",
            max_bytes=512,
            deadline_seconds=5.0,
            client=client,
            resolver=lambda host, port: ["93.184.216.34"],
        )
    with pytest.raises(SourceFetchError):
        safe_fetch_bytes(
            "https://example.com/err",
            max_bytes=512,
            deadline_seconds=5.0,
            client=client,
            resolver=lambda host, port: ["93.184.216.34"],
        )
