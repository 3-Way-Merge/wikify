"""collector 앱 요청·응답 DRF Serializer 정의."""

from __future__ import annotations

from rest_framework import serializers

from collector.ingest.extractors import MAX_PDF_BYTES


class NotionCollectRequestSerializer(serializers.Serializer):
    notion_token = serializers.CharField(
        write_only=True,
        allow_blank=False,
        trim_whitespace=True,
    )
    page_url = serializers.CharField(allow_blank=False, max_length=2048)


class UploadSourceRequestSerializer(serializers.Serializer):
    source_type = serializers.ChoiceField(choices=["url", "text", "pdf"])
    title = serializers.CharField(required=False, allow_blank=False, max_length=500)
    url = serializers.CharField(required=False, allow_blank=False, max_length=2048)
    # content_hash는 임의 trim 없이 계산하므로(DB_SPEC §3) 앞뒤 공백도 본문으로 받는다
    text = serializers.CharField(required=False, allow_blank=False, trim_whitespace=False)
    file = serializers.FileField(required=False)

    def validate(self, attrs: dict) -> dict:
        source_type = attrs["source_type"]
        if source_type == "url":
            if not attrs.get("url"):
                raise serializers.ValidationError({"url": ["URL 입력 시 url 필드가 필요합니다."]})
        elif source_type == "text":
            errors: dict[str, list[str]] = {}
            if not attrs.get("title"):
                errors["title"] = ["텍스트 입력 시 title 필드가 필요합니다."]
            if not attrs.get("text"):
                errors["text"] = ["텍스트 입력 시 text 필드가 필요합니다."]
            if errors:
                raise serializers.ValidationError(errors)
        elif source_type == "pdf":
            errors = {}
            if not attrs.get("title"):
                errors["title"] = ["PDF 업로드 시 title 필드가 필요합니다."]
            uploaded = attrs.get("file")
            if uploaded is None:
                errors["file"] = ["PDF 업로드 시 file 필드가 필요합니다."]
            elif getattr(uploaded, "size", 0) > MAX_PDF_BYTES:
                errors["file"] = ["PDF 파일 크기가 허용 상한(5MiB)을 초과했습니다."]
            if errors:
                raise serializers.ValidationError(errors)
        return attrs


class JobAcceptedResponseSerializer(serializers.Serializer):
    job_id = serializers.CharField(source="id")
    job_type = serializers.CharField()
    status = serializers.CharField()
