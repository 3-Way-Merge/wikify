"""F08: 컴파일 시작, 위키 목록·상세, 직접 편집 저장(user_edited 보호, 409 충돌 방지) API 뷰."""

from collections import defaultdict

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.authentication import HasInternalToken, InternalTokenRequired
from wiki.compaction import needs_compaction, start_compaction, versions_since_compaction
from wiki.compiler.service import load_sources, start_compile
from wiki.jobs import QUEUED_ORPHAN_AFTER, RUNNING_ORPHAN_AFTER
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.services import save_user_edit, start_dreaming
from wiki.versions import current_version, start_reindex, visible_pages


class JobSerializer(serializers.ModelSerializer):
    job_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = Job
        fields = [
            "job_id",
            "job_type",
            "status",
            "result_summary",
            "error_message",
            "started_at",
            "finished_at",
        ]


class JobDetailView(generics.RetrieveAPIView):
    # Airflow DAG도 내부 토큰으로 Job 결과를 확인한다
    permission_classes = [IsAuthenticated | HasInternalToken]
    queryset = Job.objects.all()
    serializer_class = JobSerializer
    lookup_url_kwarg = "job_id"


class JobListSerializer(serializers.ModelSerializer):
    job_id = serializers.UUIDField(source="id", read_only=True)

    class Meta:
        model = Job
        fields = [
            "job_id",
            "job_type",
            "status",
            "error_message",
            "created_at",
            "started_at",
            "finished_at",
        ]


class JobListView(generics.ListAPIView):
    """문제 해결 로그의 최근 작업 20건 (docs/SPEC.md §2).

    복사해 공유하는 화면이라 원문 제목·경로가 들어갈 수 있는 result_summary는 싣지 않는다.
    error_message는 wiki/jobs.py가 고정 문구만 쓴다.
    """

    serializer_class = JobListSerializer
    pagination_class = None
    queryset = Job.objects.order_by("-created_at")[:20]


def accepted(job: Job) -> Response:
    """202 응답 본문 (docs/CONVENTIONS.md §3)."""
    return Response(
        {"job_id": str(job.id), "job_type": job.job_type, "status": job.status},
        status=status.HTTP_202_ACCEPTED,
    )


class CompileRequestSerializer(serializers.Serializer):
    source_document_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1)
    schema_id = serializers.UUIDField()
    source_version_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, min_length=1
    )

    def validate_schema_id(self, value):
        if not WikiSchema.objects.filter(pk=value).exists():
            raise serializers.ValidationError("없는 스키마입니다.")
        return value

    def validate_source_document_ids(self, value):
        ids = list(dict.fromkeys(value))
        ready = {document.id for document, chunks in load_sources(ids) if chunks}
        missing = [str(i) for i in ids if i not in ready]
        if missing:
            raise serializers.ValidationError(f"청크가 있는 원문이 아닙니다: {', '.join(missing)}")
        return ids


class CompileView(APIView):
    def post(self, request):
        serializer = CompileRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return accepted(start_compile(**serializer.validated_data))


class ActiveJobsView(APIView):
    def get(self, request):
        now = timezone.now()
        active = Job.objects.filter(
            Q(status="queued", created_at__gte=now - QUEUED_ORPHAN_AFTER)
            | Q(status="running", started_at__gte=now - RUNNING_ORPHAN_AFTER)
        )
        return Response({"active": active.exists()})


class ReindexView(APIView):
    def post(self, request):
        return accepted(start_reindex())


class WikiPageSerializer(serializers.ModelSerializer):
    pending_proposal_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = WikiPage
        fields = [
            "id",
            "slug",
            "title",
            "current_version_no",
            "user_edited",
            "updated_at",
            "pending_proposal_count",
        ]


class WikiPageListView(generics.ListAPIView):
    serializer_class = WikiPageSerializer
    queryset = (
        visible_pages()
        .annotate(
            pending_proposal_count=Count(
                "proposal", filter=Q(proposal__status=Proposal.Status.PENDING)
            )
        )
        .order_by("title", "id")
    )


class WikiVersionSerializer(serializers.ModelSerializer):
    schema_id = serializers.UUIDField()
    sentences = serializers.SerializerMethodField()

    class Meta:
        model = WikiVersion
        fields = [
            "id",
            "version_no",
            "schema_id",
            "body_md",
            "metadata_json",
            "change_summary",
            "author_type",
            "created_at",
            "sentences",
        ]

    def get_sentences(self, version):
        citations = defaultdict(list)
        rows = WikiCitation.objects.filter(wiki_version=version).select_related(
            "source_chunk__source_version__document"
        )
        for c in rows:
            citations[c.sentence_id].append(
                {
                    "source_chunk_id": str(c.source_chunk_id),
                    "quote_text": c.quote_text,
                    "original_url": c.source_chunk.source_version.document.original_url,
                }
            )
        return [{**s, "citations": citations[s["sentence_id"]]} for s in version.sentences_json]


class WikiPageDetailSerializer(serializers.ModelSerializer):
    version = serializers.SerializerMethodField()
    versions_since_compaction = serializers.SerializerMethodField()
    needs_compaction = serializers.SerializerMethodField()

    class Meta:
        model = WikiPage
        fields = [
            "id",
            "slug",
            "title",
            "current_version_no",
            "user_edited",
            "versions_since_compaction",
            "needs_compaction",
            "updated_at",
            "version",
        ]

    def get_version(self, page):
        return WikiVersionSerializer(current_version(page)).data

    def get_versions_since_compaction(self, page):
        return versions_since_compaction(page, current_version(page))

    def get_needs_compaction(self, page):
        return needs_compaction(page, current_version(page))


class CompactRequestSerializer(serializers.Serializer):
    schema_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_schema_id(self, value):
        if value is not None and not WikiSchema.objects.filter(pk=value).exists():
            raise serializers.ValidationError("없는 스키마입니다.")
        return value


class CompactView(APIView):
    """문서 다듬기·재구성(Compaction) 비동기 실행 (docs/SPEC.md §7.2, §8.2)."""

    def post(self, request, page_id):
        serializer = CompactRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        return accepted(start_compaction(page_id, serializer.validated_data.get("schema_id")))


class WikiPageUpdateSerializer(serializers.Serializer):
    # slug·title은 읽기 전용이라 받지 않는다 (docs/SPEC.md §8.1 slug 불변)
    base_version_no = serializers.IntegerField()
    body_md = serializers.CharField(trim_whitespace=False)
    change_summary = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class WikiPageDetailView(APIView):
    def get(self, request, page_id):
        page = get_object_or_404(WikiPage, pk=page_id)
        return Response(WikiPageDetailSerializer(page).data)

    def put(self, request, page_id):
        serializer = WikiPageUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        page = save_user_edit(page_id, **serializer.validated_data)
        return Response(WikiPageDetailSerializer(page).data)


class DreamingRunView(APIView):
    """로컬 UI용 Dreaming 비동기 실행 트리거."""

    permission_classes = [IsAuthenticated | HasInternalToken]

    def post(self, request):
        return accepted(start_dreaming())


class InternalDreamingRunView(APIView):
    """내부 토큰 전용 Dreaming 트리거 (`X-Internal-Token` 필수)."""

    permission_classes = [InternalTokenRequired]

    def post(self, request):
        return accepted(start_dreaming())
