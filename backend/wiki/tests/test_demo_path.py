"""시연 핵심 경로(컴파일 → 실제 search_wiki 검색 → Dreaming)를 끝까지 돌린다.

conftest가 모든 테스트에서 `search_wiki`를 빈 결과로 바꿔 두므로, 이 파일만은 진짜 함수를
되돌려 놓아 검색-Dreaming 연동이 실제로 동작하는지 확인한다.
"""

from django.core.management import call_command

from search_rag import contracts
from wiki.compiler.service import compile_sources
from wiki.services import run_dreaming

REAL_SEARCH = contracts.search_wiki
DOC_IDS = ["00000002-0000-4000-8000-000000000001", "00000002-0000-4000-8000-000000000002"]
SCHEMA_ID = "00000005-0000-4000-8000-000000000001"


def test_demo_script_runs_through_the_real_search(db, monkeypatch):
    monkeypatch.setattr(contracts, "search_wiki", REAL_SEARCH)
    call_command("loaddata", "demo_sources", verbosity=0)
    call_command("loaddata", "dreaming", verbosity=0)

    compiled = compile_sources(DOC_IDS, SCHEMA_ID)
    dreamed = run_dreaming()

    assert compiled["pages_created"] == 2 and compiled["failed_pages"] == []
    assert dreamed["failed_source_version_ids"] == []
    assert dreamed["sources_read"] == 3
    assert dreamed["pages_updated"] >= 1
