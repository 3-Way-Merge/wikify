"""collector 앱 URL 라우팅 (config/urls.py에서 path("api/", include("collector.urls"))로 연결)."""

from django.urls import path

from collector.views import (
    ChunkDetailView,
    NotionCollectView,
    SourceListView,
    UploadSourceView,
)

urlpatterns = [
    path("sources/", SourceListView.as_view(), name="source-list"),
    path("sources/notion/", NotionCollectView.as_view(), name="sources-notion"),
    path("sources/upload/", UploadSourceView.as_view(), name="sources-upload"),
    path("chunks/<uuid:chunk_id>/", ChunkDetailView.as_view(), name="chunk-detail"),
]
