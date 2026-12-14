"""Elasticsearch 위키 섹션 단위(Nori + dense_vector) 색인 및 하이브리드 검색 클라이언트."""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from elasticsearch import Elasticsearch, helpers
from langchain.embeddings import init_embeddings

from config.exceptions import ServiceUnavailable
from wiki import credentials

logger = logging.getLogger(__name__)

RRF_K = 60


def get_client() -> Elasticsearch:
    return Elasticsearch(settings.ES_URL, request_timeout=10)


def index_body(embedding_dim: int | None = None) -> dict[str, Any]:
    """Nori 한국어 형태소 분석기 + 768차원 cosine dense_vector 인덱스 설정."""
    dims = embedding_dim or settings.EMBEDDING_DIM
    return {
        "settings": {
            "analysis": {
                "tokenizer": {
                    "wiki_nori_tokenizer": {
                        "type": "nori_tokenizer",
                        "decompound_mode": "mixed",
                    }
                },
                "analyzer": {
                    "wiki_nori": {
                        "type": "custom",
                        "tokenizer": "wiki_nori_tokenizer",
                        "filter": ["nori_part_of_speech", "nori_readingform", "lowercase"],
                    }
                },
            }
        },
        "mappings": {
            "properties": {
                "wiki_page_id": {"type": "keyword"},
                "version_id": {"type": "keyword"},
                "page_title": {"type": "text", "analyzer": "wiki_nori"},
                "section_title": {"type": "text", "analyzer": "wiki_nori"},
                "content": {"type": "text", "analyzer": "wiki_nori"},
                "embedding": {
                    "type": "dense_vector",
                    "dims": dims,
                    "index": True,
                    "similarity": "cosine",
                },
                "citations": {"type": "object", "enabled": False},
            }
        },
    }


def ensure_index(client: Elasticsearch | None = None, index_name: str | None = None) -> None:
    es = client or get_client()
    name = index_name or settings.ES_INDEX_NAME
    if not es.indices.exists(index=name):
        es.indices.create(index=name, body=index_body(), ignore=400)


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    """설정된 임베딩 모델로 벡터 생성. Mock·키 미설정·일시 오류 시 None."""
    if not texts:
        return []
    if settings.USE_MOCK_LLM:
        return None
    config = credentials.embedding_config()
    if config is None:
        return None
    try:
        model = init_embeddings(**config.embedding_kwargs())
        vectors = model.embed_documents(texts)
    except Exception as exc:
        logger.warning("Embedding call failed with %s; using keyword fallback", type(exc).__name__)
        return None
    expected_dim = settings.EMBEDDING_DIM
    if len(vectors) != len(texts) or any(len(v) != expected_dim for v in vectors):
        logger.warning("Embedding vector count or dimension mismatch (expected %d)", expected_dim)
        return None
    return [[float(x) for x in vec] for vec in vectors]


def _embedding_input(section: dict[str, Any]) -> str:
    return (
        f"title: {section['page_title']} > {section['section_title']} | text: {section['content']}"
    )


def index_sections(
    page_id: str,
    sections: list[dict[str, Any]],
    *,
    client: Elasticsearch | None = None,
    index_name: str | None = None,
) -> int:
    """문서 1개의 섹션을 기존 색인에서 지우고 최신 섹션(임베딩 포함)으로 재색인한다."""
    es = client or get_client()
    name = index_name or settings.ES_INDEX_NAME
    ensure_index(es, name)
    es.delete_by_query(
        index=name,
        query={"term": {"wiki_page_id": page_id}},
        conflicts="proceed",
        refresh=True,
    )
    if not sections:
        return 0
    vectors = embed_texts([_embedding_input(s) for s in sections])
    actions = []
    for idx, section in enumerate(sections):
        doc = {
            "wiki_page_id": section["wiki_page_id"],
            "version_id": section["version_id"],
            "page_title": section["page_title"],
            "section_title": section["section_title"],
            "content": section["content"],
            "citations": section["citations"],
        }
        if vectors is not None:
            doc["embedding"] = vectors[idx]
        actions.append(
            {
                "_index": name,
                "_id": f"{page_id}::{idx}",
                "_source": doc,
            }
        )
    helpers.bulk(es, actions, refresh="wait_for")
    return len(actions)


def _format_hit(
    source: dict[str, Any],
    *,
    score: float,
    keyword_score: float | None,
    vector_score: float | None,
    effective_mode: str,
) -> dict[str, Any]:
    return {
        "wiki_page_id": source["wiki_page_id"],
        "version_id": source["version_id"],
        "section_title": source["section_title"],
        "content": source["content"],
        "score": score,
        "citations": source.get("citations", []),
        "keyword_score": keyword_score,
        "vector_score": vector_score,
        "effective_mode": effective_mode,
    }


