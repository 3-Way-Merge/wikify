import pytest

from search_rag import contracts
from wiki import llm_settings
from wiki.compiler import mock


def _no_network(*args, **kwargs):
    raise llm_settings.httpx.ConnectError("tests do not call providers")


@pytest.fixture(autouse=True)
def reindex_calls(settings, monkeypatch, tmp_path):
    """실제 LLM·검색 구현 없이 돌도록 Mock LLM을 켜고 재색인 호출만 기록한다."""
    settings.USE_MOCK_LLM = True
    # 개발자 .env에 기대지 않도록 서버 키·모델 설정을 고정한다(가짜 Anthropic 키, 모델은 기본값)
    settings.LLM_API_KEY = "sk-ant-test-key-0000000000"
    settings.LLM_MODEL = settings.LLM_LIGHT_MODEL = settings.EMBEDDING_MODEL = ""
    # 커밋된 녹화가 기계적 Mock을 기대하는 테스트를 바꾸지 않게 기본은 빈 녹화 폴더
    monkeypatch.setattr(mock, "RECORDINGS_DIR", tmp_path / "no-recordings")
    calls = []
    monkeypatch.setattr(contracts, "reindex_wiki_page", calls.append)
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": [])
    # 공급자 모델 목록 API를 부르지 않는다(연결 실패로 보고 카탈로그를 쓴다)
    monkeypatch.setattr(llm_settings.httpx, "get", _no_network)
    return calls
