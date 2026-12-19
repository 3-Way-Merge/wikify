"""승인 버전과 연결된 인용만 Markdown으로 내보낸다."""

import re
from collections import defaultdict
from urllib.parse import parse_qsl, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from django.db.models import F

from wiki.compiler.links import LINK
from wiki.models import WikiCitation, WikiVersion
from wiki.sentences import mask_code, parse_markers
from wiki.validator.citations import match_quote


def _safe_url(url):
    if not url or any(c in url for c in " <>\r\n\\"):
        return ""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    private_keys = {
        "token",
        "key",
        "signature",
        "sig",
        "auth",
        "access_token",
        "api_key",
        "apikey",
        "expires",
    }
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or any(
            k.lower() in private_keys or k.lower().startswith(("x-amz-", "x-goog-"))
            for k, _ in parse_qsl(parsed.query, keep_blank_values=True)
        )
    ):
        return ""
    return f" · [원문 보기](<{url}>)"


def _text(value):
    return re.sub(r"([\\`*_{}\[\]<>])", r"\\\1", value.replace("\n", " "))


def markdown(version, files):
    body = version.body_md
    for m in reversed(list(LINK.finditer(mask_code(body)))):
        slug, label = m.groups()
        label = label or slug
        link = f"[{label}]({files[slug]})" if slug in files else label
        body = body[: m.start()] + link + body[m.end() :]
    citations = defaultdict(list)
    for c in (
        WikiCitation.objects.filter(wiki_version=version)
        .select_related("source_chunk__source_version__document")
        .order_by("id")
    ):
        citations[c.sentence_id].append(c)
    lines = [f"# {_text(version.wiki_page.title)}", "", body, "", "## 출처", ""]
    for number, *_ in parse_markers(version.body_md):
        if not citations[f"s{number}"]:
            raise ValueError("본문 마커에 대응하는 출처가 없습니다.")
        for c in citations[f"s{number}"]:
            chunk = c.source_chunk
            source = chunk.source_version
            doc = source.document
            if match_quote(c.quote_text, chunk.body_text) is None:
                raise ValueError("인용 불일치")
            location = chunk.locator
            if doc.source_type == "local_file":
                location = f"문단 {chunk.ordinal}"
            lines.extend(
                [
                    f"### [{number}] {_text(doc.title)} · v{source.version_no} · {_text(location)}"
                    + _safe_url(doc.original_url),
                    "",
                    "> " + _text(c.quote_text),
                    "",
                ]
            )
    result = "\n".join(lines)
    for url in re.findall(r"https?://[^\s<>)]+", result):
        if not _safe_url(url):
            raise ValueError("비공개 링크가 포함되었습니다.")
    if re.search(
        r"(?i)file://|(?:^|[\s(\x60])(?:[a-z]:[\\/]|/(?:Users|home|private|tmp|var|Volumes|opt|etc|mnt|root)/)",
        result,
    ):
        raise ValueError("로컬 경로가 포함되었습니다.")
    return result


def export_wiki(stream, page_id=None):
    versions = (
        WikiVersion.objects.filter(version_no=F("wiki_page__current_version_no"))
        .select_related("wiki_page")
        .order_by("wiki_page__slug")
    )
    if page_id:
        stream.write(markdown(versions.get(wiki_page_id=page_id), {}).encode())
        return
    # UUID 파일명은 운영체제 예약어와 사용자 제목의 경로 문자를 피한다.
    versions = list(versions)
    files = {v.wiki_page.slug: f"{v.wiki_page_id}.md" for v in versions}
    index = ["# Wikify", ""]
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as vault:
        for version in versions:
            page = version.wiki_page
            path = "pages/" + files[page.slug]
            index.append(f"- [{_text(page.title)}]({path})")
            vault.writestr(path, markdown(version, files))
        vault.writestr("index.md", "\n".join(index) + "\n")
