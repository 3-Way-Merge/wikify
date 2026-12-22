"""LLM 출력의 출처 코드 검증 (AGENTS.md §7.3, docs/SPEC.md §8.1 인용 일치 규칙)."""

import re
import unicodedata
from functools import lru_cache

from wiki.compiler.output import CompileOutput
from wiki.sentences import mask_code, parse_markers

MIN_QUOTE_LEN = 10
_QUOTES = str.maketrans({"\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'"})
_INNER_TOKEN = re.compile(r"(\*\*|__|~~|`|(?<!\s)\*|\*(?!\s))|(\s+)|(.)", re.S)
_TOKEN = re.compile(
    r"(?<!!)\[(?P<label>[^\[\]\n]+)\]\([^)\n]+\)"
    r"|(?P<markup>\*\*|__|~~|`|(?<!\s)\*|\*(?!\s))"
    r"|(?P<space>\s+)"
    r"|(?P<char>.)",
    re.S,
)
# 링크를 줄이지 않는 비교용: URL이나 링크 문법 일부를 그대로 인용한 경우
_RAW_TOKEN = re.compile(
    r"(?P<markup>\*\*|__|~~|`|(?<!\s)\*|\*(?!\s))|(?P<space>\s+)|(?P<char>.)", re.S
)
ADJACENT_MARKERS = re.compile(r"(?<![\[\]\\])\[\^(\d+)\]((?:\[\^\d+\](?![(\]:]))+)")
TABLE_SEP = re.compile(r"\s*\|?(?:\s*:?-{1,}:?\s*\|)+\s*(?::?-{1,}:?\s*\|?)?\s*")

_ERROR_RULES = (
    ("quote_text가 청크", "quote_mismatch"),
    ("없는 source_chunk_id", "unknown_chunk"),
    ("마커로 끝나지 않는 줄", "uncited_line"),
    ("출처 마커 [^n]이 없습니다", "no_markers"),
    ("사용자가 고친 문장을 글자 그대로 남기지 않았습니다", "dropped_user_edit"),
    ("후보 문서가 아닙니다", "non_candidate_slug"),
    ("후보 문서에 없는 sentence_id", "unknown_sentence_id"),
    ("해당하는 문장", "marker_mismatch"),
    ("해당하는 본문 마커", "marker_mismatch"),
    ("sentence_id가 중복", "duplicate_sentence_id"),
    ("로 끝나면 출처 마커가 인식되지", "trailing_bracket_text"),
    ("citations가 없습니다", "missing_citations"),
    ("text가 비었습니다", "empty_text"),
    ("add·replace·delete 중 하나가 아닙니다", "invalid_op"),
    ("대상 문서 slug", "wrong_slug"),
    ("slug가 중복됩니다", "duplicate_slug"),
)


# 원문 청크마다 인용문을 모두 대조하면 같은 청크를 인용문 수만큼 다시 정규화한다. 그 비용이 쓰기
# 트랜잭션 안에서 SQLite 잠금 대기(5초)를 넘긴다
@lru_cache(maxsize=256)
def _normalize(
    text: str, token: re.Pattern = _TOKEN
) -> tuple[str, list[int], list[tuple[int, int] | None]]:
    """정규화한 문자열, NFC 원문 위치, 각 글자가 속한 마크다운 링크 범위."""
    chars: list[str] = []
    positions: list[int] = []
    link_spans: list[tuple[int, int] | None] = []
    for m in token.finditer(text):
        label = m.groupdict().get("label")
        if label is not None:
            base = m.start("label")
            span = (m.start(), m.end())
            for inner in _INNER_TOKEN.finditer(label):
                if inner.group(1):
                    continue
                if inner.group(2):
                    if chars and chars[-1] != " ":
                        chars.append(" ")
                        positions.append(base + inner.start())
                        link_spans.append(span)
                    continue
                chars.append(inner.group(3).translate(_QUOTES))
                positions.append(base + inner.start())
                link_spans.append(span)
            continue
        if m.group("markup") is not None:
            continue
        if m.group("space") is not None:
            if chars and chars[-1] != " ":
                chars.append(" ")
                positions.append(m.start())
                link_spans.append(None)
            continue
        chars.append(m.group("char").translate(_QUOTES))
        positions.append(m.start())
        link_spans.append(None)
    while chars and chars[-1] == " ":
        chars.pop()
        positions.pop()
        link_spans.pop()
    return "".join(chars), positions, link_spans


def match_quote(quote: str, body_text: str) -> str | None:
    """인용문이 원문에 있으면 NFC 정규화 원문에서 잘라낸 그 구간을, 없거나 너무 짧으면 None."""
    quote = unicodedata.normalize("NFC", quote)
    body = unicodedata.normalize("NFC", body_text)
    # 링크를 표시 글자로 줄인 비교가 실패하면 줄이지 않고 다시 본다
    # (URL이나 링크 문법 일부를 그대로 인용한 기존 저장분)
    for token in (_TOKEN, _RAW_TOKEN):
        span = _find_quote(quote, body, token)
        if span is not None:
            return span
    return None


def _find_quote(quote: str, body: str, token: re.Pattern) -> str | None:
    needle = _normalize(quote, token)[0]
    if not needle:
        return None
    haystack, positions, link_spans = _normalize(body, token)
    if not haystack:
        return None
    if len(haystack) < MIN_QUOTE_LEN:
        if needle != haystack or not any(ch.isalnum() for ch in needle):
            return None
    elif len(needle) < MIN_QUOTE_LEN:
        return None
    found = haystack.find(needle)
    if found < 0:
        return None
    last = found + len(needle) - 1
    start, end = positions[found], positions[last] + 1
    first_link, last_link = link_spans[found], link_spans[last]
    # 링크 경계 한쪽만 걸리면 잘린 마크다운 링크가 저장되므로, 재검증 가능하도록 링크 전체로 넓힌다
    if first_link is not None and first_link != last_link:
        start = first_link[0]
    if last_link is not None and last_link != first_link:
        end = last_link[1]
    return body[start:end]


