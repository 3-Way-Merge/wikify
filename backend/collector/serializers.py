"""collector 앱 요청·응답 DRF Serializer 정의."""

from __future__ import annotations

from urllib.parse import urlsplit

from rest_framework import serializers

from collector.ingest.extractors import MAX_PDF_BYTES
from collector.models import SourceChunk, SourceDocument, Topic
from collector.services import create_topic


class NotionRequestSerializer(serializers.Serializer):
    notion_token = serializers.CharField(
        write_only=True,
        allow_blank=False,
        trim_whitespace=True,
    )
    page_url = serializers.CharField(allow_blank=False, max_length=2048)


class NotionPreviewRequestSerializer(NotionRequestSerializer):
    # 직전 미리보기의 next_cursor. 서버가 서명한 값이라 내용은 서비스에서 서명으로 검증한다
    cursor = serializers.CharField(required=False, allow_blank=False, trim_whitespace=False)


# 미리보기 전용 cursor가 수집 요청에 섞이지 않도록 공통 부모를 따로 상속한다
class NotionCollectRequestSerializer(NotionRequestSerializer):
    selected_page_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, min_length=1
    )

    def validate_selected_page_ids(self, ids):
        return list(dict.fromkeys(i.hex for i in ids))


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


class LocalFolderCollectRequestSerializer(serializers.Serializer):
    folder_id = serializers.CharField(max_length=64)


class ResearchDraftRequestSerializer(serializers.Serializer):
    topic = serializers.CharField(allow_blank=False, max_length=500)
    use_web_search = serializers.BooleanField(required=False, default=True)


class ResearchDraftResponseSerializer(serializers.Serializer):
    stage = serializers.CharField()
    topic = serializers.CharField()
    title = serializers.CharField()
    filename = serializers.CharField()
    summary = serializers.CharField()
    body_md = serializers.CharField()
    web_search_requested = serializers.BooleanField()
    web_search_used = serializers.BooleanField()
    sources = serializers.ListField(child=serializers.DictField(child=serializers.CharField()))


class LocalFolderSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()


class SourceDeleteQuerySerializer(serializers.Serializer):
    # 삭제하는 원문 말고는 인용한 원문이 없는 위키 문서(고아)를 숨길지, 이력째 지울지 (SPEC §4.4)
    orphans = serializers.ChoiceField(choices=["hide", "purge"], default="hide")


class JobAcceptedResponseSerializer(serializers.Serializer):
    job_id = serializers.CharField(source="id")
    job_type = serializers.CharField()
    status = serializers.CharField()


class SourceDocumentSerializer(serializers.ModelSerializer):
    topic_id = serializers.UUIDField(read_only=True)
    latest_version_no = serializers.IntegerField(read_only=True)

    class Meta:
        model = SourceDocument
        fields = [
            "id",
            "topic_id",
            "source_type",
            "external_id",
            "title",
            "original_url",
            "collected_at",
            "latest_version_no",
        ]


class ChunkDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SourceDocument
        fields = ["id", "title", "source_type", "original_url", "collected_at"]


class SourceChunkSerializer(serializers.ModelSerializer):
    source_version_id = serializers.UUIDField(read_only=True)
    version_no = serializers.IntegerField(source="source_version.version_no", read_only=True)
    # 문서 최초 수집 시각이 아니라 이 청크가 속한 원문 버전의 수집 시각 (FR-10 "수집 당시 날짜")
    version_collected_at = serializers.DateTimeField(
        source="source_version.created_at", read_only=True
    )
    document = ChunkDocumentSerializer(source="source_version.document", read_only=True)

    class Meta:
        model = SourceChunk
        fields = [
            "id",
            "source_version_id",
            "version_no",
            "version_collected_at",
            "locator",
            "body_text",
            "ordinal",
            "document",
        ]


class TopicSerializer(serializers.ModelSerializer):
    feed_url = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, max_length=2048
    )

    class Meta:
        model = Topic
        fields = [
            "id",
            "keyword",
            "channel",
            "exclude_rules",
            "feed_url",
            "is_active",
            "created_at",
            "last_collected_at",
        ]
        read_only_fields = ["id", "is_active", "created_at", "last_collected_at"]
        # 유니크 제약 자동 검증기는 중복을 400으로 돌려주므로 끄고 create_topic의 409를 쓴다
        validators = []

    def validate(self, attrs: dict) -> dict:
        # RSS는 키워드를 이름으로 쓰고 피드 주소를 따로 받는다. 다른 채널은 키워드로 피드를 만든다
        feed_url = (attrs.get("feed_url") or "").strip() or None
        if attrs["channel"] != Topic.Channel.RSS:
            if feed_url:
                raise serializers.ValidationError({"feed_url": ["RSS 토픽에만 쓸 수 있습니다."]})
        else:
            try:
                parsed = urlsplit(feed_url or "")
                valid = parsed.scheme in ("http", "https") and bool(parsed.hostname)
            except ValueError:
                valid = False
            if not valid or "@" in parsed.netloc:
                raise serializers.ValidationError(
                    {"feed_url": ["RSS 토픽은 http 또는 https 피드 주소가 필요합니다."]}
                )
        attrs["feed_url"] = feed_url
        return attrs

    def to_representation(self, instance) -> dict:
        data = super().to_representation(instance)
        # 비공개 피드는 `?` 뒤에 토큰을 싣고, 파라미터 이름만으로는 토큰인지 가릴 수 없다
        if "?" in (data["feed_url"] or ""):
            data["feed_url"] = data["feed_url"].split("?")[0] + "?…"
        return data

    def create(self, validated_data):
        return create_topic(**validated_data)
