from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from wiki.models import Proposal, WikiPage, WikiVersion
from wiki.review.services import (
    decide_orphans,
    decide_proposal,
    dreaming_orphans,
    latest_briefing,
    rollback,
    timeline_sources,
)
from wiki.views import WikiPageDetailSerializer


class VersionSummarySerializer(serializers.ModelSerializer):
    sources = serializers.SerializerMethodField()

    class Meta:
        model = WikiVersion
        fields = [
            "id",
            "version_no",
            "body_md",
            "change_summary",
            "author_type",
            "created_at",
            "sources",
        ]

    def get_sources(self, version):
        return self.context["sources"].get(version.id, [])


class VersionListView(generics.ListAPIView):
    """버전 목록 겸 이슈 타임라인. Diff는 프론트엔드가 두 버전의 `body_md`로 계산한다."""

    serializer_class = VersionSummarySerializer

    def get_queryset(self):
        self.wiki_page = get_object_or_404(WikiPage, pk=self.kwargs["page_id"])
        return WikiVersion.objects.filter(wiki_page=self.wiki_page).order_by("-version_no")

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if hasattr(self, "wiki_page"):
            context["sources"] = timeline_sources(self.wiki_page)
        return context


class RollbackRequestSerializer(serializers.Serializer):
    version_no = serializers.IntegerField(min_value=1)


class RollbackView(APIView):
    def post(self, request, page_id):
        serializer = RollbackRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        page = rollback(page_id, serializer.validated_data["version_no"])
        return Response(WikiPageDetailSerializer(page).data)


class ProposalSerializer(serializers.ModelSerializer):
    wiki_page_id = serializers.UUIDField()
    base_version_id = serializers.UUIDField()
    wiki_page_title = serializers.CharField(source="wiki_page.title")

    class Meta:
        model = Proposal
        fields = [
            "id",
            "wiki_page_id",
            "base_version_id",
            "reason",
            "candidate_json",
            "status",
            "wiki_page_title",
        ]


class ProposalListView(generics.ListAPIView):
    """승인 대기 제안. Proposal에 생성 시각이 없어 기준 버전이 최근인 순서로 보인다."""

    serializer_class = ProposalSerializer
    queryset = (
        Proposal.objects.filter(status=Proposal.Status.PENDING)
        .select_related("wiki_page", "base_version")
        .order_by("-base_version__created_at", "id")
    )


class DecisionRequestSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["accept", "reject"])


class ProposalDecisionView(APIView):
    def post(self, request, proposal_id):
        serializer = DecisionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        proposal, new_version_no = decide_proposal(
            proposal_id, serializer.validated_data["decision"]
        )
        return Response(
            {
                "id": str(proposal.id),
                "status": proposal.status,
                "wiki_page_id": str(proposal.wiki_page_id),
                "new_version_no": new_version_no,
            }
        )


class BriefingView(APIView):
    def get(self, request):
        briefing = latest_briefing()
        finished_at = briefing["finished_at"]
        if finished_at is not None:
            briefing["finished_at"] = serializers.DateTimeField().to_representation(finished_at)
        return Response(briefing)


class OrphanSerializer(serializers.Serializer):
    wiki_page_id = serializers.UUIDField()
    slug = serializers.CharField()
    title = serializers.CharField()
    source_title = serializers.CharField(allow_blank=True)
    version_no = serializers.IntegerField()
    hidden_at = serializers.DateTimeField()
    before_version_no = serializers.IntegerField(allow_null=True)
    before_body_md = serializers.CharField(allow_blank=True)


class OrphanListView(APIView):
    """Dreaming이 숨긴 뒤 완전 삭제·숨김 유지를 아직 고르지 않은 문서 (docs/SPEC.md §4.2-6)."""

    def get(self, request):
        orphans = dreaming_orphans()
        return Response(
            {"count": len(orphans), "results": OrphanSerializer(orphans, many=True).data}
        )


class OrphanDecisionRequestSerializer(serializers.Serializer):
    wiki_page_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1)
    action = serializers.ChoiceField(choices=["purge", "keep_hidden"])


class OrphanDecisionView(APIView):
    def post(self, request):
        serializer = OrphanDecisionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        page_ids = decide_orphans([str(pk) for pk in data["wiki_page_ids"]], data["action"])
        return Response({"action": data["action"], "wiki_page_ids": page_ids})
