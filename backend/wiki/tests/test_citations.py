import json
import pathlib
import unicodedata
import uuid

import pytest

from wiki.compiler.output import CompileOutput
from wiki.validator.citations import match_quote, summarize_errors, uncited_lines, verify_page

SEEDS = pathlib.Path(__file__).resolve().parents[2] / "seeds"
CHUNK = "RAG는 외부 문서에서 관련 내용을 찾는다. 권장 청크 크기는 500토큰이다."


def _seed_chunk_texts():
    fixture = json.loads((SEEDS / "demo.json").read_text(encoding="utf-8"))
    return {
        row["pk"]: row["fields"]["body_text"]
        for row in fixture
        if row["model"] == "collector.sourcechunk"
    }


def _page(quote, chunk_id):
    return CompileOutput.model_validate(
        {
            "title": "RAG",
            "slug": "rag",
            "change_summary": "생성",
            "body_md": "## 개요\n권장 청크 크기는 500토큰이다.[^1]",
            "sentences": [
                {
                    "sentence_id": "s1",
                    "text": "권장 청크 크기는 500토큰이다.",
                    "citations": [{"source_chunk_id": chunk_id, "quote_text": quote}],
                }
            ],
        }
    )


@pytest.mark.parametrize("path", sorted((SEEDS / "wiki").glob("*.json")), ids=lambda p: p.stem)
def test_seed_wiki_citations_pass(path):
    page = CompileOutput.model_validate_json(path.read_text(encoding="utf-8"))

    assert verify_page(page, _seed_chunk_texts()) == []


def test_quote_matches_across_whitespace_and_markup_and_stores_original_span():
    body = "권장 청크\n크기는 **500토큰**이다."

    assert match_quote("권장 청크 크기는 500토큰이다.", body) == body


@pytest.mark.parametrize(
    "quote",
    ["권장 청크 크기는 200토큰이다.", "500토큰이다.", "원문에 전혀 없는 문장입니다만 길어요."],
)
def test_changed_short_or_missing_quote_is_rejected(quote):
    assert match_quote(quote, CHUNK) is None


def test_verify_page_rejects_forged_quote_and_unknown_chunk():
    chunk_id = str(uuid.uuid4())

    forged = verify_page(_page("권장 청크 크기는 200토큰이다.", chunk_id), {chunk_id: CHUNK})
    unknown = verify_page(_page("권장 청크 크기는 500토큰이다.", str(uuid.uuid4())), {})

    assert forged and "본문과 다릅니다" in forged[0]
    assert unknown and "없는 source_chunk_id" in unknown[0]


def test_verify_page_rejects_marker_without_sentence():
    chunk_id = str(uuid.uuid4())
    page = _page("권장 청크 크기는 500토큰이다.", chunk_id)
    page.body_md += " 추가 문장.[^2]"

    assert verify_page(page, {chunk_id: CHUNK}) == ["본문 마커 [^2]에 해당하는 문장 s2이 없습니다."]


def test_page_without_any_marker_or_with_uncited_line_is_rejected():
    chunk_id = str(uuid.uuid4())
    empty = _page("권장 청크 크기는 500토큰이다.", chunk_id)
    empty.body_md, empty.sentences = "## 개요\n출처 없는 사실 서술이다.", []
    uncited = _page("권장 청크 크기는 500토큰이다.", chunk_id)
    uncited.body_md += "\n출처 없이 덧붙인 문장이다."

    assert any("출처 마커 [^n]이 없습니다" in e for e in verify_page(empty, {chunk_id: CHUNK}))
    assert any("마커로 끝나지 않는 줄" in e for e in verify_page(uncited, {chunk_id: CHUNK}))


def test_quote_in_nfd_text_matches_after_nfc_normalization():
    body = unicodedata.normalize("NFD", CHUNK)

    span = match_quote("권장 청크 크기는 500토큰이다.", body)

    assert span == "권장 청크 크기는 500토큰이다."


@pytest.mark.parametrize(
    ("body", "quote", "expected"),
    [
        (
            "자세한 내용은 [공식 문서 안내](https://example.com)를 참고하세요.",
            "내용은 공식 문서 안내를 참고하세요.",
            "내용은 [공식 문서 안내](https://example.com)를 참고하세요.",
        ),
        (
            "자세한 내용은 [공식 문서 안내](https://example.com)를 참고하세요.",
            "자세한 내용은 공식 문서",
            "자세한 내용은 [공식 문서 안내](https://example.com)",
        ),
        (
            "자세한 내용은 [공식 문서 안내](https://example.com)를 참고하세요.",
            "문서 안내를 참고하세요.",
            "[공식 문서 안내](https://example.com)를 참고하세요.",
        ),
        (
            "참고: [아주 긴 공식 문서 안내 링크](https://example.com).",
            "아주 긴 공식 문서 안내 링크",
            "아주 긴 공식 문서 안내 링크",
        ),
    ],
)
def test_quote_matches_markdown_links_and_stays_idempotent(body, quote, expected):
    span = match_quote(quote, body)

    assert span == expected
    assert span in body
    assert match_quote(span, body) == span


