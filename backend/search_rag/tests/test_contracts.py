import os
import re
import subprocess
import sys
import threading
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError

from config.exceptions import ServiceUnavailable
from search_rag import contracts, es_client, sqlite_index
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
    version = SimpleNamespace(id=2, body_md=body, metadata_json={})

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


@pytest.fixture
def sqlite_search(db, settings, tmp_path):
    """SEARCH_BACKEND=sqlite를 임시 색인 파일로 켠다. 임베딩은 꺼 둔다(테스트가 필요하면 바꾼다)."""
    settings.SEARCH_BACKEND = "sqlite"
    settings.SEARCH_SQLITE_PATH = tmp_path / "search.sqlite3"
    settings.USE_MOCK_LLM = True
    return settings


def _section(page_id, title, content):
    return {
        "wiki_page_id": page_id,
        "version_id": f"{page_id}-v1",
        "page_title": title,
        "aliases": [],
        "section_title": title,
        "content": content,
        "citations": [{"source_chunk_id": "c1", "quote_text": content}],
    }


def test_sqlite_keyword_finds_two_char_korean_and_english_terms(sqlite_search):
    call_command("loaddata", "demo", verbosity=0)
    call_command("reindex_wiki")
    sqlite_index.index_sections("ai", [_section("ai", "AI 개요", "AI는 사람의 일을 돕는다.")])

    # trigram 단독이면 3글자 미만 질의는 0건이다. FTS5는 절반 넘는 섹션에 나오는 "검색"의 IDF를
    # 바닥값(1e-6)으로 두므로 점수는 0에 가깝고, 찾는지만 본다
    for query in ("검색", "AI"):
        hits = search_wiki(query, top_k=3, mode="keyword")
        assert hits, query
        assert hits[0]["effective_mode"] == "keyword" and hits[0]["keyword_score"] is not None
    assert search_wiki("AI", top_k=1, mode="keyword")[0]["wiki_page_id"] == "ai"


def test_sqlite_vector_and_hybrid_scores_match_es_cosine_scale(sqlite_search, monkeypatch):
    vectors = {"BM25": [3.0, 0.0, 0.0], "벡터": [0.0, 2.0, 0.0]}  # 정규화 전 벡터
    monkeypatch.setattr(
        es_client, "embed_documents", lambda texts: [vectors[t.split()[1]] for t in texts]
    )
    monkeypatch.setattr(es_client, "embed_query", lambda text: [1.0, 0.0, 0.0])
    sqlite_index.index_sections("p1", [_section("p1", "BM25", "희귀어 가중치")])
    sqlite_index.index_sections("p2", [_section("p2", "벡터", "의미 검색")])
    # FTS5 IDF는 log((N - n + 0.5) / (n + 0.5))라 2문서 중 1문서에 나온 단어는 0이 된다
    monkeypatch.setattr(sqlite_index.es_client, "embed_documents", lambda texts: None)
    for n in (3, 4):
        sqlite_index.index_sections(f"p{n}", [_section(f"p{n}", "기타", "무관한 내용")])

    vector = search_wiki("가중치", top_k=2, mode="vector")
    hybrid = search_wiki("가중치", top_k=2, mode="hybrid")

    # ES cosine `_score`와 같은 (1 + cos) / 2: 같은 방향 1.0, 직교 0.5
    assert [(h["wiki_page_id"], h["vector_score"]) for h in vector] == [("p1", 1.0), ("p2", 0.5)]
    assert hybrid[0]["effective_mode"] == "hybrid" and hybrid[0]["wiki_page_id"] == "p1"
    assert hybrid[0]["keyword_score"] > 0 and hybrid[0]["vector_score"] == 1.0


def test_sqlite_reindex_replaces_page_sections(sqlite_search):
    sqlite_index.index_sections("p1", [_section("p1", "옛 제목", "옛 내용")])
    sqlite_index.index_sections("p1", [_section("p1", "새 제목", "새 내용")])

    assert search_wiki("옛", mode="keyword") == []
    assert [h["section_title"] for h in search_wiki("새", mode="keyword")] == ["새 제목"]


def test_sqlite_index_built_with_other_embedding_settings_returns_503(sqlite_search):
    sqlite_index.index_sections("p1", [_section("p1", "제목", "내용")])
    sqlite_search.EMBEDDING_DIM = 1024

    with pytest.raises(ServiceUnavailable):
        search_wiki("내용", mode="keyword")
    contracts.reset_index()
    assert search_wiki("내용", mode="keyword") == []


def test_sqlite_first_concurrent_connects_to_new_index_both_succeed(sqlite_search, tmp_path):
    errors = []

    def connect(barrier):
        barrier.wait()
        try:
            sqlite_index._connect().close()
        except Exception as exc:  # 어느 스레드가 실패했는지 모은다
            errors.append(exc)

    for trial in range(20):  # 고치기 전에는 새 파일 1개당 약 절반이 locked로 실패했다
        sqlite_search.SEARCH_SQLITE_PATH = tmp_path / f"race{trial}.sqlite3"
        barrier = threading.Barrier(2)
        threads = [threading.Thread(target=connect, args=(barrier,)) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert errors == []
    with closing(sqlite_index._connect()) as conn:  # PRAGMA를 지워 버리면 WAL이 아니게 된다
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_sqlite_search_path_does_not_import_elasticsearch(tmp_path):
    code = (
        "import sys, django; django.setup();"
        "from search_rag import contracts;"
        "contracts.reset_index(); contracts.search_wiki('검색');"
        "assert 'elasticsearch' not in sys.modules, 'elasticsearch imported'"
    )
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.settings",
        "SEARCH_BACKEND": "sqlite",
        "SQLITE_PATH": str(tmp_path / "wikify.sqlite3"),
        "USE_MOCK_LLM": "true",
    }
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=settings.BASE_DIR, env=env, capture_output=True
    )

    assert done.returncode == 0, done.stderr.decode()[-500:]


@pytest.mark.parametrize("backend", ["db", "sqlite"])
def test_alias_finds_page_without_leaking_into_hits(sqlite_search, backend):
    from wiki.models import WikiPage, WikiSchema, WikiVersion

    sqlite_search.SEARCH_BACKEND = backend
    schema = WikiSchema.objects.create(name="s", mode="preset", revision=1, rules_json={})
    page = WikiPage.objects.create(slug="rrf", title="순위 결합", current_version_no=1)
    WikiVersion.objects.create(
        wiki_page=page, schema=schema, version_no=1, body_md="## 개요\n두 순위를 합친다.",
        sentences_json=[], author_type="llm", metadata_json={"aliases": ["역순위융합"]},
    )  # fmt: skip
    call_command("reindex_wiki")

    hits = search_wiki("역순위융합", top_k=3, mode="keyword")

    assert [h["wiki_page_id"] for h in hits] == [str(page.id)]
    assert "aliases" not in hits[0] and "역순위융합" not in hits[0]["content"]
    section = contracts._page_sections(str(page.id))[0]
    assert es_client._embedding_input(section) == es_client._embedding_input(
        {**section, "aliases": []}
    )
