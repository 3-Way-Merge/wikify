"""SQLite FTS5 BM25 + float32 BLOB numpy 코사인 위키 섹션 색인 (`SEARCH_BACKEND=sqlite`, ADR 0006).

ES `wiki_sections`와 같은 섹션·점수 계약을 지킨다. 표준 `sqlite3`만 쓰고(C 확장 없음),
`elasticsearch` 패키지는 불러오지 않는다.
"""

import json
import logging
import re
import sqlite3
import time
from contextlib import closing, suppress
from typing import Any

import numpy as np
from django.conf import settings

from config.exceptions import ServiceUnavailable
from search_rag import es_client

logger = logging.getLogger(__name__)

# unicode61은 공백·문장부호로 나눠 "검색"·"AI" 같은 2글자 질의도 찾는다(trigram은 3글자 미만 0건).
# 조사를 떼는 `tokenize` 전처리는 eval_search에서 차이가 없어 넣지 않았다(ADR 0006 §5)
SCHEMA = """CREATE VIRTUAL TABLE IF NOT EXISTS sections USING fts5(
    wiki_page_id UNINDEXED, version_id UNINDEXED, citations UNINDEXED, embedding UNINDEXED,
    page_title, section_title, content, tokenize='unicode61')"""
# ES multi_match `page_title^2, section_title^2, content`와 같은 열 가중치(UNINDEXED 4열은 0)
BM25 = "-bm25(sections, 0, 0, 0, 0, 2, 2, 1)"
FIELDS = "rowid, wiki_page_id, version_id, section_title, content, citations"
WORD = re.compile(r"\w+")


def _connect() -> sqlite3.Connection:
    """색인이 없으면 만들고, 있으면 기록된 임베딩 설정이 현재 설정과 같은지 본다(ES `_meta`)."""
    conn = sqlite3.connect(settings.SEARCH_SQLITE_PATH, timeout=10)
    try:
        # 새 파일을 다른 연결이 이미 WAL로 바꾸는 중이면 timeout 없이 곧바로 locked가 난다
        with suppress(sqlite3.OperationalError):
            conn.execute("PRAGMA journal_mode=WAL")
        meta = json.dumps(es_client.index_body()["mappings"]["_meta"], sort_keys=True)
        with conn:
            conn.execute(SCHEMA)
            conn.execute("CREATE TABLE IF NOT EXISTS meta (value TEXT NOT NULL)")
            conn.execute("INSERT INTO meta SELECT ? WHERE NOT EXISTS (SELECT 1 FROM meta)", [meta])
        if conn.execute("SELECT value FROM meta").fetchone()[0] != meta:
            raise ServiceUnavailable(
                "검색 색인의 임베딩 설정이 현재 설정과 다릅니다. "
                "python manage.py reindex_wiki 를 실행하세요."
            )
    except BaseException:
        conn.close()
        raise
    return conn


def reset_index() -> None:
    """색인을 지우고 현재 임베딩 설정으로 새로 만든다."""
    with closing(sqlite3.connect(settings.SEARCH_SQLITE_PATH, timeout=10)) as conn, conn:
        conn.execute("DROP TABLE IF EXISTS sections")
        conn.execute("DROP TABLE IF EXISTS meta")
    _connect().close()


