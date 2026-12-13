"""단건 입력(텍스트 · URL HTML · PDF) 추출 단위테스트."""

from __future__ import annotations

import io
import time

import pytest
from pypdf import PdfWriter

from collector.exceptions import InvalidSourceInputError
from collector.ingest.extractors import (
    MAX_PDF_PAGES,
    extract_pdf_source,
    extract_text_source,
    extract_url_source,
)
from collector.ingest.security import FetchedResource


def _build_minimal_pdf_bytes(page_texts: list[str]) -> bytes:
    """외부 바이너리 픽스처 없이 pypdf가 읽을 수 있는 최소 유효 PDF 바이트를 생성한다."""
    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font (Helvetica)
    page_obj_ids: list[int] = []
    next_id = 4
    page_entries: list[tuple[int, int, str]] = []
    for text in page_texts:
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_obj_ids.append(page_id)
        page_entries.append((page_id, content_id, text))

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_ids)} >>\nendobj\n".encode()
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for page_id, content_id, text in page_entries:
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\n".encode()
        objects.append(
            (
                f"{page_id} 0 obj\n"
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\n"
                f"endobj\n"
            ).encode()
        )
        objects.append(
            (f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n").encode()
            + stream
            + b"endstream\nendobj\n"
        )

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)

    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode())
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode())
    buf.write(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
        ).encode()
    )
    return buf.getvalue()


def test_extract_text_source_normalizes_lf_and_builds_hash_external_id():
    draft_lf = extract_text_source(title="노트", text="첫 문단\n\n둘째 문단")
    draft_crlf = extract_text_source(title="노트", text="첫 문단\r\n\r\n둘째 문단")

    assert draft_lf.content_hash == draft_crlf.content_hash
    assert draft_lf.external_id == f"text:{draft_lf.content_hash}"
    assert [(c.locator, c.ordinal, c.body_text) for c in draft_lf.chunks] == [
        ("p1", 1, "첫 문단"),
        ("p2", 2, "둘째 문단"),
    ]


def test_extract_url_source_strips_scripts_and_extracts_article_blocks():
    html = """
    <html>
      <head>
        <title>  RRF Guide  </title>
        <style>body { color: red; }</style>
        <script>alert("noise")</script>
      </head>
      <body>
        <nav><p>메뉴 노이즈</p></nav>
        <article>
          <h1>하이브리드 검색에서 RRF</h1>
          <p>RRF는 점수 대신 순위만 사용한다.</p>
          <ul><li>상수 k는 60을 쓴다.</li></ul>
        </article>
      </body>
    </html>
    """

    def fake_fetch(target_url: str) -> FetchedResource:
        return FetchedResource(
            url=target_url,
            content=html.encode("utf-8"),
            content_type="text/html; charset=utf-8",
        )

    draft = extract_url_source(
        url="HTTPS://Example.COM/articles/rrf#top",
        fetcher=fake_fetch,
    )

    assert draft.external_id == "https://example.com/articles/rrf"
    assert draft.original_url == "https://example.com/articles/rrf"
    assert draft.title == "RRF Guide"
    assert "alert" not in draft.body_md
    assert "메뉴 노이즈" not in draft.body_md
    assert "# 하이브리드 검색에서 RRF" in draft.body_md
    assert "RRF는 점수 대신 순위만 사용한다." in draft.body_md
    assert "- 상수 k는 60을 쓴다." in draft.body_md
    assert [c.locator for c in draft.chunks] == ["p1", "p2", "p3"]


def _fetched(body: bytes, content_type: str):
    return lambda target_url: FetchedResource(
        url=target_url, content=body, content_type=content_type
    )


def test_extract_url_source_keeps_parent_text_of_nested_list():
    html = (
        "<html><body><h1>설치 안내</h1><ul>"
        "<li>준비물<ul><li>Python 3.12</li><li>Docker</li></ul></li>"
        "<li><p>문단으로 감싼 항목</p></li>"
        "<li>단독 항목</li></ul></body></html>"
    )

    draft = extract_url_source(
        url="https://example.com/setup", fetcher=_fetched(html.encode(), "text/html")
    )

    # 부모 항목의 글은 남기고, 하위 블록의 글은 한 번만 나온다
    assert [c.body_text for c in draft.chunks] == [
        "# 설치 안내",
        "- 준비물",
        "- Python 3.12",
        "- Docker",
        "문단으로 감싼 항목",
        "- 단독 항목",
    ]


KOREAN_HTML = (
    "<html><head>{meta}<title>한글 제목</title></head>"
    "<body><p>한글 본문입니다. 똠방각하</p></body></html>"
)


@pytest.mark.parametrize(
    ("meta", "content_type", "encoding"),
    [
        # "똠"은 cp949에만 있는 글자라 euc-kr 선언을 cp949로 읽어야 한다
        ("<meta charset='euc-kr'>", "text/html", "cp949"),
        (
            '<meta http-equiv="Content-Type" content="text/html; charset=EUC-KR">',
            "text/html",
            "cp949",
        ),
        ("", "text/html; charset=euc-kr", "cp949"),
        # 응답 헤더의 charset이 meta보다 우선한다
        ("<meta charset='euc-kr'>", "text/html; charset=utf-8", "utf-8"),
        ("", "text/html", "utf-8"),
        # BOM이 선언보다 우선한다(UTF-8로 바꾸며 meta를 못 고친 페이지)
        ("<meta charset='euc-kr'>", "text/html; charset=euc-kr", "utf-8-sig"),
        # meta의 utf-16 선언은 UTF-8로 본다(meta를 ASCII로 읽었으니 UTF-16일 수 없다)
        ("<meta charset='utf-16'>", "text/html", "utf-8"),
        # 모르는 라벨은 브라우저처럼 무시하고 다음 단서(meta, 그다음 UTF-8)로 넘어간다
        ("<meta charset='euc-kr'>", "text/html; charset=utf8mb4", "cp949"),
        ("", "text/html; charset=undefined", "utf-8"),
        ("", "text/html; charset=base64", "utf-8"),
        ("<meta charset='utf8mb4'>", "text/html", "utf-8"),
    ],
)
def test_extract_url_source_decodes_with_declared_charset(meta, content_type, encoding):
    body = KOREAN_HTML.format(meta=meta).encode(encoding)

    draft = extract_url_source(url="https://example.com/ko", fetcher=_fetched(body, content_type))

    assert draft.title == "한글 제목"
    assert draft.body_md == "한글 본문입니다. 똠방각하"


