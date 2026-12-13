"""위키 새 버전 쓰기의 단일 경로 (컴파일·직접 편집·롤백·제안 수락·Dreaming 자동 반영).

불변 이력(AGENTS.md §7.2), 관계·category 저장, 커밋 뒤 재색인(§6.1)을 한곳에서 지킨다.
"""

import logging
from functools import partial

from django.db import transaction

from search_rag import contracts
from wiki.models import WikiCitation, WikiPage, WikiRelation, WikiVersion

logger = logging.getLogger(__name__)


def current_version(page: WikiPage) -> WikiVersion | None:
    return WikiVersion.objects.filter(wiki_page=page, version_no=page.current_version_no).first()


def create_version(
    page: WikiPage,
    *,
    schema_id,
    body_md: str,
    sentences: list[dict],
    citations: list[tuple[str, str, str]],
    relations: set[tuple[str, str]],
    metadata: dict,
    change_summary: str | None,
    author_type: str,
    skip_unchanged: bool = True,
) -> WikiVersion | None:
    """새 버전을 만들고 page를 저장한다. 본문·인용·metadata·관계가 현재 버전과 같으면 None.

    `skip_unchanged=False`면 내용이 같아도 새 버전을 만든다(사용자가 명시한 롤백 이력).

    호출자는 `transaction.atomic()` 안에서 page를 `select_for_update()`로 잠근 뒤 부른다.
    `citations`는 (sentence_id, source_chunk_id, quote_text), `relations`는 (target_page_id, type).
    """
    current = current_version(page)
    if (
        skip_unchanged
        and current is not None
        and current.body_md == body_md
        and current.metadata_json == metadata
        and relations_of(current) == relations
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
    WikiRelation.objects.bulk_create(
        WikiRelation(wiki_version=version, target_page_id=t, relation_type=r) for t, r in relations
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


def relations_of(version: WikiVersion) -> set[tuple[str, str]]:
    rows = WikiRelation.objects.filter(wiki_version=version)
    return {(str(t), r) for t, r in rows.values_list("target_page_id", "relation_type")}


def reindex_all() -> dict:
    """모든 문서를 다시 색인한다(`reindex_wiki` 명령, 임베딩 변경 Job).

    `reindex_wiki_page` 구현이 없으면 NotImplementedError를 그대로 올린다.
    """
    done, failed = 0, []
    for page_id, slug in WikiPage.objects.order_by("slug").values_list("id", "slug"):
        try:
            contracts.reindex_wiki_page(str(page_id))
        except NotImplementedError:
            raise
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
    except NotImplementedError:
        logger.warning("reindex_wiki_page is not implemented yet; skipped page %s", page_id)
    except Exception as exc:
        logger.error("reindex_wiki_page failed for page %s with %s", page_id, type(exc).__name__)
