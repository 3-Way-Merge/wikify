"""시연 대본(README §1.5) 2·4·5행을 실제 `search_rag.contracts`로 끝까지 돌린다.

conftest가 모든 테스트에서 `search_wiki`를 빈 결과로 바꿔 두므로, 이 파일만은 진짜 함수를
되돌려 놓는다. 검색 구현이 없으면 Dreaming이 원문마다 실패하는 것을 테스트가 보게 하려고.
"""

from pathlib import Path

from django.core.management import call_command

from search_rag import contracts
from wiki.compiler import mock
from wiki.compiler.service import compile_sources
from wiki.services import run_dreaming

REAL_SEARCH = contracts.search_wiki  # conftest의 autouse 패치보다 먼저 잡는다
DOC_IDS = ["00000002-0000-4000-8000-000000000001", "00000002-0000-4000-8000-000000000002"]
SCHEMA_ID = "00000005-0000-4000-8000-000000000001"


def test_demo_script_runs_through_the_real_search(db, monkeypatch, settings):
    monkeypatch.setattr(contracts, "search_wiki", REAL_SEARCH)
    monkeypatch.setattr(
        mock, "RECORDINGS_DIR", Path(settings.BASE_DIR) / "seeds" / "llm_recordings"
    )
    call_command("loaddata", "demo_sources", verbosity=0)
    call_command("loaddata", "dreaming", verbosity=0)

    compiled = compile_sources(DOC_IDS, SCHEMA_ID)
    dreamed = run_dreaming()

    assert compiled["pages_created"] == 6 and compiled["failed_pages"] == []
    assert dreamed["failed_source_version_ids"] == []
    counts = {k: dreamed[k] for k in ("sources_read", "pages_updated", "proposals_created")}
    assert counts == {"sources_read": 3, "pages_updated": 2, "proposals_created": 3}