def test_extract_url_source_reads_latin1_label_as_windows_1252():
    body = "<p>\u201csmart\u201d caf\u00e9</p>".encode("cp1252")

    draft = extract_url_source(
        url="https://example.com/en", fetcher=_fetched(body, "text/html; charset=iso-8859-1")
    )

    assert draft.body_md == "\u201csmart\u201d caf\u00e9"


@pytest.mark.parametrize("fffd", ["\ufffd", "&#xFFFD;", "&#0;"])
def test_extract_url_source_keeps_replacement_char_of_a_page_read_without_loss(fffd):
    # 원문에 원래 있던 U+FFFD는 인코딩 오류가 아니다. 사용자가 준 제목도 따지지 않는다
    body = f"<p>깨진 글자 예: {fffd} 표시</p>".encode()

    draft = extract_url_source(
        url="https://example.com/ko",
        title="제목 \ufffd",
        fetcher=_fetched(body, "text/html; charset=utf-8"),
    )

    assert draft.body_md == "깨진 글자 예: \ufffd 표시"
    assert draft.title == "제목 \ufffd"


def test_extract_url_source_ignores_bad_bytes_in_dropped_regions():
    # 버려지는 script·meta의 잘린 바이트 때문에 본문까지 거부하지 않는다
    body = (
        b'<html><head><meta name="description" content="\xed\x95\x9c\xea\xb8">'
        b"<script>var s='\xed\x95';</script></head><body><p>"
        + "본문".encode()
        + b"</p></body></html>"
    )

    draft = extract_url_source(
        url="https://example.com/ko", fetcher=_fetched(body, "text/html; charset=utf-8")
    )

    assert draft.body_md == "본문"


@pytest.mark.parametrize(
    "content_type",
    [
        "text/html",
        "text/plain",
        "text/html; charset=no-such-charset",
        "text/html; charset=undefined",
    ],
)
def test_extract_url_source_rejects_body_it_cannot_decode(content_type):
    # 선언 없는 cp949 본문은 UTF-8로 읽을 수 없다. 깨진 글로 저장하지 않고 거부한다(500이 아님)
    body = "<p>한글 본문</p>".encode("cp949")

    with pytest.raises(InvalidSourceInputError):
        extract_url_source(url="https://example.com/ko", fetcher=_fetched(body, content_type))


def test_extract_url_source_handles_deep_nesting_in_linear_time():
    depth = 3000
    html = "<html><body>" + "<blockquote>t" * depth + "</blockquote>" * depth

    started = time.monotonic()
    draft = extract_url_source(
        url="https://example.com/deep", fetcher=_fetched(html.encode(), "text/html")
    )

    assert len(draft.chunks) == depth
    # 하위 블록마다 서브트리를 다시 훑으면 깊이의 제곱으로 느려져 수십 초가 걸린다
    assert time.monotonic() - started < 5


def test_extract_pdf_source_extracts_multipage_chunks_and_hash_id():
    pdf_bytes = _build_minimal_pdf_bytes(["First page RAG notes", "Second page RRF fusion"])
    draft = extract_pdf_source(title="RAG Paper", pdf_bytes=pdf_bytes)

    assert draft.source_type == "pdf"
    assert draft.external_id == f"pdf:{draft.content_hash}"
    assert len(draft.chunks) == 2
    assert draft.chunks[0].locator == "page:1:p:1"
    assert "First page RAG notes" in draft.chunks[0].body_text
    assert draft.chunks[1].locator == "page:2:p:1"
    assert "Second page RRF fusion" in draft.chunks[1].body_text


def test_extract_pdf_source_rejects_corrupted_empty_encrypted_and_too_many_pages():
    with pytest.raises(InvalidSourceInputError):
        extract_pdf_source(title="손상", pdf_bytes=b"not-a-pdf")

    # 빈 페이지(스캔 전용/텍스트 없음)
    blank_writer = PdfWriter()
    blank_writer.add_blank_page(width=200, height=200)
    blank_buf = io.BytesIO()
    blank_writer.write(blank_buf)
    with pytest.raises(InvalidSourceInputError):
        extract_pdf_source(title="빈 PDF", pdf_bytes=blank_buf.getvalue())

    # 암호화 PDF
    enc_writer = PdfWriter()
    enc_writer.add_blank_page(width=200, height=200)
    enc_writer.encrypt("secret")
    enc_buf = io.BytesIO()
    enc_writer.write(enc_buf)
    with pytest.raises(InvalidSourceInputError):
        extract_pdf_source(title="암호화 PDF", pdf_bytes=enc_buf.getvalue())

    # 페이지 수 상한 초과
    many_writer = PdfWriter()
    for _ in range(MAX_PDF_PAGES + 1):
        many_writer.add_blank_page(width=200, height=200)
    many_buf = io.BytesIO()
    many_writer.write(many_buf)
    with pytest.raises(InvalidSourceInputError):
        extract_pdf_source(title="초과 PDF", pdf_bytes=many_buf.getvalue())
