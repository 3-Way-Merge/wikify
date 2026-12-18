import pytest

from search_rag import es_client
from search_rag.chatbot import _rrf_weights


def _hit(doc_id, score):
    source = {
        "wiki_page_id": doc_id,
        "version_id": f"{doc_id}-v1",
        "section_title": doc_id,
        "content": doc_id,
        "citations": [],
    }
    return {"_id": doc_id, "_score": score, "_source": source}


def test_rrf_weights_change_top_hit_and_default_is_unweighted():
    bm25 = [_hit("kw", 5.0), _hit("vec", 1.0)]
    knn = [_hit("vec", 0.9), _hit("kw", 0.5)]

    def top(**kwargs):
        return es_client.rrf_fuse(bm25, knn, top_k=2, **kwargs)[0]["wiki_page_id"]

    assert top(weights=(2.0, 1.0)) == "kw"
    assert top(weights=(1.0, 2.0)) == "vec"
    # 동점이면 벡터 점수가 높은 쪽이 앞선다(가중치 도입 전과 같은 결과)
    default = es_client.rrf_fuse(bm25, knn, top_k=2)
    assert default == es_client.rrf_fuse(bm25, knn, top_k=2, weights=(1.0, 1.0))
    assert default[0]["wiki_page_id"] == "vec" and default[0]["score"] == round(1 / 61 + 1 / 62, 6)


@pytest.mark.parametrize(
    ("query", "weights"),
    [
        ("청킹 500토큰", (2.0, 1.0)),
        ("`search_wiki` 반환값", (2.0, 1.0)),
        ("rrf_fuse 결합", (2.0, 1.0)),
        ("es_client.py 역할", (2.0, 1.0)),
        ("embedQuery 함수", (2.0, 1.0)),
        ("hybrid search combining keyword and vector", (1.0, 2.0)),
        ("뜻이 비슷한 문서를 찾아내는 방법", (1.0, 2.0)),
        ("하이브리드 검색 원리", (1.0, 1.0)),
    ],
)
def test_rrf_weights_classify_query(query, weights):
    assert _rrf_weights(query) == weights
