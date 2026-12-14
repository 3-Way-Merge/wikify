import re

from django.core.management import call_command

from search_rag.contracts import search_wiki, tokenize

FIELDS = {"wiki_page_id", "version_id", "section_title", "content", "score", "citations"}


def test_tokenize_lowercases_and_strips_particles():
    assert tokenize("RRF를 쓰는 이유는 검색에서") == ["rrf", "쓰는", "이유", "검색"]


def test_search_returns_cited_sections_in_score_order(db):
    call_command("loaddata", "demo", verbosity=0)

    hits = search_wiki("BM25 장점", top_k=3)

    assert 0 < len(hits) <= 3 and set(hits[0]) == FIELDS
    assert [h["score"] for h in hits] == sorted((h["score"] for h in hits), reverse=True)
    assert not any(re.search(r"\[\d+\]|\[\[", h["content"]) for h in hits)
    citation = hits[0]["citations"][0]
    assert citation["source_chunk_id"] and citation["quote_text"] and citation["collected_at"]


def test_search_returns_nothing_for_unrelated_question(db):
    call_command("loaddata", "demo", verbosity=0)

    assert search_wiki("성수동 카페 영업시간은?") == []
    assert search_wiki("   ") == []
