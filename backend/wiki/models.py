"""wiki 앱 DB 모델 (WikiSchema, WikiPage, WikiVersion, WikiCitation, WikiRelation 등)."""

import uuid

from django.db import models


class ImmutableQuerySet(models.QuerySet):
    """만든 뒤 바꾸지 않는 위키 이력 행(DB_SPEC 공통 규칙, §12).

    인스턴스 save()의 가드를 비켜 가는 일괄 UPDATE·DELETE도 막는다.
    """

    def update(self, **kwargs):
        raise ValueError(f"{self.model.__name__} rows are immutable and cannot be updated.")

    def delete(self):
        raise ValueError(f"{self.model.__name__} rows are immutable and cannot be deleted.")


class WikiSchema(models.Model):
    class Mode(models.TextChoices):
        PRESET = "preset", "preset"
        CHAT = "chat", "chat"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    mode = models.CharField(max_length=16, choices=Mode.choices)
    revision = models.IntegerField()
    rules_json = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "wiki_schema"


class WikiPage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.CharField(max_length=255, unique=True)
    title = models.TextField()
    current_version_no = models.IntegerField()
    user_edited = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "wiki_page"


class WikiVersion(models.Model):
    class AuthorType(models.TextChoices):
        LLM = "llm", "llm"
        USER = "user", "user"
        PROPOSAL_ACCEPT = "proposal_accept", "proposal_accept"
        ROLLBACK = "rollback", "rollback"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wiki_page = models.ForeignKey(WikiPage, on_delete=models.PROTECT)
    schema = models.ForeignKey(WikiSchema, on_delete=models.PROTECT)
    version_no = models.IntegerField()
    body_md = models.TextField()
    sentences_json = models.JSONField()
    change_summary = models.TextField(null=True, blank=True)
    author_type = models.CharField(max_length=16, choices=AuthorType.choices)
    metadata_json = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "wiki_version"
        constraints = [
            models.UniqueConstraint(
                fields=["wiki_page", "version_no"],
                name="uq_wiki_version_wiki_page_version_no",
            ),
        ]

    objects = ImmutableQuerySet.as_manager()

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        if not self._state.adding or force_update or update_fields is not None:
            raise ValueError("WikiVersion is immutable and cannot be updated.")
        super().save(force_insert=True, using=using)

    def delete(self, *args, **kwargs):
        raise ValueError("WikiVersion is immutable and cannot be deleted.")


class WikiCitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wiki_version = models.ForeignKey(WikiVersion, on_delete=models.PROTECT)
    sentence_id = models.CharField(max_length=64)
    source_chunk = models.ForeignKey("collector.SourceChunk", on_delete=models.PROTECT)
    quote_text = models.TextField()

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        db_table = "wiki_citation"


class WikiRelation(models.Model):
    class RelationType(models.TextChoices):
        BROADER = "broader", "broader"
        PREREQUISITE = "prerequisite", "prerequisite"
        CONTRASTS = "contrasts", "contrasts"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wiki_version = models.ForeignKey(WikiVersion, on_delete=models.PROTECT)
    target_page = models.ForeignKey(WikiPage, on_delete=models.PROTECT)
    relation_type = models.CharField(max_length=16, choices=RelationType.choices)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        db_table = "wiki_relation"
        constraints = [
            models.UniqueConstraint(
                fields=["wiki_version", "target_page", "relation_type"],
                name="uq_wiki_relation_version_target_type",
            ),
        ]


class Proposal(models.Model):
    class Reason(models.TextChoices):
        CONFLICT = "conflict", "conflict"
        DELETE = "delete", "delete"
        USER_EDITED = "user_edited", "user_edited"

    class Status(models.TextChoices):
        PENDING = "pending", "pending"
        ACCEPTED = "accepted", "accepted"
        REJECTED = "rejected", "rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    wiki_page = models.ForeignKey(WikiPage, on_delete=models.PROTECT)
    base_version = models.ForeignKey(WikiVersion, on_delete=models.PROTECT)
    reason = models.CharField(max_length=24, choices=Reason.choices)
    candidate_json = models.JSONField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)

    class Meta:
        db_table = "proposal"


class Job(models.Model):
    class JobType(models.TextChoices):
        COLLECT = "collect", "collect"
        COMPILE = "compile", "compile"
        DREAMING = "dreaming", "dreaming"
        REINDEX = "reindex", "reindex"
        TOPIC = "topic", "topic"

    class Status(models.TextChoices):
        QUEUED = "queued", "queued"
        RUNNING = "running", "running"
        SUCCEEDED = "succeeded", "succeeded"
        FAILED = "failed", "failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job_type = models.CharField(max_length=24, choices=JobType.choices)
    input_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    result_summary = models.JSONField(null=True, blank=True)
    error_message = models.TextField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "job"


class LlmCredential(models.Model):
    """사용자가 연결한 LLM 공급자 하나 (BYOK·구독 CLI, docs/DB_SPEC.md §13).

    공급자마다 행이 최대 1개다. 기본·라이트 모델은 연결된 공급자 가운데 한 행씩이 맡는다
    (`main_model`·`light_model`이 채워진 행). 키 원문은 저장하지 않고 Fernet 암호문만 둔다.
    """

    class Provider(models.TextChoices):
        OPENAI = "openai", "openai"
        ANTHROPIC = "anthropic", "anthropic"
        GEMINI = "gemini", "gemini"
        GMS = "gms", "gms"
        CLAUDE_CLI = "claude_cli", "claude_cli"
        CODEX_CLI = "codex_cli", "codex_cli"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=24, choices=Provider.choices, unique=True)
    # 구독 CLI(claude_cli·codex_cli)는 키가 없어 NULL이다(로그인은 서버에 설치한 CLI가 가진다)
    api_key_encrypted = models.TextField(null=True, blank=True)
    key_hint = models.CharField(max_length=4, null=True, blank=True)
    # 연결할 때 공급자의 모델 목록 API에서 불러온 채팅 모델.
    # 목록 API가 없거나 실패하면 NULL(카탈로그)
    listed_models = models.JSONField(null=True, blank=True)
    # 이 연결이 기본·라이트 모델을 맡으면 그 모델. 전체에서 각각 한 행만 채운다
    main_model = models.CharField(max_length=100, null=True, blank=True)
    light_model = models.CharField(max_length=100, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "llm_credential"