def index_sections(page_id: str, sections: list[dict[str, Any]]) -> int:
    """문서 1개의 섹션을 지우고 최신 섹션(정규화한 float32 벡터 포함)으로 다시 넣는다."""
    with closing(_connect()) as conn:
        # 임베딩이 실패하면 기존 섹션을 지우기 전에 오류로 끝나 검색에서 사라지지 않는다
        vectors = es_client.embed_documents([es_client._embedding_input(s) for s in sections])
        rows = []
        for idx, s in enumerate(sections):
            blob = None
            if vectors is not None:
                vector = np.asarray(vectors[idx], dtype=np.float32)
                blob = (vector / np.linalg.norm(vector)).tobytes()
            rows.append(
                (
                    s["wiki_page_id"],
                    s["version_id"],
                    json.dumps(s["citations"], ensure_ascii=False),
                    blob,
                    s["page_title"],
                    s["section_title"],
                    s["content"],
                )
            )
        with conn:
            deleted = conn.execute("DELETE FROM sections WHERE wiki_page_id = ?", [page_id])
            removed = deleted.rowcount
            conn.executemany("INSERT INTO sections VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        if removed and not rows:
            _erase_removed(conn)
    return len(rows)


def _erase_removed(conn: sqlite3.Connection) -> None:
    """문서가 색인에서 빠지면 지운 섹션의 흔적을 파일에서 없앤다 (SPEC §4.4 완전 삭제, 실측).

    FTS5 DELETE는 토큰을 담은 삭제 표시 세그먼트를 새로 쓰므로 `optimize`로 병합하고, VACUUM으로
    빈 페이지를 버리고, WAL 프레임의 사본은 TRUNCATE 체크포인트로 비운다(읽는 연결이 있으면 busy=1).
    """
    with conn:
        conn.execute("INSERT INTO sections(sections) VALUES('optimize')")
    conn.execute("VACUUM")
    for _ in range(10):
        if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0:
            return
        time.sleep(0.1)
    logger.warning("Search index WAL checkpoint stayed busy after page removal")


def _hit(row: tuple, score: float) -> dict[str, Any]:
    """`es_client`의 RRF·포맷 함수가 그대로 받는 ES hit 모양."""
    rowid, page_id, version_id, section_title, content, citations = row
    return {
        "_id": rowid,
        "_score": score,
        "_source": {
            "wiki_page_id": page_id,
            "version_id": version_id,
            "section_title": section_title,
            "content": content,
            "citations": json.loads(citations),
        },
    }


def _bm25_search(conn: sqlite3.Connection, query: str, size: int) -> list[dict[str, Any]]:
    words = dict.fromkeys(WORD.findall(query))
    if not words:
        return []
    # 낱말을 따옴표로 감싸 "AND"·"NOT" 같은 질의어가 FTS5 연산자로 읽히지 않게 하고, OR로 잇는다
    match = " OR ".join(f'"{w}"' for w in words)
    rows = conn.execute(
        f"SELECT {FIELDS}, {BM25} AS score FROM sections WHERE sections MATCH ? "
        "ORDER BY score DESC LIMIT ?",
        [match, size],
    ).fetchall()
    return [_hit(row[:-1], row[-1]) for row in rows]


def _knn_search(conn: sqlite3.Connection, vector: list[float], size: int) -> list[dict[str, Any]]:
    # shortcut: 질의마다 전체 벡터를 읽어 전수 코사인을 계산한다. 섹션 수만 개에서 지연이
    # 100ms를 넘으면 행렬 캐시나 ANN 색인으로 바꾼다
    rows = conn.execute(
        f"SELECT {FIELDS}, embedding FROM sections WHERE embedding IS NOT NULL"
    ).fetchall()
    if not rows:
        return []
    matrix = np.frombuffer(b"".join(r[-1] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    query = np.asarray(vector, dtype=np.float32)
    # 저장 벡터는 정규화돼 있으므로 내적이 cos이고, ES cosine `_score`처럼 [0, 1]로 옮긴다
    scores = (1 + matrix @ (query / np.linalg.norm(query))) / 2
    return [_hit(rows[i][:-1], float(scores[i])) for i in np.argsort(-scores)[:size]]


def _formatted(hits: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    return [
        es_client._format_hit(
            h["_source"],
            score=round(h["_score"], 4),
            keyword_score=round(h["_score"], 4) if mode == "keyword" else None,
            vector_score=round(h["_score"], 4) if mode == "vector" else None,
            effective_mode=mode,
        )
        for h in hits
    ]


def search_sections(query: str, top_k: int = 5, mode: str = "hybrid") -> list[dict[str, Any]]:
    """`keyword` FTS5 BM25 · `vector` numpy 코사인 · `hybrid` RRF. ES 검색과 같은 hit 계약."""
    if not query.strip() or top_k <= 0:
        return []
    with closing(_connect()) as conn:
        if mode == "keyword":
            return _formatted(_bm25_search(conn, query, top_k), "keyword")
        query_vector = es_client.embed_query(query)
        if mode == "vector":
            if query_vector is None:
                raise ServiceUnavailable("임베딩 설정이 없어 벡터 검색을 사용할 수 없습니다.")
            return _formatted(_knn_search(conn, query_vector, top_k), "vector")
        pool = max(20, top_k * 4)
        bm25_hits = _bm25_search(conn, query, pool)
        if query_vector is None:
            logger.warning("Hybrid search fell back to keyword because embeddings are unavailable")
            return _formatted(bm25_hits[:top_k], "keyword")
        return es_client.rrf_fuse(bm25_hits, _knn_search(conn, query_vector, pool), top_k=top_k)
