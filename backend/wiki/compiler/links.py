"""FR-08 내부 링크: 기존 위키 제목을 본문에서 찾아 `[[slug|표시제목]]`으로 바꾼다."""

import re

from wiki.sentences import mask_code

LINK = re.compile(r"\[\[([a-z0-9]+(?:-[a-z0-9]+)*)(?:\|([^\[\]|\n]+))?\]\]")
HEADING = re.compile(r"^#{1,6}\s.*$", re.M)
# 마크다운 링크·이미지, URL, 출처 마커 안에 링크를 넣으면 그 표기가 깨진다
UNLINKABLE = re.compile(r"!?\[[^\]\n]*\]\([^)\n]*\)|https?://\S+|\[\^\d+\]")
ALIAS = re.compile(r"^(.+?)\s*\(.+\)$")


def _blank(m: re.Match) -> str:
    return " " * len(m.group())


def _masked(body: str) -> str:
    """제목줄·코드·기존 링크·마크다운 링크·URL·마커를 같은 길이의 공백으로 가린 본문."""
    return LINK.sub(_blank, HEADING.sub(_blank, UNLINKABLE.sub(_blank, mask_code(body))))


def title_terms(title: str) -> list[str]:
    """본문에서 찾을 제목 문자열. "RAG (검색 증강 생성)"이면 괄호 앞 "RAG"도 넣는다."""
    alias = ALIAS.match(title)
    terms = [title, alias.group(1)] if alias else [title]
    return [t for t in terms if len(t) >= 2 and not re.search(r"[\[\]|\n]", t)]


def _word_char(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _find(body: str, masked: str, term: str) -> int:
    """링크로 바꿀 첫 등장 위치. 없으면 -1.

    링크 바로 뒤의 [^n]은 마커로 읽히지 않으므로 "[" 앞의 등장은 건너뛰고,
    영문 제목이 더 긴 영단어의 일부인 경우(JavaScript 안의 Java)도 건너뛴다.
    """
    found = masked.find(term)
    while found >= 0:
        end = found + len(term)
        before, after = masked[found - 1 : found], masked[end : end + 1]
        glued = (_word_char(term[0]) and _word_char(before)) or (
            _word_char(term[-1]) and _word_char(after)
        )
        # 마커는 가려져 있으므로 "[" 여부는 원래 본문에서 본다
        if body[end : end + 1] != "[" and not glued:
            return found
        found = masked.find(term, found + 1)
    return -1


def link_titles(body: str, titles: dict[str, str], self_slug: str) -> str:
    """제목을 문서당 첫 등장 1회만 `[[slug|제목]]`으로 바꾼다.

    `titles`({slug: 제목})에 없는 slug 링크는 표시제목만 남긴다.
    긴 제목을 먼저 찾고, 제목줄·코드·기존 링크 안은 건너뛴다.
    """
    body = LINK.sub(
        lambda m: m.group() if m.group(1) in titles else (m.group(2) or m.group(1)), body
    )
    terms = {}
    for slug, title in titles.items():
        if slug == self_slug:
            continue
        for term in title_terms(title):
            terms.setdefault(term, slug)
    linked = {m.group(1) for m in LINK.finditer(body)}
    for term in sorted(terms, key=len, reverse=True):
        slug = terms[term]
        if slug in linked:
            continue
        found = _find(body, _masked(body), term)
        if found < 0:
            continue
        body = f"{body[:found]}[[{slug}|{term}]]{body[found + len(term) :]}"
        linked.add(slug)
    return body
