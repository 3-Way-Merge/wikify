"""collector 앱 DB 모델 (Topic, SourceDocument, SourceVersion, SourceChunk)."""

import uuid

from django.db import models


class Topic(models.Model):
    class Channel(models.TextChoices):
        NEWS = "news", "news"
        RSS = "rss", "rss"
        ARXIV = "arxiv", "arxiv"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    keyword = models.CharField(max_length=120)
    channel = models.CharField(max_length=24, choices=Channel.choices)
    exclude_rules = models.TextField(null=True, blank=True)
    # RSS 채널 전용 피드 주소. 키워드(120자)는 이름으로 쓰고 긴 URL은 여기에 둔다
    feed_url = models.TextField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # 마지막으로 성공한 수집의 시작 시각. 다음 수집은 이 시각 7일 전 이후 글까지 새 글로 본다
    last_collected_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "topic"
        constraints = [
            models.UniqueConstraint(
                fields=["keyword", "channel"],
                name="uq_topic_keyword_channel",
            ),
        ]


class SourceDocument(models.Model):
    class SourceType(models.TextChoices):
        NOTION = "notion", "notion"
        URL = "url", "url"
        PDF = "pdf", "pdf"
        TEXT = "text", "text"
        TOPIC_AUTO = "topic_auto", "topic_auto"
        LOCAL_FILE = "local_file", "local_file"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    topic = models.ForeignKey(Topic, on_delete=models.SET_NULL, null=True, blank=True)
    source_type = models.CharField(max_length=24, choices=SourceType.choices)
    external_id = models.CharField(max_length=255)
    title = models.TextField()
    original_url = models.TextField(null=True, blank=True)
    collected_at = models.DateTimeField(auto_now_add=True)
    # 위키가 인용한 원문은 행을 지울 수 없어(WikiCitation PROTECT) 삭제 시각만 남겨 숨긴다.
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "source_document"
        constraints = [
            models.UniqueConstraint(
                fields=["source_type", "external_id"],
                name="uq_source_document_source_type_external_id",
            ),
        ]


class SourceVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(SourceDocument, on_delete=models.PROTECT)
    version_no = models.IntegerField()
    content_hash = models.CharField(max_length=64)
    body_md = models.TextField()
    metadata_json = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "source_version"
        constraints = [
            models.UniqueConstraint(
                fields=["document", "version_no"],
                name="uq_source_version_document_version_no",
            ),
            models.UniqueConstraint(
                fields=["document", "content_hash"],
                name="uq_source_version_document_content_hash",
            ),
        ]

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        if not self._state.adding or force_update or update_fields is not None:
            raise ValueError("SourceVersion is immutable and cannot be updated.")
        super().save(force_insert=True, using=using)


class SourceChunk(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_version = models.ForeignKey(SourceVersion, on_delete=models.PROTECT)
    locator = models.CharField(max_length=255)
    body_text = models.TextField()
    ordinal = models.IntegerField()

    class Meta:
        db_table = "source_chunk"
        constraints = [
            models.UniqueConstraint(
                fields=["source_version", "locator"],
                name="uq_source_chunk_source_version_locator",
            ),
        ]
