"""단건 입력(텍스트 · URL HTML · PDF) 본문 추출 및 청크 분할기."""

from __future__ import annotations

import codecs
import email.message
import io
import re
from collections.abc import Callable

from bs4 import BeautifulSoup, Tag
from bs4.dammit import EncodingDetector
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from collector.exceptions import InvalidSourceInputError
from collector.ingest.normalization import (
    compute_content_hash,
    normalize_newlines,
    normalize_url,
)
from collector.ingest.security import FetchedResource, safe_fetch_bytes
from collector.ingest.types import ChunkDraft, SourceIngestDraft
from collector.models import SourceDocument

MAX_TEXT_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_URL_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_PDF_BYTES = 5 * 1024 * 1024  # 5 MiB
MAX_PDF_PAGES = 20
URL_FETCH_DEADLINE_SECONDS = 5.0

_STRIP_TAGS = ("script", "style", "noscript", "svg", "iframe", "template")
_BLOCK_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre", "tr")
_BOM_CODECS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
# 브라우저(WHATWG Encoding 표준)처럼 레거시 라벨은 실제로 쓰이는 상위 집합으로 읽는다
_SUPERSET_CODECS = {
    "euc_kr": "cp949",
    "iso8859-1": "cp1252",
    "ascii": "cp1252",
    "gb2312": "gbk",
    "shift_jis": "cp932",
}
_HEADING_LEVELS = {"h1": "#", "h2": "##", "h3": "###", "h4": "####", "h5": "#####", "h6": "######"}

ResourceFetcher = Callable[[str], FetchedResource]


def split_paragraphs_to_chunks(
    body_md: str, *, locator_prefix: str = "p"
) -> tuple[ChunkDraft, ...]:
    """빈 줄 기준으로 문단을 분리해 결정론적 locator(p1, p2, ...) 청크를 생성한다."""
    normalized = normalize_newlines(body_md)
    parts = [part.strip() for part in re.split(r"\n\s*\n", normalized) if part.strip()]
    return tuple(
        ChunkDraft(
            locator=f"{locator_prefix}{ordinal}",
            body_text=part,
            ordinal=ordinal,
        )
        for ordinal, part in enumerate(parts, start=1)
    )


def extract_text_source(*, title: str, text: str) -> SourceIngestDraft:
    """직접 입력 텍스트를 LF 정규화·해시·문단 청크로 변환한다."""
    clean_title = title.strip()
    if not clean_title:
        raise InvalidSourceInputError("제목은 비어 있을 수 없습니다.")

    normalized = normalize_newlines(text)
    if not normalized.strip():
        raise InvalidSourceInputError("텍스트 본문은 비어 있을 수 없습니다.")
    if len(normalized.encode("utf-8")) > MAX_TEXT_BYTES:
        raise InvalidSourceInputError("텍스트 크기가 허용 상한(1MiB)을 초과했습니다.")

    content_hash = compute_content_hash(normalized)
    chunks = split_paragraphs_to_chunks(normalized)
    return SourceIngestDraft(
        source_type=SourceDocument.SourceType.TEXT,
        external_id=f"text:{content_hash}",
        title=clean_title,
        original_url=None,
        body_md=normalized,
        content_hash=content_hash,
        chunks=chunks,
        metadata_json={"chunk_count": len(chunks)},
    )


def _own_text(element: Tag) -> str:
    """하위 블록에 든 글을 뺀, 이 블록이 직접 가진 글. 하위 블록은 따로 추출된다."""
    own: list[str] = []
    stack = list(reversed(element.contents))
    while stack:
        node = stack.pop()
        if isinstance(node, Tag):
            # 하위 블록 안으로 내려가지 않아, 글마다 가장 가까운 블록 한 곳에서만 읽힌다(선형 시간)
            if node.name not in _BLOCK_TAGS:
                stack.extend(reversed(node.contents))
        elif type(node) in element.interesting_string_types:  # get_text()와 같은 글 종류
            own.append(node)
    return " ".join(" ".join(own).split())


def _text_codec(label: str | None) -> str | None:
    """charset 라벨을 글자용 코덱 이름으로 바꾼다. 모르는 라벨은 브라우저처럼 무시한다(None)."""
    if not label:
        return None
    try:
        name = codecs.lookup(label).name
        # 빈 바이트는 검사를 건너뛰므로 NUL로 시험한다: base64 같은 비글자 코덱은 LookupError,
        # 'undefined' 코덱은 UnicodeError(ValueError)를 낸다
        b"\0\0\0\0".decode(name)
    except (LookupError, ValueError):  # ValueError는 NUL이 든 라벨에서도 난다
        return None
    return name


