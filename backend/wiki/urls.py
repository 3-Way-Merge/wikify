from django.urls import path

from wiki.review.views import (
    BriefingView,
    OrphanDecisionView,
    OrphanListView,
    ProposalDecisionView,
    ProposalListView,
    RollbackView,
    VersionListView,
)
from wiki.schema.views import RecommendationView, WikiSchemaDetailView, WikiSchemaListView
from wiki.views import (
    ActiveJobsView,
    CompactView,
    CompileView,
    DreamingRunView,
    InternalDreamingRunView,
    JobDetailView,
    JobListView,
    ReindexView,
    WikiPageDetailView,
    WikiPageListView,
)

urlpatterns = [
    path("jobs/", JobListView.as_view(), name="job-list"),
    path("jobs/active/", ActiveJobsView.as_view()),
    path("jobs/<uuid:job_id>/", JobDetailView.as_view(), name="job-detail"),
    path("schemas/recommend/", RecommendationView.as_view()),
    path("schemas/", WikiSchemaListView.as_view(), name="schema-list"),
    path("schemas/<uuid:schema_id>/", WikiSchemaDetailView.as_view()),
    path("wiki/reindex/", ReindexView.as_view()),
    path("wiki/compile/", CompileView.as_view(), name="wiki-compile"),
    path("wiki/dreaming/run/", DreamingRunView.as_view(), name="wiki-dreaming-run"),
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
    path("wiki/orphans/", OrphanListView.as_view(), name="wiki-orphans"),
    path("wiki/orphans/decision/", OrphanDecisionView.as_view(), name="wiki-orphan-decision"),
    path("internal/dreaming/run/", InternalDreamingRunView.as_view(), name="internal-dreaming-run"),
]
