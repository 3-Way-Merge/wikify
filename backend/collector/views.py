"""F02 · F03: Notion·단건(URL/PDF/텍스트) 수집 REST API 뷰."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from collector.exceptions import InvalidSourceInputError
from collector.ingest.extractors import MAX_PDF_BYTES
from collector.serializers import (
    JobAcceptedResponseSerializer,
    NotionCollectRequestSerializer,
    UploadSourceRequestSerializer,
)
from collector.services import start_notion_collect, start_upload_collect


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