def _decode_body(resource: FetchedResource, *, is_html: bool) -> tuple[str, bool]:
    """BOM, 응답 헤더, (HTML이면) meta 순으로 정한 charset으로 읽고, 정하지 못하면 UTF-8로 읽는다.

    (글, 손실 여부)를 돌려준다. 읽을 수 없는 바이트는 대체 문자(U+FFFD)로 남긴다. 추출해 버리는
    영역(script 등)의 잡음 때문에 페이지 전체를 거부하지 않도록, 거부는 남긴 글을 보고 정한다.
    """
    content = resource.content
    header = email.message.Message()
    header["content-type"] = resource.content_type
    codec = next((name for bom, name in _BOM_CODECS if content.startswith(bom)), None)
    codec = codec or _text_codec(header.get_content_charset())
    if codec is None and is_html:
        codec = _text_codec(EncodingDetector.find_declared_encoding(content, is_html=True))
        # meta를 ASCII로 읽어 낸 문서는 UTF-16일 수 없으므로 UTF-8로 본다(WHATWG)
        if codec in ("utf-16", "utf-16-le", "utf-16-be"):
            codec = "utf-8"
    codec = codec or "utf-8"
    codec = _SUPERSET_CODECS.get(codec, codec)
    try:
        return content.decode(codec), False
    except UnicodeDecodeError:
        return content.decode(codec, errors="replace"), True


def _extract_html_title_and_blocks(html_text: str) -> tuple[str | None, list[str]]:
    soup = BeautifulSoup(html_text, "html.parser")

    html_title: str | None = None
    if soup.title and soup.title.string:
        candidate = " ".join(soup.title.string.split()).strip()
        if candidate:
            html_title = candidate

    for tag in soup.find_all(_STRIP_TAGS):
        tag.decompose()

    root: Tag | BeautifulSoup = soup.find("article") or soup.find("main") or soup.body or soup

    blocks: list[str] = []
    for element in root.find_all(_BLOCK_TAGS):
        # 하위 블록(예: li 안의 ul·p)은 따로 추출되므로, 하위 블록이 있으면 자기 글만 낸다
        has_nested = element.name != "tr" and element.find(_BLOCK_TAGS) is not None

        if element.name == "pre" and not has_nested:
            code_text = normalize_newlines(element.get_text())
            if code_text.strip():
                blocks.append(f"```\n{code_text}\n```")
            continue

        if element.name == "tr":
            cells = [
                " ".join(cell.get_text(" ", strip=True).split())
                for cell in element.find_all(["th", "td"])
            ]
            row_text = " | ".join(cell for cell in cells if cell)
            if row_text:
                blocks.append(row_text)
            continue

        if has_nested:
            text = _own_text(element)
        else:
            text = " ".join(element.get_text(" ", strip=True).split()).strip()
        if not text:
            continue

        if element.name in _HEADING_LEVELS:
            blocks.append(f"{_HEADING_LEVELS[element.name]} {text}")
        elif element.name == "li":
            blocks.append(f"- {text}")
        elif element.name == "blockquote":
            blocks.append(f"> {text}")
        else:
            blocks.append(text)

    if not blocks:
        fallback = normalize_newlines(root.get_text("\n"))
        blocks = [line.strip() for line in fallback.splitlines() if line.strip()]

    return html_title, blocks


