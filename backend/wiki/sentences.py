"""본문의 출처 마커 `[^n]`과 문장 `s{n}`을 잇는 파서 (docs/SPEC.md §4.1-1 출처 마커 규약).

사용자가 적은 `[1]` 같은 글자는 마커가 아니다.
"""

import re

# [t][^1]·\[^1] 은 앞 글자로, [^1]: 각주 정의·[^1](url)·[[^1]] 은 뒤 글자로 제외한다
MARKER = re.compile(r"(?<![\[\]\\])\[\^(\d+)\](?![(\]:])")
# 목록 안의 코드 블록처럼 들여쓴 펜스도 가린다
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[^\n]*$", re.M | re.S)
INLINE_CODE = re.compile(r"`[^`\n]*`")
LINE_PREFIX = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s*)+")


def mask_code(body: str) -> str:
    """코드 블록·인라인 코드를 같은 길이의 공백으로 바꾼다. 오프셋은 원문과 같다."""

    def blank(m: re.Match) -> str:
        return re.sub(r"[^\n]", " ", m.group())

    return INLINE_CODE.sub(blank, FENCE.sub(blank, body))


def parse_markers(body: str) -> list[tuple[int, str, int, int]]:
    """`(n, 문장 텍스트, 텍스트 시작, 마커 끝)` 목록. 같은 번호가 다시 나오면 첫 번째만 쓴다.

    문장은 같은 줄의 직전 마커 끝(없으면 줄 시작, 목록·제목·인용 기호 제외)부터 마커 앞까지다.
    """
    masked = mask_code(body)
    result, seen, segment_start = [], set(), 0
    for m in MARKER.finditer(masked):
        line_start = masked.rfind("\n", 0, m.start()) + 1
        start = max(segment_start, line_start)
        text = body[start : m.start()]
        prefix = LINE_PREFIX.match(text) if start == line_start else None
        if prefix:
            start, text = start + prefix.end(), text[prefix.end() :]
        start += len(text) - len(text.lstrip())
        n = int(m.group(1))
        if n not in seen:
            seen.add(n)
            result.append((n, text.strip(), start, m.end()))
        segment_start = m.end()
    return result


def build_sentences(body: str) -> list[dict]:
    """`sentences_json` 형식. 사용자 편집 여부는 호출한 쪽이 정한다."""
    return [
        {"sentence_id": f"s{n}", "text": text, "user_edited": False}
        for n, text, _, _ in parse_markers(body)
    ]


def carry_sentences(old_sentences: list[dict], body: str) -> list[dict]:
    """직접 편집한 본문의 문장 목록. 기존 `s{n}`이 있는 마커만 남기고 번호는 다시 매기지 않는다.

    텍스트가 바뀐 문장은 `user_edited=True`가 되고, 출처는 호출한 쪽이 문장 ID로 이어받는다.
    """
    old = {s["sentence_id"]: s for s in old_sentences}
    sentences = []
    for n, text, _, _ in parse_markers(body):
        prev = old.get(f"s{n}")
        if prev is not None:
            edited = prev.get("user_edited", False) or text != prev["text"]
            sentences.append({"sentence_id": f"s{n}", "text": text, "user_edited": edited})
    return sentences


# 닫는 #은 앞에 공백이 있을 때만 떼어 낸다 ("C#" 같은 제목을 지키기 위함)
HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$", re.M)


def split_sections(body: str) -> list[tuple[str | None, list[tuple[str, str]]]]:
    """본문을 H2/H3 소제목 구간으로 나누고 각 구간의 `(sentence_id, text)` 목록을 돌려준다."""
    masked = mask_code(body)
    headings = [h for h in HEADING.finditer(masked) if len(h.group(1)) in (2, 3)]
    spans: list[tuple[str | None, int, int]] = []
    first_start = headings[0].start() if headings else len(body)
    if first_start > 0:
        spans.append((None, 0, first_start))
    for i, h in enumerate(headings):
        title = (HEADING.match(body, h.start()) or h).group(2).strip()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
        spans.append((title, h.end(), end))
    markers = parse_markers(body)
    sections: list[tuple[str | None, list[tuple[str, str]]]] = []
    for title, start, end in spans:
        items = [(f"s{n}", text) for n, text, s_start, _ in markers if start <= s_start < end]
        if title is not None or items:
            sections.append((title, items))
    return sections


