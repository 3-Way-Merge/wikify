"""search_rag 앱 DB 모델 (ChatLog)."""

import uuid

from django.db import models


class ChatLog(models.Model):
    class RetrievalMode(models.TextChoices):
        KEYWORD = "keyword", "keyword"
        VECTOR = "vector", "vector"
        HYBRID = "hybrid", "hybrid"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    question = models.TextField()
    answer = models.TextField(null=True, blank=True)
    citations_json = models.JSONField(null=True, blank=True)
    retrieval_mode = models.CharField(max_length=16, choices=RetrievalMode.choices)
    latency_ms = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    session_id = models.UUIDField(null=True, blank=True)

    class Meta:
        db_table = "chat_log"