def extract_url_source(
    *,
    url: str,
    title: str | None = None,
    fetcher: ResourceFetcher | None = None,
) -> SourceIngestDraft:
    """외부 URL을 SSRF 방어 조회한 뒤 HTML/평문에서 본문과 청크를 추출한다."""
    normalized_url = normalize_url(url)
    fetch_fn = fetcher or (
        lambda target: safe_fetch_bytes(
            target,
            max_bytes=MAX_URL_BYTES,
            deadline_seconds=URL_FETCH_DEADLINE_SECONDS,
        )
    )
    resource = fetch_fn(normalized_url)
    mime = resource.content_type.split(";", 1)[0].strip().lower()

    if mime == "application/pdf":
        return extract_pdf_source(
            title=(title or normalized_url).strip(),
            pdf_bytes=resource.content,
            source_type=SourceDocument.SourceType.URL,
            external_id=normalized_url,
            original_url=normalized_url,
        )

    decoded, lossy = _decode_body(resource, is_html=mime != "text/plain")
    if mime == "text/plain":
        normalized_body = normalize_newlines(decoded)
        extracted_title = (title or "").strip() or normalized_url
        chunks = split_paragraphs_to_chunks(normalized_body)
        if not chunks:
            raise InvalidSourceInputError("URL에서 추출할 수 있는 텍스트가 없습니다.")
        body_md = normalized_body
        decoded_kept = body_md
    else:
        html_title, blocks = _extract_html_title_and_blocks(decoded)
        if not blocks:
            raise InvalidSourceInputError("URL에서 추출할 수 있는 본문이 없습니다.")
        extracted_title = (title or "").strip() or html_title or normalized_url
        body_md = normalize_newlines("\n\n".join(blocks))
        decoded_kept = body_md if (title or "").strip() else f"{body_md}{html_title or ''}"
        chunks = tuple(
            ChunkDraft(locator=f"p{ordinal}", body_text=block, ordinal=ordinal)
            for ordinal, block in enumerate(blocks, start=1)
        )

    # 읽지 못한 바이트가 원문에서 가져와 남길 글에 들어갔으면 깨진 글이므로 저장하지 않는다.
    # 손실 없이 읽은 페이지의 U+FFFD(문자 그대로·&#xFFFD;)와 사용자가 준 제목은 따지지 않는다
    if lossy and "\ufffd" in decoded_kept:
        raise InvalidSourceInputError("원문의 문자 인코딩을 해석할 수 없습니다.")

    content_hash = compute_content_hash(body_md)
    return SourceIngestDraft(
        source_type=SourceDocument.SourceType.URL,
        external_id=normalized_url,
        title=extracted_title,
        original_url=normalized_url,
        body_md=body_md,
        content_hash=content_hash,
        chunks=chunks,
        metadata_json={
            "content_type": mime or "text/html",
            "chunk_count": len(chunks),
        },
    )


def extract_pdf_source(
    *,
    title: str,
    pdf_bytes: bytes,
    source_type: str = SourceDocument.SourceType.PDF,
    external_id: str | None = None,
    original_url: str | None = None,
) -> SourceIngestDraft:
    """PDF 바이트에서 페이지·문단 단위 텍스트와 청크(page:{n}:p:{m})를 추출한다."""
    clean_title = title.strip()
    if not clean_title:
        raise InvalidSourceInputError("제목은 비어 있을 수 없습니다.")
    if not pdf_bytes:
        raise InvalidSourceInputError("비어 있는 PDF 파일입니다.")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise InvalidSourceInputError("PDF 파일 크기가 허용 상한(5MiB)을 초과했습니다.")

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except (PdfReadError, Exception) as exc:
        raise InvalidSourceInputError("손상되었거나 읽을 수 없는 PDF 파일입니다.") from exc

    if reader.is_encrypted:
        raise InvalidSourceInputError("암호화된 PDF 파일은 지원하지 않습니다.")

    page_count = len(reader.pages)
    if page_count == 0:
        raise InvalidSourceInputError("페이지가 없는 PDF 파일입니다.")
    if page_count > MAX_PDF_PAGES:
        raise InvalidSourceInputError(f"PDF 페이지 수는 최대 {MAX_PDF_PAGES}페이지까지 지원합니다.")

    chunks: list[ChunkDraft] = []
    body_parts: list[str] = []
    ordinal = 0

    for page_no, page in enumerate(reader.pages, start=1):
        try:
            raw_text = page.extract_text() or ""
        except Exception as exc:
            raise InvalidSourceInputError("PDF 텍스트 추출 중 오류가 발생했습니다.") from exc

        normalized_page = normalize_newlines(raw_text)
        paragraphs = [
            part.strip() for part in re.split(r"\n\s*\n", normalized_page) if part.strip()
        ]
        for para_no, para in enumerate(paragraphs, start=1):
            ordinal += 1
            chunks.append(
                ChunkDraft(
                    locator=f"page:{page_no}:p:{para_no}",
                    body_text=para,
                    ordinal=ordinal,
                )
            )
            body_parts.append(para)

    if not chunks:
        raise InvalidSourceInputError(
            "PDF에서 텍스트를 추출하지 못했습니다. 스캔 전용 PDF는 현재 지원하지 않습니다."
        )

    body_md = normalize_newlines("\n\n".join(body_parts))
    content_hash = compute_content_hash(body_md)
    resolved_external_id = external_id or f"pdf:{content_hash}"

    return SourceIngestDraft(
        source_type=source_type,
        external_id=resolved_external_id,
        title=clean_title,
        original_url=original_url,
        body_md=body_md,
        content_hash=content_hash,
        chunks=tuple(chunks),
        metadata_json={
            "page_count": page_count,
            "chunk_count": len(chunks),
        },
    )