SKIPPED_LINE = re.compile(r"\s*(?:#{1,6}\s.*|\|?[\s:|-]+\|?|(?:-{3,}|\*{3,}|_{3,}))?\s*")


def uncited_lines(body: str) -> list[str]:
    """소제목·빈 줄·코드·표 헤더·표 구분선이 아닌데 출처 마커로 끝나지 않는 줄."""
    masked = mask_code(body)
    ends = {end for *_, end in parse_markers(body)}
    lines = masked.split("\n")
    result, offset = [], 0
    for i, line in enumerate(lines):
        content_end = offset + len(line.rstrip(" \t|"))
        is_table_header = (
            "|" in line and i + 1 < len(lines) and bool(TABLE_SEP.fullmatch(lines[i + 1]))
        )
        if not SKIPPED_LINE.fullmatch(line) and not is_table_header and content_end not in ends:
            result.append(body[offset : offset + len(line)].strip())
        offset += len(line) + 1
    return result


def _collapse_adjacent_markers(page: CompileOutput) -> None:
    """`[^1][^2]`처럼 붙은 마커를 `[^1]`로 합치고, 흡수된 문장의 출처를 첫 문장에 모은다."""
    matches = list(ADJACENT_MARKERS.finditer(mask_code(page.body_md)))
    if not matches:
        return
    merges: list[tuple[str, list[str]]] = []
    body = page.body_md
    for m in reversed(matches):
        keep_n = m.group(1)
        extras = re.findall(r"\[\^(\d+)\]", m.group(2))
        body = f"{body[: m.start()]}[^{keep_n}]{body[m.end() :]}"
        merges.append((f"s{keep_n}", [f"s{n}" for n in extras]))
    page.body_md = body
    by_id = {s.sentence_id: s for s in page.sentences}
    if len(by_id) != len(page.sentences):
        return
    absorbed: set[str] = set()
    for keep_sid, drop_sids in reversed(merges):
        target = by_id.get(keep_sid)
        if target is None:
            continue
        seen_cites = {(str(c.source_chunk_id), c.quote_text) for c in target.citations}
        for drop_sid in drop_sids:
            if drop_sid == keep_sid or drop_sid not in by_id:
                continue
            for cite in by_id[drop_sid].citations:
                key = (str(cite.source_chunk_id), cite.quote_text)
                if key not in seen_cites:
                    target.citations.append(cite)
                    seen_cites.add(key)
            absorbed.add(drop_sid)
    remaining_markers = {f"s{n}" for n, *_ in parse_markers(page.body_md)}
    drop_ids = absorbed - remaining_markers
    if drop_ids:
        page.sentences = [s for s in page.sentences if s.sentence_id not in drop_ids]


def summarize_errors(errors: list[str]) -> dict[str, int]:
    """검증 오류를 원문·인용문 없는 고정 규칙 코드별 개수로 집계한다."""
    counts: dict[str, int] = {}
    for error in errors:
        code = next((rule for needle, rule in _ERROR_RULES if needle in error), "schema_or_other")
        counts[code] = counts.get(code, 0) + 1
    return dict(sorted(counts.items()))


def verify_page(
    page: CompileOutput,
    chunk_texts: dict[str, str],
    id_to_alias: dict[str, str] | None = None,
) -> list[str]:
    """출처 오류 목록. 통과한 인용의 `quote_text`는 원문 구간으로 바꿔 둔다.

    `chunk_texts`는 이번 입력 원문의 청크(`{chunk_id: body_text}`)다.
    """
    _collapse_adjacent_markers(page)
    errors = []
    markers = {f"s{n}" for n, *_ in parse_markers(page.body_md)}
    if not markers:
        errors.append("본문에 출처 마커 [^n]이 없습니다. 모든 문장 끝에 [^1] 형식으로 붙입니다.")
    for line in uncited_lines(page.body_md):
        errors.append(f"출처 마커로 끝나지 않는 줄이 있습니다: {line[:40]}")
    sentence_ids = [s.sentence_id for s in page.sentences]
    for missing in sorted(markers - set(sentence_ids)):
        errors.append(f"본문 마커 [^{missing[1:]}]에 해당하는 문장 {missing}이 없습니다.")
    for extra in sorted(set(sentence_ids) - markers):
        errors.append(f"문장 {extra}에 해당하는 본문 마커가 없습니다.")
    if len(sentence_ids) != len(set(sentence_ids)):
        errors.append("sentence_id가 중복됩니다.")
    for sentence in page.sentences:
        for citation in sentence.citations:
            chunk_id = str(citation.source_chunk_id)
            if chunk_id not in chunk_texts:
                errors.append(
                    f"{sentence.sentence_id}: 입력 원문에 없는 source_chunk_id {chunk_id}"
                )
                continue
            span = match_quote(citation.quote_text, chunk_texts[chunk_id])
            if span is None:
                label = id_to_alias.get(chunk_id, chunk_id) if id_to_alias else chunk_id
                errors.append(f"{sentence.sentence_id}: quote_text가 청크 {label} 본문과 다릅니다.")
            else:
                citation.quote_text = span
    return errors