def next_marker_no(body: str, sentence_ids) -> int:
    """새 출처 마커 번호. 본문 마커와 문장 ID 중 가장 큰 번호 + 1 (지운 번호를 다시 쓰지 않는다)."""
    numbers = [n for n, *_ in parse_markers(body)]
    numbers += [int(sid[1:]) for sid in sentence_ids if sid[1:].isdigit()]
    return max(numbers, default=0) + 1


def append_sentence(body: str, section_title: str | None, text: str, n: int) -> str:
    """`section_title` 소제목(H2/H3) 구간 끝에 `{text}[^n]`을 붙인다.

    구간의 마지막 줄이 출처 마커로 끝나는 문장이면 그 줄에 이어 쓰고, 코드 블록·하위 소제목·
    출처 없는 글로 끝나면 새 단락으로 쓴다. 소제목이 없으면 본문 끝에 `## {section_title}`을
    새로 만들고, 제목을 주지 않으면 본문 끝에 같은 규칙으로 붙인다.
    """
    sentence = f"{text}[^{n}]"
    masked = mask_code(body)
    title = " ".join((section_title or "").split())
    headings = list(HEADING.finditer(masked))
    for i, h in enumerate(headings):
        if not title or " ".join(h.group(2).split()) != title or len(h.group(1)) > 3:
            continue
        level = len(h.group(1))
        end = next((n.start() for n in headings[i + 1 :] if len(n.group(1)) <= level), len(body))
        section = body[h.end() : end].rstrip()
        if not section.strip():
            return f"{body[: h.end()]}\n{sentence}{body[h.end() :]}"
        return _append_at(body, h.end() + len(section), sentence)
    if title:
        return f"{body.rstrip()}\n\n## {title}\n{sentence}\n"
    return _append_at(body.rstrip(), len(body.rstrip()), sentence) + "\n"


def _append_at(body: str, cut: int, sentence: str) -> str:
    same_line = any(end == cut for *_, end in parse_markers(body))
    joint = " " if same_line else "\n\n"
    return f"{body[:cut]}{joint}{sentence}{body[cut:]}"


def sentence_text(body: str, n: int) -> str | None:
    """마커 `[^n]` 문장의 텍스트. 마커가 없거나 인식되지 않으면 None."""
    return next((text for marker, text, *_ in parse_markers(body) if marker == n), None)


def replace_sentence(body: str, n: int, text: str) -> str:
    """마커 `[^n]` 문장의 텍스트를 바꾼다. 마커가 없으면 본문을 그대로 돌려준다."""
    for marker, _, start, end in parse_markers(body):
        if marker == n:
            return f"{body[:start]}{text}[^{n}]{body[end:]}"
    return body


def remove_sentence(body: str, n: int) -> str:
    """마커 `[^n]` 문장을 지운다. 그 줄에 남는 것이 없으면 줄도 지운다."""
    for marker, _, start, end in parse_markers(body):
        if marker != n:
            continue
        line_start = body.rfind("\n", 0, start) + 1
        line_end = body.find("\n", end)
        line_end = len(body) if line_end < 0 else line_end
        left, right = body[line_start:start].rstrip(), body[end:line_end].strip()
        line = f"{left} {right}".rstrip() if left.strip() and right else (left + right).rstrip()
        if not re.fullmatch(r"\s*(?:#{1,6}|[-*+]|\d+[.)]|>)?\s*", line):
            return body[:line_start] + line + body[line_end:]
        body = body[:line_start] + body[line_end + 1 :]
        # 지운 줄 자리에서만 빈 줄을 하나로 줄인다. 코드 블록 등 다른 곳의 빈 줄은 그대로 둔다
        start, end = line_start, line_start
        while start > 0 and body[start - 1] == "\n":
            start -= 1
        while end < len(body) and body[end] == "\n":
            end += 1
        return body[:start] + "\n\n" + body[end:] if end - start > 2 else body
    return body
