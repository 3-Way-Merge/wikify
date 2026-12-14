from unittest.mock import MagicMock

import pytest

from config.exceptions import ServiceUnavailable
from search_rag import chatbot, es_client


def test_index_body_uses_nori_and_configured_dims(settings):
    settings.EMBEDDING_DIM = 768
    body = es_client.index_body()

    analysis = body["settings"]["analysis"]
    assert analysis["tokenizer"]["wiki_nori_tokenizer"]["type"] == "nori_tokenizer"
    assert analysis["tokenizer"]["wiki_nori_tokenizer"]["decompound_mode"] == "mixed"
    props = body["mappings"]["properties"]
    assert props["content"]["analyzer"] == "wiki_nori"
    assert props["page_title"]["analyzer"] == "wiki_nori"
    assert props["embedding"] == {
        "type": "dense_vector",
        "dims": 768,
        "index": True,
        "similarity": "cosine",
    }


def test_rrf_fuse_combines_bm25_and_knn_ranks():
    bm25 = [
        {
            "_id": "d1",
            "_score": 4.2,
            "_source": {
                "wiki_page_id": "p1",
                "version_id": "v1",
                "section_title": "S1",
                "content": "c1",
                "citations": [],
            },
        },
        {
            "_id": "d2",
            "_score": 3.1,
            "_source": {
                "wiki_page_id": "p2",
                "version_id": "v2",
                "section_title": "S2",
                "content": "c2",
                "citations": [],
            },
        },
    ]
    knn = [
        {
            "_id": "d2",
            "_score": 0.88,
            "_source": {
                "wiki_page_id": "p2",
                "version_id": "v2",
                "section_title": "S2",
                "content": "c2",
                "citations": [],
            },
        },
        {
            "_id": "d3",
            "_score": 0.81,
            "_source": {
                "wiki_page_id": "p3",
                "version_id": "v3",
                "section_title": "S3",
                "content": "c3",
                "citations": [],
            },
        },
    ]

    fused = es_client.rrf_fuse(bm25, knn, top_k=3)

    assert [h["wiki_page_id"] for h in fused] == ["p2", "p1", "p3"]
    assert fused[0]["effective_mode"] == "hybrid"
    assert fused[0]["keyword_score"] == 3.1
    assert fused[0]["vector_score"] == 0.88
    assert fused[0]["score"] == round(1 / 62 + 1 / 61, 6)


def test_hybrid_falls_back_to_keyword_when_embeddings_unavailable(monkeypatch):
    es = MagicMock()
    es.indices.exists.return_value = True
    es.search.return_value = {
        "hits": {
            "hits": [
                {
                    "_id": "d1",
                    "_score": 3.5,
                    "_source": {
                        "wiki_page_id": "p1",
                        "version_id": "v1",
                        "section_title": "개요",
                        "content": "RRF 설명",
                        "citations": [],
                    },
                }
            ]
        }
    }
    monkeypatch.setattr(es_client, "embed_texts", lambda texts: None)

    hits = es_client.search_sections(
        "RRF", top_k=3, mode="hybrid", client=es, index_name="test_idx"
    )

    assert len(hits) == 1
    assert hits[0]["effective_mode"] == "keyword"
    assert hits[0]["score"] == 3.5
    assert hits[0]["vector_score"] is None


def test_vector_mode_raises_503_when_embeddings_unavailable(monkeypatch):
    es = MagicMock()
    es.indices.exists.return_value = True
    monkeypatch.setattr(es_client, "embed_texts", lambda texts: None)

    with pytest.raises(ServiceUnavailable):
        es_client.search_sections(
            "embedding query", top_k=3, mode="vector", client=es, index_name="test_idx"
        )


def test_score_gate_uses_vector_score_not_rrf_rank(settings):
    settings.RAG_SCORE_THRESHOLD_KEYWORD = 1.0
    settings.RAG_SCORE_THRESHOLD_VECTOR = 0.6

    # RRF score(0.032)는 작지만 vector_score(0.75)가 임계값을 넘으면 통과
    assert chatbot._passes_score_gate(
        [{"score": 0.032, "vector_score": 0.75, "keyword_score": 0.8, "effective_mode": "hybrid"}]
    )
    # RRF score는 같아도 vector_score와 keyword_score가 모두 약하면 보류
    assert not chatbot._passes_score_gate(
        [{"score": 0.032, "vector_score": 0.41, "keyword_score": 0.5, "effective_mode": "hybrid"}]
    )
