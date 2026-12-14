import json
import pathlib
import unicodedata
import uuid

import pytest

from wiki.compiler.output import CompileOutput
from wiki.validator.citations import match_quote, verify_page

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
            "body_md": "## 개요\n권장 청크 크기는 500토큰이다.[1]",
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
    page.body_md += " 추가 문장.[2]"

    assert verify_page(page, {chunk_id: CHUNK}) == ["본문 마커 [2]에 해당하는 문장 s2이 없습니다."]


def test_page_without_any_marker_or_with_uncited_line_is_rejected():
    chunk_id = str(uuid.uuid4())
    empty = _page("권장 청크 크기는 500토큰이다.", chunk_id)
    empty.body_md, empty.sentences = "## 개요\n출처 없는 사실 서술이다.", []
    uncited = _page("권장 청크 크기는 500토큰이다.", chunk_id)
    uncited.body_md += "\n출처 없이 덧붙인 문장이다."

    assert any("출처 마커 [n]이 없습니다" in e for e in verify_page(empty, {chunk_id: CHUNK}))
    assert any("마커로 끝나지 않는 줄" in e for e in verify_page(uncited, {chunk_id: CHUNK}))


def test_quote_in_nfd_text_matches_after_nfc_normalization():
    body = unicodedata.normalize("NFD", CHUNK)

    span = match_quote("권장 청크 크기는 500토큰이다.", body)

    assert span == "권장 청크 크기는 500토큰이다."
