"""F08: 컴파일 시작, 위키 목록·상세, 직접 편집 저장(user_edited 보호, 409 충돌 방지) API 뷰."""

from collections import defaultdict

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers, status
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from config.authentication import HasInternalToken, InternalTokenRequired
from wiki import llm_settings
from wiki.compaction import needs_compaction, start_compaction, versions_since_compaction
from wiki.compiler.service import load_sources, start_compile
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiSchema, WikiVersion
from wiki.services import save_user_edit, start_dreaming
from wiki.versions import current_version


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


def accepted(job: Job) -> Response:
    """202 응답 본문 (docs/CONVENTIONS.md §3)."""
    return Response(
        {"job_id": str(job.id), "job_type": job.job_type, "status": job.status},
        status=status.HTTP_202_ACCEPTED,
    )


class CompileRequestSerializer(serializers.Serializer):
    source_document_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1)
    schema_id = serializers.UUIDField()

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
    queryset = WikiPage.objects.annotate(
        pending_proposal_count=Count("proposal", filter=Q(proposal__status=Proposal.Status.PENDING))
    ).order_by("title", "id")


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

    def _current(self, page):
        cache = getattr(self, "_current_cache", None)
        if cache is None:
            cache = self._current_cache = {}
        if page.pk not in cache:
            cache[page.pk] = current_version(page)
        return cache[page.pk]

    def get_version(self, page):
        return WikiVersionSerializer(self._current(page)).data

    def get_versions_since_compaction(self, page):
        return versions_since_compaction(page, self._current(page))

    def get_needs_compaction(self, page):
        return needs_compaction(page, self._current(page))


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
    """Airflow 전용 Dreaming 트리거 (`X-Internal-Token` 필수)."""

    permission_classes = [InternalTokenRequired]

    def post(self, request):
        return accepted(start_dreaming())


class LlmConnectRequestSerializer(serializers.Serializer):
    # API 키는 접두사로 공급자를 정한다(wiki/credentials.py). 입력값은 오류에 되싣지 않는다.
    api_key = serializers.CharField(write_only=True, max_length=512)


class LlmModelChoiceSerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=24)
    model = serializers.CharField(max_length=100)


class LlmSelectRequestSerializer(serializers.Serializer):
    main = LlmModelChoiceSerializer(required=False)
    light = LlmModelChoiceSerializer(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("main이나 light 중 하나는 보내야 합니다.")
        return attrs


class _LlmSettingsBase(APIView):
    """내부 토큰은 받지 않는다(DAG가 키를 바꾸지 못하게). JSON만 받고 내보낸다."""

    permission_classes = [IsAuthenticated]
    renderer_classes = [JSONRenderer]
    parser_classes = [JSONParser]


class LlmSettingsView(_LlmSettingsBase):
    """연결한 공급자 목록과 기본·라이트·임베딩 선택."""

    http_method_names = ["get", "patch", "options"]

    def get(self, request):
        return Response(llm_settings.current())

    # /api/docs/에서 본문을 넣어 시험할 수 있게 요청 형식을 알린다(FR-21: 화면 전까지 등록 경로)
    @extend_schema(request=LlmSelectRequestSerializer)
    def patch(self, request):
        serializer = LlmSelectRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(llm_settings.select(**serializer.validated_data))


class LlmProviderListView(_LlmSettingsBase):
    """공급자 연결(BYOK). 같은 공급자는 교체한다."""

    http_method_names = ["post", "options"]

    @extend_schema(request=LlmConnectRequestSerializer)
    def post(self, request):
        serializer = LlmConnectRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(llm_settings.connect(serializer.validated_data["api_key"]))


class LlmProviderDetailView(_LlmSettingsBase):
    http_method_names = ["delete", "options"]

    def delete(self, request, provider):
        return Response(llm_settings.disconnect(provider))
