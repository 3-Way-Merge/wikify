import pytest

from search_rag import contracts


@pytest.fixture(autouse=True)
def reindex_calls(settings, monkeypatch):
    """실제 LLM·ES 없이 돌도록 Mock LLM·DB 검색을 켜고 재색인 호출만 기록한다."""
    settings.USE_MOCK_LLM = True
    settings.SEARCH_BACKEND = "db"
    settings.LLM_API_KEY = "sk-ant-test-key-0000000000"
    settings.LLM_MODEL = settings.EMBEDDING_MODEL = ""
    settings.NOTION_API_TOKEN = ""  # 개발자 .env에 토큰이 있어도 실제 Notion을 부르지 않는다
    calls = []
    monkeypatch.setattr(contracts, "reindex_wiki_page", calls.append)
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": [])
    return calls
