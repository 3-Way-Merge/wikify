import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from collector.models import SourceChunk, SourceDocument
from search_rag import contracts


@pytest.fixture
def demo(db):
    call_command("loaddata", "demo", verbosity=0)


def test_dreaming_fixture_adds_three_nightly_sources_on_top_of_demo(demo):
    call_command("loaddata", "dreaming", verbosity=0)

    titles = set(SourceDocument.objects.values_list("title", flat=True))
    assert SourceDocument.objects.count() == 5
    assert {"하이브리드 검색에서 RRF를 쓰는 이유", "성수동 카페 방문 후기"} <= titles
    assert SourceChunk.objects.filter(source_version__document__source_type="url").count() > 0


def test_reindex_wiki_reindexes_every_page(demo, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(contracts, "reindex_wiki_page", calls.append)

    call_command("reindex_wiki")

    assert len(calls) == 5
    assert "재색인 5건, 실패 0건" in capsys.readouterr().out


def test_reindex_wiki_reports_failures_and_unimplemented_backend(demo, monkeypatch):
    def flaky(page_id):
        raise ConnectionError("es down with secret-xyz")

    monkeypatch.setattr(contracts, "reindex_wiki_page", flaky)
    with pytest.raises(CommandError) as failure:
        call_command("reindex_wiki")
    assert "ConnectionError" in str(failure.value) and "secret-xyz" not in str(failure.value)
