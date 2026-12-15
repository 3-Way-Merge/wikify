from unittest.mock import MagicMock

import pytest

from config.exceptions import ServiceUnavailable
from search_rag import chatbot, es_client, local_embedding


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


def _es_with_current_meta():
    es = MagicMock()
    es.indices.exists.return_value = True
    meta = es_client.index_body()["mappings"]["_meta"]
    es.indices.get_mapping.return_value = {"test_idx": {"mappings": {"_meta": meta}}}
    return es


def test_new_index_records_embedding_meta_and_query_goes_through_embed_query(settings, monkeypatch):
    settings.EMBEDDING_BACKEND = "api"
    settings.EMBEDDING_DIM = 768
    monkeypatch.setattr(es_client.credentials, "embedding_model", lambda: "text-embedding-3-small")
    es = MagicMock()
    es.indices.exists.return_value = False
    es.search.return_value = {"hits": {"hits": []}}
    queries = []
    monkeypatch.setattr(es_client, "embed_query", lambda text: queries.append(text) or [0.1] * 768)

    es_client.search_sections("RRF", top_k=3, mode="hybrid", client=es, index_name="test_idx")

    body = es.indices.create.call_args.kwargs["body"]
    assert body["mappings"]["_meta"] == {
        "embedding_model": "text-embedding-3-small",
        "embedding_dim": 768,
    }
    assert queries == ["RRF"]
    assert es.search.call_args.kwargs["knn"]["query_vector"] == [0.1] * 768


def test_search_on_index_without_meta_asks_for_reindex():
    es = MagicMock()
    es.indices.exists.return_value = True
    es.indices.get_mapping.return_value = {"test_idx": {"mappings": {"properties": {}}}}

    with pytest.raises(ServiceUnavailable, match="reindex_wiki"):
        es_client.search_sections("RRF", top_k=3, client=es, index_name="test_idx")
    es.search.assert_not_called()


def test_index_sections_keeps_old_sections_when_embedding_fails(settings, monkeypatch):
    settings.EMBEDDING_BACKEND = "api"
    settings.USE_MOCK_LLM = False
    config = MagicMock()
    config.embedding_kwargs.return_value = {}
    monkeypatch.setattr(es_client.credentials, "embedding_config", lambda: config)

    def broken_embeddings(**kwargs):
        raise RuntimeError("401 for key sk-secret-xyz")

    monkeypatch.setattr(es_client, "init_embeddings", broken_embeddings)
    es = _es_with_current_meta()
    section = {
        "wiki_page_id": "p1",
        "version_id": "v1",
        "page_title": "RRF",
        "section_title": "개요",
        "content": "순위 결합",
        "citations": [],
    }

    with pytest.raises(RuntimeError):
        es_client.index_sections("p1", [section], client=es, index_name="test_idx")
    es.delete_by_query.assert_not_called()


def test_hybrid_falls_back_to_keyword_when_embeddings_unavailable(monkeypatch):
    es = _es_with_current_meta()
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
    monkeypatch.setattr(es_client, "embed_query", lambda text: None)

    hits = es_client.search_sections(
        "RRF", top_k=3, mode="hybrid", client=es, index_name="test_idx"
    )

    assert len(hits) == 1
    assert hits[0]["effective_mode"] == "keyword"
    assert hits[0]["score"] == 3.5
    assert hits[0]["vector_score"] is None


def test_vector_mode_raises_503_when_embeddings_unavailable(monkeypatch):
    es = _es_with_current_meta()
    monkeypatch.setattr(es_client, "embed_query", lambda text: None)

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


def test_index_body_records_local_embedding_model_only_when_downloaded(settings, monkeypatch):
    settings.USE_MOCK_LLM = False
    settings.EMBEDDING_BACKEND = "local"

    monkeypatch.setattr(local_embedding, "is_ready", lambda: False)
    assert es_client.index_body()["mappings"]["_meta"]["embedding_model"] is None

    monkeypatch.setattr(local_embedding, "is_ready", lambda: True)
    meta = es_client.index_body()["mappings"]["_meta"]
    assert meta["embedding_model"] == "qwen3-embedding-0.6b-onnx-int8"

    settings.USE_MOCK_LLM = True
    assert es_client.index_body()["mappings"]["_meta"]["embedding_model"] is None


def test_ensure_index_rejects_api_meta_when_local_backend(settings):
    settings.EMBEDDING_BACKEND = "local"
    es = MagicMock()
    es.indices.exists.return_value = True
    es.indices.get_mapping.return_value = {
        "test_idx": {
            "mappings": {"_meta": {"embedding_model": "gemini-embedding-2", "embedding_dim": 768}}
        }
    }

    with pytest.raises(ServiceUnavailable, match="reindex_wiki"):
        es_client.ensure_index(client=es, index_name="test_idx")


def test_local_embed_query_uses_query_flag_and_documents_do_not(settings, monkeypatch):
    settings.EMBEDDING_BACKEND = "local"
    settings.USE_MOCK_LLM = False
    calls = []

    def fake_embed(texts, **kwargs):
        calls.append((texts, kwargs))
        return [[0.1] * 768 for _ in texts]

    monkeypatch.setattr(local_embedding, "embed", fake_embed)

    assert es_client.embed_query("q") == [0.1] * 768
    assert es_client.embed_documents(["d"]) == [[0.1] * 768]
    assert calls == [(["q"], {"is_query": True}), (["d"], {"is_query": False})]


def test_local_embedding_missing_model_returns_none(settings, monkeypatch):
    settings.EMBEDDING_BACKEND = "local"
    settings.USE_MOCK_LLM = False
    monkeypatch.setattr(local_embedding, "embed", lambda texts, **kwargs: None)

    assert es_client.embed_query("q") is None
    assert es_client.embed_documents(["d"]) is None


def test_local_embedding_is_skipped_in_mock_mode(settings, monkeypatch):
    settings.EMBEDDING_BACKEND = "local"
    settings.USE_MOCK_LLM = True

    def fail_embed(*args, **kwargs):
        raise AssertionError("local_embedding.embed must not be called")

    monkeypatch.setattr(local_embedding, "embed", fail_embed)

    assert es_client.embed_query("q") is None


def test_local_embedding_dim_mismatch_raises_before_delete(settings, monkeypatch):
    settings.EMBEDDING_BACKEND = "local"
    settings.USE_MOCK_LLM = False
    settings.EMBEDDING_DIM = 1536
    monkeypatch.setattr(
        local_embedding, "embed", lambda texts, **kwargs: [[0.1] * 1024 for _ in texts]
    )
    monkeypatch.setattr(es_client, "ensure_index", lambda *args, **kwargs: None)
    es = MagicMock()
    section = {
        "wiki_page_id": "p1",
        "version_id": "v1",
        "page_title": "RRF",
        "section_title": "개요",
        "content": "순위 결합",
        "citations": [],
    }

    with pytest.raises(ServiceUnavailable):
        es_client.index_sections("p1", [section], client=es, index_name="test_idx")
    es.delete_by_query.assert_not_called()
