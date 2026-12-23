"""collector 앱 URL 라우팅 (config/urls.py에서 path("api/", include("collector.urls"))로 연결)."""

from django.urls import path

from collector.auth.views import GoogleLoginView
from collector.views import (
    ChunkDetailView,
    LocalFolderCollectView,
    LocalFolderListView,
    NotionCollectView,
    NotionPreviewView,
    ResearchDraftDetailView,
    ResearchDraftView,
    SourceDetailView,
    SourceListView,
    TopicCollectView,
    TopicDetailView,
    TopicListView,
    UploadSourceView,
)

urlpatterns = [
    path("auth/google/", GoogleLoginView.as_view(), name="auth-google"),
    path("sources/", SourceListView.as_view(), name="source-list"),
    path("sources/notion/preview/", NotionPreviewView.as_view(), name="sources-notion-preview"),
    path("sources/notion/", NotionCollectView.as_view(), name="sources-notion"),
    path("sources/upload/", UploadSourceView.as_view(), name="sources-upload"),
    path("sources/local-folders/", LocalFolderListView.as_view(), name="sources-local-folders"),
    path("sources/local/", LocalFolderCollectView.as_view(), name="sources-local"),
    path("sources/research/", ResearchDraftView.as_view(), name="sources-research"),
    path(
        "sources/research/<uuid:draft_id>/",
        ResearchDraftDetailView.as_view(),
        name="sources-research-detail",
    ),
    path("sources/<uuid:source_document_id>/", SourceDetailView.as_view(), name="source-detail"),
    path("chunks/<uuid:chunk_id>/", ChunkDetailView.as_view(), name="chunk-detail"),
    path("topics/", TopicListView.as_view(), name="topic-list"),
    path("topics/collect/", TopicCollectView.as_view(), name="topic-collect"),
    path("topics/<uuid:topic_id>/", TopicDetailView.as_view(), name="topic-detail"),
]
