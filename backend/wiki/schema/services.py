"""위키 스키마 조회·생성 서비스."""

import hashlib
import json
import re

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from rest_framework.exceptions import ValidationError

from collector.models import SourceChunk, SourceVersion
from wiki import llm
from wiki.errors import LlmOutputInvalid
from wiki.jobs import SOURCE_LOCK, start_job_once
from wiki.locks import advisory_xact_lock
from wiki.models import Job, WikiSchema
from wiki.schema.rules import Category, RecommendedTree, RulesJson


def next_revision(name: str) -> int:
    """같은 이름 스키마의 다음 개정 번호. 처음이면 1."""
    latest = WikiSchema.objects.filter(name=name).aggregate(n=Max("revision"))["n"]
    return (latest or 0) + 1


def create_schema(name: str, mode: str, rules_json: dict) -> WikiSchema:
    """새 revision으로 스키마 행을 만든다. 같은 이름의 동시 생성은 이름별로 직렬화한다."""
    with transaction.atomic():
        advisory_xact_lock(f"schema:{name}")
        return WikiSchema.objects.create(
            name=name, mode=mode, revision=next_revision(name), rules_json=rules_json
        )


def _first_paragraph(version):
    metadata = version.metadata_json or {}
    if "first_paragraph_ordinal" in metadata:
        ordinal = metadata["first_paragraph_ordinal"]
        text = (
            SourceChunk.objects.get(source_version=version, ordinal=ordinal).body_text
            if ordinal
            else ""
        )
    else:
        # M8 이전 버전은 블록 종류가 없어 Markdown의 첫 일반 문단을 사용한다.
        body = re.sub(r"```.*?```", "", version.body_md, flags=re.S)
        text = next(
            (
                p.strip()
                for p in body.split("\n\n")
                if p.strip() and not re.match(r"^(?:[#>|!-]|\d+\.)", p.strip())
            ),
            "",
        )
    return re.sub(r"https?://\S+", "", re.sub(r"!?\[([^\]]*)\]\([^)]+\)", r"\1", text))[:500]


@transaction.atomic
def start_recommendation(collection_job_id, documents):
    advisory_xact_lock(SOURCE_LOCK)
    collected = Job.objects.filter(
        pk=collection_job_id, job_type="collect", status="succeeded"
    ).first()
    pages = (collected.result_summary or {}).get("pages", []) if collected else []
    paths = {str(d["source_document_id"]): d["path"] for d in documents}
    if (
        not pages
        or len(paths) != len(documents)
        or set(paths) != {p["source_document_id"] for p in pages}
    ):
        raise ValidationError("선택 수집 결과와 문서가 일치하지 않습니다.")

    # 수집 Job의 과거 결과에는 삭제한 문서도 남아 있다. 검증과 compile Job 등록은 한 트랜잭션이다.
    if SourceVersion.objects.filter(
        pk__in=[p["source_version_id"] for p in pages], document__archived_at__isnull=True
    ).count() != len(pages):
        raise ValidationError("삭제한 원문이 포함되어 있습니다. 다시 수집해 주세요.")

    def recommend():
        items = []
        for page in pages:
            version = (
                SourceVersion.objects.select_related("document")
                .defer("body_md")
                .get(pk=page["source_version_id"], document_id=page["source_document_id"])
            )
            items.append(
                {
                    "title": version.document.title,
                    "paragraph": _first_paragraph(version),
                    # 리스트로 주면 모델이 출력 경로로 복제해 위치 텍스트로만 준다.
                    "location": " > ".join(paths[page["source_document_id"]]),
                }
            )
        if settings.USE_MOCK_LLM:
            paths_out = [paths[p["source_document_id"]] for p in pages]
        else:
            messages = [
                (
                    "system",
                    "문서들을 주제별로 분류할 경로를 문자열 배열들의 목록으로 제안하라. "
                    "각 경로는 대분류부터 소분류 순이다. 대분류는 여러 문서를 아우르는 "
                    "공통 상위 주제, 소분류는 각 문서의 핵심 개념을 나타내는 짧은 개념명이다. "
                    "location은 문서의 현재 위치일 뿐이니 경로에 쓰지 말고, "
                    "제목과 원문 문장도 복사하지 마라.",
                ),
                ("human", json.dumps(items, ensure_ascii=False)),
            ]
            paths_out = llm.invoke_structured(messages, RecommendedTree, max_retries=0).paths
        names = []
        for path in paths_out:
            if not path or any(not name.strip() or " / " in name for name in path):
                raise LlmOutputInvalid()
            names.append(" / ".join(name.strip() for name in path))
        rules = RulesJson(
            classification_criteria="주제별 분류 경로에 따라 개념을 정리한다.",
            categories=[Category(name=n) for n in dict.fromkeys(names)],
            sections=["개요", "핵심 내용"],
        )
        return {"stage": "recommend", "rules_json": rules.model_dump()}

    key = hashlib.sha256(
        json.dumps(["recommend", str(collection_job_id), paths], sort_keys=True).encode()
    ).hexdigest()
    return start_job_once(Job.JobType.COMPILE, key, recommend)
