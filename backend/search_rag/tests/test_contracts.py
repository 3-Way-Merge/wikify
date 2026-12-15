import re
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from search_rag import es_client
from search_rag.contracts import _sections, search_wiki, tokenize

FIELDS = {"wiki_page_id", "version_id", "section_title", "content", "score", "citations"}


def test_tokenize_lowercases_and_strips_particles():
    assert tokenize("RRF를 쓰는 이유는 검색에서") == [
        "rrf를", "rrf", "쓰는", "이유는", "이유", "검색에서", "검색"
    ]  # fmt: skip
    assert "유사도" in tokenize("유사도")  # 조사처럼 끝나는 명사도 원형이 남는다


def test_sections_keep_code_in_titles_and_content():
    page = SimpleNamespace(id=1, title="SQL")
    body = (
        "## `LEFT JOIN` 개념\n왼쪽 행을 남긴다.[1]\n\n```py\nx = arr[0]\n```\n"
        "## `GROUP BY`\n묶는다.[2]\n##`HAVING` 조건\n거른다.[3]"
    )
    version = SimpleNamespace(id=2, body_md=body)

    sections = _sections(page, version, {})

    # 마지막 줄은 ## 뒤에 공백이 없어 원문으로는 소제목이 아니다. 그래도 검색이 멈추면 안 된다
    titles = [s["section_title"] for s in sections]
    assert titles == ["`LEFT JOIN` 개념", "`GROUP BY`", "조건"]
    assert "x = arr[0]" in sections[0]["content"] and "[1]" not in sections[0]["content"]


def test_search_returns_cited_sections_in_score_order(db, settings):
    settings.SEARCH_BACKEND = "db"
    call_command("loaddata", "demo", verbosity=0)

    hits = search_wiki("BM25 장점", top_k=3)

    assert 0 < len(hits) <= 3 and set(hits[0]) == FIELDS
    assert [h["score"] for h in hits] == sorted((h["score"] for h in hits), reverse=True)
    assert not any(re.search(r"\[\d+\]|\[\[", h["content"]) for h in hits)
    citation = hits[0]["citations"][0]
    assert citation["source_chunk_id"] and citation["quote_text"] and citation["collected_at"]


def test_search_returns_nothing_for_unrelated_question(db, settings):
    settings.SEARCH_BACKEND = "db"
    call_command("loaddata", "demo", verbosity=0)

    assert search_wiki("성수동 카페 영업시간은?") == []
    assert search_wiki("   ") == []


def test_reindex_wiki_resets_index_and_hides_embedding_error(db, settings, monkeypatch):
    call_command("loaddata", "demo", verbosity=0)
    settings.SEARCH_BACKEND = "elasticsearch"
    es = MagicMock()
    es.indices.exists.return_value = True
    meta = es_client.index_body()["mappings"]["_meta"]
    es.indices.get_mapping.return_value = {settings.ES_INDEX_NAME: {"mappings": {"_meta": meta}}}
    monkeypatch.setattr(es_client, "get_client", lambda: es)

    def broken_embeddings(texts):
        raise RuntimeError("401 for key sk-secret-xyz")

    monkeypatch.setattr(es_client, "embed_documents", broken_embeddings)

    with pytest.raises(CommandError) as failure:
        call_command("reindex_wiki")

    es.indices.delete.assert_called_once()
    es.indices.create.assert_called_once()
    es.delete_by_query.assert_not_called()
    assert "RuntimeError" in str(failure.value) and "sk-secret-xyz" not in str(failure.value)