def _bm25_search(es: Elasticsearch, name: str, query: str, size: int) -> list[dict[str, Any]]:
    res = es.search(
        index=name,
        size=size,
        _source={"excludes": ["embedding"]},
        query={
            "multi_match": {
                "query": query,
                "fields": ["page_title^2", "section_title^2", "content"],
            }
        },
    )
    return list(res.get("hits", {}).get("hits", []))


def _knn_search(
    es: Elasticsearch, name: str, query_vector: list[float], top_k: int
) -> list[dict[str, Any]]:
    res = es.search(
        index=name,
        size=top_k,
        _source={"excludes": ["embedding"]},
        knn={
            "field": "embedding",
            "query_vector": query_vector,
            "k": top_k,
            "num_candidates": max(50, top_k * 5),
        },
    )
    return list(res.get("hits", {}).get("hits", []))


def rrf_fuse(
    bm25_hits: list[dict[str, Any]],
    knn_hits: list[dict[str, Any]],
    *,
    top_k: int,
    rrf_k: int = RRF_K,
) -> list[dict[str, Any]]:
    """ES Basic 라이선스 호환 Python-side RRF(Reciprocal Rank Fusion) 결합."""
    by_id: dict[str, dict[str, Any]] = {}
    rrf_scores: dict[str, float] = {}
    kw_scores: dict[str, float] = {}
    vec_scores: dict[str, float] = {}

    for rank, hit in enumerate(bm25_hits, start=1):
        doc_id = str(hit["_id"])
        by_id[doc_id] = hit["_source"]
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (rrf_k + rank)
        kw_scores[doc_id] = float(hit["_score"])

    for rank, hit in enumerate(knn_hits, start=1):
        doc_id = str(hit["_id"])
        by_id.setdefault(doc_id, hit["_source"])
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (rrf_k + rank)
        vec_scores[doc_id] = float(hit["_score"])

    ordered = sorted(
        by_id,
        key=lambda doc_id: (-rrf_scores[doc_id], -vec_scores.get(doc_id, 0.0), doc_id),
    )
    return [
        _format_hit(
            by_id[doc_id],
            score=round(rrf_scores[doc_id], 6),
            keyword_score=round(kw_scores[doc_id], 4) if doc_id in kw_scores else None,
            vector_score=round(vec_scores[doc_id], 4) if doc_id in vec_scores else None,
            effective_mode="hybrid",
        )
        for doc_id in ordered[:top_k]
    ]


def search_sections(
    query: str,
    top_k: int = 5,
    mode: str = "hybrid",
    *,
    client: Elasticsearch | None = None,
    index_name: str | None = None,
) -> list[dict[str, Any]]:
    """위키 섹션 단위 ES 검색 (`keyword` BM25 · `vector` cosine kNN · `hybrid` RRF)."""
    if not query.strip() or top_k <= 0:
        return []
    es = client or get_client()
    name = index_name or settings.ES_INDEX_NAME
    ensure_index(es, name)

    if mode == "keyword":
        hits = _bm25_search(es, name, query, top_k)
        return [
            _format_hit(
                h["_source"],
                score=round(float(h["_score"]), 4),
                keyword_score=round(float(h["_score"]), 4),
                vector_score=None,
                effective_mode="keyword",
            )
            for h in hits
        ]

    vectors = embed_texts([query])
    if mode == "vector":
        if vectors is None:
            raise ServiceUnavailable("임베딩 설정이 없어 벡터 검색을 사용할 수 없습니다.")
        hits = _knn_search(es, name, vectors[0], top_k)
        return [
            _format_hit(
                h["_source"],
                score=round(float(h["_score"]), 4),
                keyword_score=None,
                vector_score=round(float(h["_score"]), 4),
                effective_mode="vector",
            )
            for h in hits
        ]

    # hybrid: BM25 + kNN 각각 상위 풀을 조회해 RRF 결합, 임베딩 불가 시 keyword 폴백
    pool = max(20, top_k * 4)
    bm25_hits = _bm25_search(es, name, query, pool)
    if vectors is None:
        logger.warning("Hybrid search fell back to keyword BM25 because embeddings are unavailable")
        return [
            _format_hit(
                h["_source"],
                score=round(float(h["_score"]), 4),
                keyword_score=round(float(h["_score"]), 4),
                vector_score=None,
                effective_mode="keyword",
            )
            for h in bm25_hits[:top_k]
        ]
    knn_hits = _knn_search(es, name, vectors[0], pool)
    return rrf_fuse(bm25_hits, knn_hits, top_k=top_k)
