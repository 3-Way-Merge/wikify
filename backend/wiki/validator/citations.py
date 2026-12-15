"""LLM 출력의 출처 코드 검증 (AGENTS.md §7.3, docs/SPEC.md §8.1 인용 일치 규칙)."""

import re
import unicodedata

from wiki.compiler.output import CompileOutput
from wiki.sentences import mask_code, parse_markers

MIN_QUOTE_LEN = 10
_QUOTES = str.maketrans({"\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'"})
_TOKEN = re.compile(r"(\*\*|__|`)|(\s+)|(.)", re.S)


def _normalize(text: str) -> tuple[str, list[int]]:
    """정규화한 문자열과, 그 글자마다 NFC 원문에서의 위치."""
    chars, positions = [], []
    for m in _TOKEN.finditer(text):
        if m.group(1):
            continue
        if m.group(2):
            if chars and chars[-1] != " ":
                chars.append(" ")
                positions.append(m.start())
            continue
        chars.append(m.group(3).translate(_QUOTES))
        positions.append(m.start())
    return "".join(chars), positions


def match_quote(quote: str, body_text: str) -> str | None:
    """인용문이 원문에 있으면 NFC 정규화 원문에서 잘라낸 그 구간을, 없거나 너무 짧으면 None."""
    needle = _normalize(unicodedata.normalize("NFC", quote))[0].strip()
    if len(needle) < MIN_QUOTE_LEN:
        return None
    body = unicodedata.normalize("NFC", body_text)
    haystack, positions = _normalize(body)
    found = haystack.find(needle)
    if found < 0:
        return None
    start, end = positions[found], positions[found + len(needle) - 1] + 1
    return body[start:end]


SKIPPED_LINE = re.compile(r"\s*(?:#{1,6}\s.*|\|?[\s:|-]+\|?|(?:-{3,}|\*{3,}|_{3,}))?\s*")


def uncited_lines(body: str) -> list[str]:
    """소제목·빈 줄·코드·표 구분선이 아닌데 출처 마커로 끝나지 않는 줄."""
    masked = mask_code(body)
    ends = {end for *_, end in parse_markers(body)}
    result, offset = [], 0
    for line in masked.split("\n"):
        content_end = offset + len(line.rstrip(" \t|"))
        if not SKIPPED_LINE.fullmatch(line) and content_end not in ends:
            result.append(body[offset : offset + len(line)].strip())
        offset += len(line) + 1
    return result


def verify_page(page: CompileOutput, chunk_texts: dict[str, str]) -> list[str]:
    """출처 오류 목록. 통과한 인용의 `quote_text`는 원문 구간으로 바꿔 둔다.

    `chunk_texts`는 이번 입력 원문의 청크(`{chunk_id: body_text}`)다.
    """
    errors = []
    markers = {f"s{n}" for n, *_ in parse_markers(page.body_md)}
    if not markers:
        errors.append("본문에 출처 마커 [n]이 없습니다. 모든 문장에 출처가 필요합니다.")
    for line in uncited_lines(page.body_md):
        errors.append(f"출처 마커로 끝나지 않는 줄이 있습니다: {line[:40]}")
    sentence_ids = [s.sentence_id for s in page.sentences]
    for missing in sorted(markers - set(sentence_ids)):
        errors.append(f"본문 마커 [{missing[1:]}]에 해당하는 문장 {missing}이 없습니다.")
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
                errors.append(
                    f"{sentence.sentence_id}: quote_text가 청크 {chunk_id} 본문과 다릅니다."
                )
            else:
                citation.quote_text = span
    return errors
