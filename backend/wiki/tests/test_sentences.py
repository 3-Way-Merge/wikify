import json
import pathlib

import pytest

from wiki.sentences import append_sentence, next_marker_no, parse_markers, remove_sentence

WIKI_DIR = pathlib.Path(__file__).resolve().parents[2] / "seeds" / "wiki"


def _texts(body):
    return [(n, text) for n, text, _, _ in parse_markers(body)]


@pytest.mark.parametrize("path", sorted(WIKI_DIR.glob("*.json")), ids=lambda p: p.stem)
def test_seed_wiki_markers_match_sentences_one_to_one(path):
    wiki = json.loads(path.read_text(encoding="utf-8"))

    parsed = [(f"s{n}", text) for n, text in _texts(wiki["body_md"])]

    assert parsed == [(s["sentence_id"], s["text"]) for s in wiki["sentences"]]


def test_sentence_text_starts_after_previous_marker_and_drops_line_prefix():
    body = "## 개요\n- 첫 문장이다.[^1] 둘째 문장이다.[^2]\n> 인용 문장이다.[^3]"

    assert _texts(body) == [(1, "첫 문장이다."), (2, "둘째 문장이다."), (3, "인용 문장이다.")]


def test_marker_followed_by_spaced_parenthesis_is_recognized():
    assert _texts("값은 500이다.[^1] (2024년 기준)") == [(1, "값은 500이다.")]


@pytest.mark.parametrize(
    "body",
    [
        "링크 [^1](https://example.com) 이다.",
        "[^2]: 각주 정의 줄",
        "연도 [[2024]] 표기",
        "참조 [t][^1] 링크",
        "이스케이프 \\[^1] 표기",
        "코드 `items[^0]` 이다.",
        "```\nx = a[^3]\n```",
        "사용자가 적은 [1]번 메모와 끝에 붙인 번호 [2]",
    ],
)
def test_non_marker_brackets_are_ignored(body):
    assert _texts(body) == []


def test_duplicate_marker_keeps_first_only():
    assert _texts("가 문장.[^1] 나 문장.[^1]") == [(1, "가 문장.")]


BODY = "## 개요\nA 문장이다.[^1]\n\n## 장점\nB 문장이다.[^2]\n\n## 단점\nD 문장이다.[^4]"


@pytest.mark.parametrize(
    ("section", "expected"),
    [
        ("장점", "## 장점\nB 문장이다.[^2] 새 문장.[^5]\n\n## 단점"),
        ("새 섹션", "D 문장이다.[^4]\n\n## 새 섹션\n새 문장.[^5]\n"),
        (None, "D 문장이다.[^4] 새 문장.[^5]\n"),
    ],
)
def test_append_sentence_goes_to_end_of_section_or_new_section(section, expected):
    assert expected in append_sentence(BODY, section, "새 문장.", 5)


def test_append_sentence_fills_empty_section_and_numbers_after_largest():
    assert append_sentence("## 개요\n", "개요", "첫 문장.", 1) == "## 개요\n첫 문장.[^1]\n"
    assert next_marker_no(BODY, ["s1", "s7"]) == 8


def test_indented_code_fence_inside_list_is_masked():
    body = "- 예시 문장이다.[^1]\n  ```python\n  a[^2]\n  ```"

    assert _texts(body) == [(1, "예시 문장이다.")]


@pytest.mark.parametrize(
    "body",
    [
        "## 예제\n설명이다.[^1]\n```sql\nSELECT 1;\n```\n",
        "## 예제\n설명이다.[^1]\n### 세부\n",
        "## 예제\n설명이다.[^1] 출처 없는 덧붙임.",
    ],
)
def test_append_starts_new_paragraph_when_section_does_not_end_with_marker(body):
    result = append_sentence(body, "예제", "새 사실이다.", 2)

    assert "\n\n새 사실이다.[^2]" in result
    assert [n for n, *_ in parse_markers(result)] == [1, 2]


def test_heading_with_hash_in_title_is_matched():
    body = "## C# 기초\n문장이다.[^1]"

    assert (
        append_sentence(body, "C# 기초", "새 문장.", 2) == "## C# 기초\n문장이다.[^1] 새 문장.[^2]"
    )


def test_remove_sentence_keeps_blank_lines_elsewhere():
    body = "## 개요\n지울 문장이다.[^1]\n\n```\na\n\n\nb\n```\n\n남길 문장이다.[^2]"

    result = remove_sentence(body, 1)

    assert "a\n\n\nb" in result
    assert result.startswith("## 개요\n\n```")
