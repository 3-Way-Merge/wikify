import pytest

from collector.ingest import notion


@pytest.fixture(autouse=True)
def _no_notion_rate_limit_wait(monkeypatch):
    # 테스트가 실제로 잠들거나 앞 테스트가 남긴 대기 시각 때문에 제한 시간을 넘기지 않게 한다.
    monkeypatch.setattr(notion, "MIN_REQUEST_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(notion, "_next_allowed_at", 0.0)
    monkeypatch.setattr(notion, "_sleep", lambda _seconds: None)
