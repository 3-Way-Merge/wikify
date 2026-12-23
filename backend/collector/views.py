"""F02 · F03 · F04: Notion·단건·로컬 폴더 수집, 원문 목록·청크 조회, 관심 토픽 REST API 뷰."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Max
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import generics, serializers, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from collector.auth.authentication import BearerTokenAuthentication
from collector.exceptions import InvalidSourceInputError
from collector.ingest.extractors import MAX_PDF_BYTES
from collector.ingest.local_folder import allowed_folders
from collector.ingest.research import get_research_draft
from collector.models import SourceChunk, SourceDocument, Topic
from collector.serializers import (
    JobAcceptedResponseSerializer,
    LocalFolderCollectRequestSerializer,
    LocalFolderSerializer,
    NotionCollectRequestSerializer,
    NotionPreviewRequestSerializer,
    ResearchDraftRequestSerializer,
    ResearchDraftResponseSerializer,
    SourceChunkSerializer,
    SourceDeleteQuerySerializer,
    SourceDocumentSerializer,
    TopicSerializer,
    UploadSourceRequestSerializer,
)
from collector.services import (
    delete_source,
    preview_notion,
    start_local_folder_collect,
    start_notion_collect,
    start_research_draft,
    start_upload_collect,
)
from collector.topic.services import start_topic_collect
from config.authentication import DEMO_USERNAME, DevBypassAuthentication


class PreviewDemoAuthentication(DevBypassAuthentication):
    # 첫 요청에도 demo 계정을 DB에 생성하지 않는다.
    def authenticate(self, request):
        if settings.DEV_BYPASS_AUTH:
            return get_user_model()(username=DEMO_USERNAME), None
        return None


class NotionPreviewView(APIView):
    authentication_classes = [PreviewDemoAuthentication, BearerTokenAuthentication]

    @extend_schema(request=NotionPreviewRequestSerializer, responses={200: dict})
    def post(self, request):
        serializer = NotionPreviewRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(preview_notion(**serializer.validated_data))


class NotionCollectView(APIView):
    """POST /api/sources/notion/ — Notion 페이지 수집 시작."""

    @extend_schema(
        request=NotionCollectRequestSerializer,
        responses={202: JobAcceptedResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = NotionCollectRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        job = start_notion_collect(
            notion_token=validated["notion_token"],
            page_url=validated["page_url"],
            selected_page_ids=validated.get("selected_page_ids"),
        )
        return Response(
            JobAcceptedResponseSerializer(job).data,
            status=status.HTTP_202_ACCEPTED,
        )


class UploadSourceView(APIView):
    """POST /api/sources/upload/ — URL·PDF·텍스트 단건 입력."""

    parser_classes = [JSONParser, MultiPartParser, FormParser]

    @extend_schema(
        request=UploadSourceRequestSerializer,
        responses={202: JobAcceptedResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = UploadSourceRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        pdf_bytes: bytes | None = None
        if validated["source_type"] == "pdf":
            uploaded = validated["file"]
            # 요청 종료 후 닫힐 UploadedFile 객체 대신 크기 상한을 적용해 순수 bytes만 읽는다
            pdf_bytes = uploaded.read(MAX_PDF_BYTES + 1)
            if len(pdf_bytes) > MAX_PDF_BYTES:
                raise InvalidSourceInputError("PDF 파일 크기가 허용 상한(5MiB)을 초과했습니다.")

        job = start_upload_collect(
            source_type=validated["source_type"],
            title=validated.get("title"),
            url=validated.get("url"),
            text=validated.get("text"),
            pdf_bytes=pdf_bytes,
        )
        return Response(
            JobAcceptedResponseSerializer(job).data,
            status=status.HTTP_202_ACCEPTED,
        )


class LocalFolderListView(APIView):
    """GET /api/sources/local-folders/ — 허용 폴더 목록 (ID·이름만, 경로는 싣지 않는다)."""

    @extend_schema(
        responses={
            200: inline_serializer(
                "LocalFolderListResponse", {"results": LocalFolderSerializer(many=True)}
            )
        }
    )
    def get(self, request: Request) -> Response:
        return Response({"results": LocalFolderSerializer(allowed_folders(), many=True).data})


class LocalFolderCollectView(APIView):
    """POST /api/sources/local/ — 허용 폴더 한 개의 Markdown 가져오기 시작."""

    @extend_schema(
        request=LocalFolderCollectRequestSerializer,
        responses={202: JobAcceptedResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = LocalFolderCollectRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        job = start_local_folder_collect(folder_id=serializer.validated_data["folder_id"])
        return Response(
            JobAcceptedResponseSerializer(job).data,
            status=status.HTTP_202_ACCEPTED,
        )


class ResearchDraftView(APIView):
    """POST /api/sources/research/ — 채팅 주제 조사 및 원문용 Markdown 초안 생성."""

    @extend_schema(
        request=ResearchDraftRequestSerializer,
        responses={202: JobAcceptedResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = ResearchDraftRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        job = start_research_draft(owner_id=str(request.user.pk), **serializer.validated_data)
        return Response(
            JobAcceptedResponseSerializer(job).data,
            status=status.HTTP_202_ACCEPTED,
        )


class ResearchDraftDetailView(APIView):
    """GET /api/sources/research/{draft_id}/ — 요청자에게만 임시 초안을 전달한다."""

    @extend_schema(responses={200: ResearchDraftResponseSerializer})
    def get(self, request: Request, draft_id) -> Response:
        draft = get_research_draft(draft_id=str(draft_id), owner_id=str(request.user.pk))
        response = Response(ResearchDraftResponseSerializer(draft).data)
        response["Cache-Control"] = "no-store"
        return response


class SourceListView(generics.ListAPIView):
    """GET /api/sources/ — 수집된 원문 목록 (수집 순)."""

    serializer_class = SourceDocumentSerializer
    queryset = (
        SourceDocument.objects.filter(archived_at__isnull=True)
        .annotate(latest_version_no=Max("sourceversion__version_no"))
        .order_by("collected_at", "id")
    )


class SourceDetailView(APIView):
    """DELETE /api/sources/{source_document_id}/?orphans=hide|purge — 원문 삭제.

    미인용 원문은 행을 지우고(`deleted`), 인용된 원문과 토픽이 모은 글은 숨긴다(`archived`). 이 원문
    말고는 인용한 원문이 없는 문서는 `orphans`대로 숨기거나 이력째 지우고 그 수를 `orphan_pages`로
    알린다. 남은 원문이 있는 문서가 있으면 다시 구성하는 제안 Job을 시작해 `202`와 `job_id`를 함께
    돌려준다.
    """

    @extend_schema(
        parameters=[SourceDeleteQuerySerializer],
        responses={
            200: inline_serializer(
                "SourceDeleteResponse",
                {"result": serializers.CharField(), "orphan_pages": serializers.IntegerField()},
            ),
            202: inline_serializer(
                "SourceArchiveAcceptedResponse",
                {
                    "result": serializers.CharField(),
                    "orphan_pages": serializers.IntegerField(),
                    "job_id": serializers.CharField(),
                    "job_type": serializers.CharField(),
                    "status": serializers.CharField(),
                },
            ),
        },
    )
    def delete(self, request: Request, source_document_id) -> Response:
        query = SourceDeleteQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        orphans = query.validated_data["orphans"]
        result, job, orphan_pages = delete_source(source_document_id, orphans)
        body = {"result": result, "orphan_pages": orphan_pages}
        if job is None:
            return Response(body)
        return Response(
            {**body, **JobAcceptedResponseSerializer(job).data},
            status=status.HTTP_202_ACCEPTED,
        )


class ChunkDetailView(generics.RetrieveAPIView):
    """GET /api/chunks/{chunk_id}/ — 출처 팝오버용 원문 구간."""

    serializer_class = SourceChunkSerializer
    queryset = SourceChunk.objects.select_related("source_version__document")
    lookup_url_kwarg = "chunk_id"


class TopicListView(generics.ListCreateAPIView):
    """GET/POST /api/topics/ — 관심 토픽 목록 (등록 순)·등록."""

    serializer_class = TopicSerializer
    queryset = Topic.objects.order_by("created_at", "id")


class TopicDetailView(generics.DestroyAPIView):
    """DELETE /api/topics/{topic_id}/ — 관심 토픽 삭제 (수집된 원문의 topic_id는 NULL이 된다)."""

    serializer_class = TopicSerializer  # 응답 본문은 없지만 drf-spectacular가 뷰를 빼지 않게 둔다
    queryset = Topic.objects.all()
    lookup_url_kwarg = "topic_id"


class TopicCollectView(APIView):
    """POST /api/topics/collect/ — 활성 토픽 피드 수집 시작 (SPEC §4.6)."""

    @extend_schema(request=None, responses={202: JobAcceptedResponseSerializer})
    def post(self, request: Request) -> Response:
        return Response(
            JobAcceptedResponseSerializer(start_topic_collect()).data,
            status=status.HTTP_202_ACCEPTED,
        )
