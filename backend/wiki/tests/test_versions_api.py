import json
import pathlib

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from wiki.models import WikiPage, WikiVersion

API_EXAMPLES = pathlib.Path(__file__).resolve().parents[3] / "docs/contracts/api_examples.json"
RAG_ID = "00000006-0000-4000-8000-000000000001"
UNKNOWN_ID = "00000006-0000-4000-8000-000000000099"


@pytest.fixture
def api(db, settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    return APIClient()


def _example(endpoint):
    return json.loads(API_EXAMPLES.read_text(encoding="utf-8"))[endpoint]["examples"][0]


def _edit(api, base, text):
    v1 = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=1).body_md
    body = {"base_version_no": base, "body_md": v1.replace("덕분에 모델이", text)}
    return api.put(f"/api/wiki/pages/{RAG_ID}/", body, format="json")


def test_versions_are_listed_newest_first_with_contract_keys(api):
    _edit(api, 1, "덕분에 LLM이")

    body = api.get(f"/api/wiki/pages/{RAG_ID}/versions/").json()

    expected = _example("GET /api/wiki/pages/{page_id}/versions/")["body"]
    assert set(body) == set(expected)
    assert set(body["results"][0]) == set(expected["results"][0])
    assert [v["version_no"] for v in body["results"]] == [2, 1]


def test_versions_of_unknown_page_returns_404(api):
    assert api.get(f"/api/wiki/pages/{UNKNOWN_ID}/versions/").status_code == 404


def test_rollback_copies_old_version_as_new_one(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    _edit(api, 1, "덕분에 LLM이")
    v1 = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=1)
    v2_body = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=2).body_md
    reindex_calls.clear()

    with django_capture_on_commit_callbacks(execute=True):
        response = api.post(f"/api/wiki/pages/{RAG_ID}/rollback/", {"version_no": 1}, format="json")

    data = response.json()
    assert response.status_code == 200
    assert set(data) == set(_example("POST /api/wiki/pages/{page_id}/rollback/")["body"])
    assert data["current_version_no"] == 3 and data["user_edited"] is False
    assert data["version"]["author_type"] == "rollback"
    assert data["version"]["change_summary"] == "버전 1로 되돌리기"
    assert data["version"]["body_md"] == v1.body_md
    assert [s["citations"] for s in data["version"]["sentences"]][0]
    assert WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=2).body_md == v2_body
    assert reindex_calls == [RAG_ID]


def test_rollback_to_user_edited_version_keeps_protection(api):
    _edit(api, 1, "덕분에 LLM이")
    _edit(api, 2, "덕분에 우리 모델이")

    response = api.post(f"/api/wiki/pages/{RAG_ID}/rollback/", {"version_no": 2}, format="json")

    assert response.json()["current_version_no"] == 4
    assert response.json()["user_edited"] is True


def test_rollback_to_unknown_version_returns_404(api):
    response = api.post(f"/api/wiki/pages/{RAG_ID}/rollback/", {"version_no": 9}, format="json")

    assert response.status_code == 404
    assert response.json()["error_code"] == "NOT_FOUND"


def test_rollback_to_identical_content_still_records_rollback_version(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    v1_body = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=1).body_md
    WikiPage.objects.filter(pk=RAG_ID).update(user_edited=True)

    with django_capture_on_commit_callbacks(execute=True):
        response = api.post(f"/api/wiki/pages/{RAG_ID}/rollback/", {"version_no": 1}, format="json")

    data = response.json()
    assert data["current_version_no"] == 2 and data["user_edited"] is False
    assert data["version"]["author_type"] == "rollback" and data["version"]["body_md"] == v1_body
    assert reindex_calls == [RAG_ID]


def test_timeline_lists_only_newly_cited_sources_per_version(api):
    _edit(api, 1, "덕분에 LLM이")

    results = api.get(f"/api/wiki/pages/{RAG_ID}/versions/").json()["results"]

    sources = {v["version_no"]: v["sources"] for v in results}
    assert [s["title"] for s in sources[1]] == ["RAG 스터디 노트"]
    assert set(sources[1][0]) == {"document_id", "title", "original_url", "collected_at"}
    assert sources[2] == []