@pytest.mark.parametrize(
    "quote",
    [
        "https://example.com/docs/install-guide",
        "가이드](https://example.com/docs/install-guide) 문서를",
    ],
)
def test_quote_of_link_url_or_partial_link_syntax_still_matches(quote):
    body = "설치 방법은 [공식 가이드](https://example.com/docs/install-guide) 문서를 참고한다."

    assert match_quote(quote, body) == quote
    assert match_quote("https://evil.example/docs/install-guide", body) is None


def test_quote_strips_italic_and_strike_but_keeps_math_asterisk():
    body = "핵심은 *정확도*와 ~~오류~~ 줄이기이며 비용은 2 * 3 이상이다."

    assert (
        match_quote("핵심은 정확도와 오류 줄이기이며", body)
        == "핵심은 *정확도*와 ~~오류~~ 줄이기이며"
    )
    assert match_quote("비용은 2 * 3 이상이다.", body) == "비용은 2 * 3 이상이다."
    assert match_quote("비용은 2 3 이상이다.", body) is None


def test_short_chunk_allows_only_exact_full_match_with_alnum():
    assert match_quote("짧은 메모", "짧은 메모") == "짧은 메모"
    assert match_quote("짧은", "짧은 메모") is None
    assert match_quote("---", "---") is None
    assert match_quote("500토큰이다.", CHUNK) is None


def test_uncited_lines_skips_table_header_but_flags_data_row_and_hr_prose():
    table = "## 비교\n| 항목 | 값 |\n| --- | --- |\n| 청크 | 500토큰 |[^1]"
    assert uncited_lines(table) == []

    uncited_row = "## 비교\n| 항목 | 값 |\n| --- | --- |\n| 청크 | 500토큰 |"
    assert uncited_lines(uncited_row) == ["| 청크 | 500토큰 |"]

    prose_above_hr = "## 개요\n출처 없는 문장이다.\n---"
    assert uncited_lines(prose_above_hr) == ["출처 없는 문장이다."]


def test_verify_page_merges_adjacent_markers_and_validates_merged_citations():
    cid1, cid2 = str(uuid.uuid4()), str(uuid.uuid4())
    chunk2 = "하이브리드 검색은 키워드와 벡터를 결합한다."
    page = CompileOutput.model_validate(
        {
            "title": "RAG",
            "slug": "rag",
            "change_summary": "생성",
            "body_md": "## 개요\n권장 청크 크기는 500토큰이며 결합한다.[^1][^2]",
            "sentences": [
                {
                    "sentence_id": "s1",
                    "text": "권장 청크 크기는 500토큰이며 결합한다.",
                    "citations": [
                        {"source_chunk_id": cid1, "quote_text": "권장 청크 크기는 500토큰이다."}
                    ],
                },
                {
                    "sentence_id": "s2",
                    "text": "결합한다.",
                    "citations": [
                        {"source_chunk_id": cid2, "quote_text": "키워드와 벡터를 결합한다."}
                    ],
                },
            ],
        }
    )

    assert verify_page(page, {cid1: CHUNK, cid2: chunk2}) == []
    assert page.body_md == "## 개요\n권장 청크 크기는 500토큰이며 결합한다.[^1]"
    assert [s.sentence_id for s in page.sentences] == ["s1"]
    assert len(page.sentences[0].citations) == 2

    # 흡수된 두 번째 인용이 위조되면 여전히 거부된다
    forged = CompileOutput.model_validate(
        {
            "title": "RAG",
            "slug": "rag",
            "change_summary": "생성",
            "body_md": "## 개요\n권장 청크 크기는 500토큰이며 결합한다.[^1][^2]",
            "sentences": [
                {
                    "sentence_id": "s1",
                    "text": "권장 청크 크기는 500토큰이며 결합한다.",
                    "citations": [
                        {"source_chunk_id": cid1, "quote_text": "권장 청크 크기는 500토큰이다."}
                    ],
                },
                {
                    "sentence_id": "s2",
                    "text": "결합한다.",
                    "citations": [
                        {"source_chunk_id": cid2, "quote_text": "원문에 없는 위조 문장입니다."}
                    ],
                },
            ],
        }
    )
    errors = verify_page(forged, {cid1: CHUNK, cid2: chunk2})
    assert any("본문과 다릅니다" in e for e in errors)

    # 참조 링크 `[t][^1]`은 건드리지 않는다
    ref = _page("권장 청크 크기는 500토큰이다.", cid1)
    ref.body_md = "## 개요\n참조 [t][^1] 문장이다.[^1]"
    assert verify_page(ref, {cid1: CHUNK}) == []
    assert "[t][^1]" in ref.body_md


def test_summarize_errors_classifies_rules_without_echoing_text():
    raw_secret = "비밀원문내용"
    summary = summarize_errors(
        [
            "s1: quote_text가 청크 c1 본문과 다릅니다.",
            "s2: 입력 원문에 없는 source_chunk_id c99",
            f"출처 마커로 끝나지 않는 줄이 있습니다: {raw_secret}",
            f"사용자가 고친 문장을 글자 그대로 남기지 않았습니다: {raw_secret}",
            "chunking: 후보 문서가 아닙니다.",
            f"알 수 없는 오류: {raw_secret}",
        ]
    )

    assert summary == {
        "dropped_user_edit": 1,
        "non_candidate_slug": 1,
        "quote_mismatch": 1,
        "schema_or_other": 1,
        "uncited_line": 1,
        "unknown_chunk": 1,
    }
    assert raw_secret not in str(summary)
