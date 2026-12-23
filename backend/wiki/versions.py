"""위키 새 버전 쓰기의 단일 경로 (컴파일·직접 편집·롤백·제안 수락·Dreaming 자동 반영).

불변 이력(AGENTS.md §7.2), category 저장, 커밋 뒤 재색인(§6.1)을 한곳에서 지킨다.
"""

import hashlib
import logging
from functools import partial

from django.db import transaction
from django.db.models import Exists, OuterRef

from search_rag import contracts
from wiki.jobs import start_job_once
from wiki.models import Job, WikiCitation, WikiPage, WikiVersion

logger = logging.getLogger(__name__)


def visible_pages():
    """원문 삭제로 비운 문서(현재 본문이 빈 문서)를 뺀 문서. 이력은 남는다 (docs/SPEC.md §4.4-4)."""
    emptied = WikiVersion.objects.filter(
        wiki_page=OuterRef("pk"), version_no=OuterRef("current_version_no"), body_md=""
    )
    return WikiPage.objects.exclude(Exists(emptied))


def current_version(page: WikiPage) -> WikiVersion | None:
    return WikiVersion.objects.filter(wiki_page=page, version_no=page.current_version_no).first()


def create_version(
    page: WikiPage,
    *,
    schema_id,
    body_md: str,
    sentences: list[dict],
    citations: list[tuple[str, str, str]],
    metadata: dict,
    change_summary: str | None,
    author_type: str,
    skip_unchanged: bool = True,
) -> WikiVersion | None:
    """새 버전을 만들고 page를 저장한다. 본문·인용·metadata가 현재 버전과 같으면 None.

    `skip_unchanged=False`면 내용이 같아도 새 버전을 만든다(사용자가 명시한 롤백 이력).
    `metadata_json["title"]`에는 저장할 때의 `page.title`을 남겨 롤백이 제목도 되돌리게 한다.

    호출자는 `transaction.atomic()` 안에서 page를 `select_for_update()`로 잠근 뒤 부른다.
    `citations`는 (sentence_id, source_chunk_id, quote_text).
    """
    current = current_version(page)
    metadata = {**metadata, "title": page.title}
    if not body_md:
        # 본문을 비워 숨긴 버전에는 원문 밖 보충도 남기지 않는다
        metadata.pop("supplement_md", None)
    if (
        skip_unchanged
        and current is not None
        and current.body_md == body_md
        # 제목을 남기기 전 버전은 제목이 바뀐 적이 없다(제목은 이 함수를 거쳐서만 바뀐다)
        and {"title": page.title, **current.metadata_json} == metadata
        # 출처만 바뀐 변경(같은 문장의 근거 교체)도 새 버전이다
        and citations_of(current) == set(citations)
    ):
        return None
    version = WikiVersion.objects.create(
        wiki_page=page,
        schema_id=schema_id,
        version_no=page.current_version_no + 1,
        body_md=body_md,
        sentences_json=sentences,
        change_summary=change_summary,
        author_type=author_type,
        metadata_json=metadata,
    )
    WikiCitation.objects.bulk_create(
        WikiCitation(wiki_version=version, sentence_id=s, source_chunk_id=c, quote_text=q)
        for s, c, q in citations
    )
    page.current_version_no = version.version_no
    page.save()
    transaction.on_commit(partial(_reindex, page.pk))
    return version


def citations_of(version: WikiVersion) -> set[tuple[str, str, str]]:
    rows = WikiCitation.objects.filter(wiki_version=version)
    return {
        (s, str(c), q)
        for s, c, q in rows.values_list("sentence_id", "source_chunk_id", "quote_text")
    }


def start_reindex():
    return start_job_once(Job.JobType.REINDEX, hashlib.sha256(b"reindex").hexdigest(), reindex_all)


def reindex_all() -> dict:
    """색인을 새로 만들고 모든 문서를 다시 넣는다(`reindex_wiki` 명령, 임베딩 변경 Job)."""
    contracts.reset_index()
    done, failed = 0, []
    for page_id, slug in WikiPage.objects.order_by("slug").values_list("id", "slug"):
        try:
            contracts.reindex_wiki_page(str(page_id))
        except Exception as exc:
            # 예외 문구에는 자격 정보가 섞일 수 있어 종류만 남긴다
            failed.append(f"{slug}: {type(exc).__name__}")
        else:
            done += 1
    return {"reindexed": done, "failed": failed}


def _reindex(page_id) -> None:
    # PostgreSQL이 SoT라 색인 실패로 저장을 되돌리지 않는다. 콜백 예외는 응답을 500으로 만든다
    try:
        contracts.reindex_wiki_page(str(page_id))
    except Exception as exc:
        logger.error("reindex_wiki_page failed for page %s with %s", page_id, type(exc).__name__)
