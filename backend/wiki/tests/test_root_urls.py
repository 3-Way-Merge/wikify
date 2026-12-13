import uuid

from django.urls import resolve

from collector.views import NotionCollectView, UploadSourceView


def test_collector_routes_are_served_under_api():
    assert resolve("/api/sources/notion/").func.view_class is NotionCollectView
    assert resolve("/api/sources/upload/").func.view_class is UploadSourceView


def test_wiki_routes_still_resolve_next_to_collector():
    assert resolve(f"/api/jobs/{uuid.uuid4()}/").func.view_class.__module__ == "wiki.views"
