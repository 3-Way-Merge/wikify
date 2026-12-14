from django.urls import path

from wiki.review.views import (
    BriefingView,
    ProposalDecisionView,
    ProposalListView,
    RollbackView,
    VersionListView,
)
from wiki.schema.views import SchemaChatView, WikiSchemaListView
from wiki.views import (
    CompactView,
    CompileView,
    DreamingRunView,
    JobDetailView,
    LlmProviderDetailView,
    LlmProviderListView,
    LlmSettingsView,
    WikiPageDetailView,
    WikiPageListView,
)

urlpatterns = [
    path("jobs/<uuid:job_id>/", JobDetailView.as_view(), name="job-detail"),
    path("llm-settings/", LlmSettingsView.as_view(), name="llm-settings"),
    path("llm-settings/providers/", LlmProviderListView.as_view(), name="llm-providers"),
    path(
        "llm-settings/providers/<str:provider>/",
        LlmProviderDetailView.as_view(),
        name="llm-provider-detail",
    ),
    path("schemas/", WikiSchemaListView.as_view(), name="schema-list"),
    path("schemas/chat/", SchemaChatView.as_view(), name="schema-chat"),
    path("wiki/compile/", CompileView.as_view(), name="wiki-compile"),
    path("wiki/pages/", WikiPageListView.as_view(), name="wiki-page-list"),
    path("wiki/pages/<uuid:page_id>/", WikiPageDetailView.as_view(), name="wiki-page-detail"),
    path("wiki/pages/<uuid:page_id>/versions/", VersionListView.as_view(), name="wiki-versions"),
    path("wiki/pages/<uuid:page_id>/rollback/", RollbackView.as_view(), name="wiki-rollback"),
    path("wiki/pages/<uuid:page_id>/compact/", CompactView.as_view(), name="wiki-compact"),
    path("proposals/", ProposalListView.as_view(), name="proposal-list"),
    path(
        "proposals/<uuid:proposal_id>/decision/",
        ProposalDecisionView.as_view(),
        name="proposal-decision",
    ),
    path("briefing/latest/", BriefingView.as_view(), name="briefing-latest"),
    path("internal/dreaming/run/", DreamingRunView.as_view(), name="internal-dreaming-run"),
]
