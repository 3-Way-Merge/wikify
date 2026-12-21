"""원문 삭제: 미인용은 행 삭제, 인용된 원문은 숨김과 재구성 제안 (docs/SPEC.md §4.4)."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from collector.models import SourceChunk, SourceDocument, SourceVersion
from collector.services import delete_source
from wiki import compaction
from wiki.compaction import linked_source_chunks
from wiki.compiler.service import load_sources
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiVersion
from wiki.proposals import ProposalCitation, SentencePatchCandidate
from wiki.sentences import append_sentence, build_sentences, next_marker_no
from wiki.services import select_sources
from wiki.tests.test_dreaming import _add_source
from wiki.versions import create_version, current_version

NOTES_DOC = "00000002-0000-4000-8000-000000000001"  # rag·embedding·chunking이 인용
SEARCH_DOC = "00000002-0000-4000-8000-000000000002"  # bm25·hybrid-search가 인용
RAG_ID = "00000006-0000-4000-8000-000000000001"
BM25_ID = "00000006-0000-4000-8000-000000000003"
HYBRID_ID = "00000006-0000-4000-8000-000000000004"


@pytest.fixture
def api(settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    return APIClient()


def _wait(api, job_id) -> dict:
    deadline = time.monotonic() + 10
    while (job := api.get(f"/api/jobs/{job_id}/").json())["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, "Job이 10초 안에 끝나지 않았다"
        time.sleep(0.05)
    return job


def _cite_also(page_id, chunk) -> WikiVersion:
    """문서 끝에 `chunk`를 인용한 문장을 하나 붙인 새 버전을 만든다."""
    with transaction.atomic():
        page = WikiPage.objects.select_for_update().get(pk=page_id)
        current = current_version(page)
        n = next_marker_no(current.body_md, [s["sentence_id"] for s in current.sentences_json])
        quote = chunk.body_text.split(". ")[0]
        body = append_sentence(current.body_md, None, quote, n)
        citations = [
            (c.sentence_id, str(c.source_chunk_id), c.quote_text)
            for c in WikiCitation.objects.filter(wiki_version=current)
        ]
        return create_version(
            page,
            schema_id=current.schema_id,
            body_md=body,
            sentences=build_sentences(body),
            citations=[*citations, (f"s{n}", str(chunk.id), quote)],
            metadata=current.metadata_json,
            change_summary="다른 원문 보강",
            author_type=WikiVersion.AuthorType.LLM,
        )


def _prose_chunk(document_id) -> SourceChunk:
    chunks = SourceChunk.objects.filter(source_version__document_id=document_id)
    return next(c for c in chunks.order_by("ordinal") if not c.body_text.startswith("#"))


def _patch_proposal(chunk_ids=(), source_version_id=None) -> Proposal:
    page = WikiPage.objects.get(pk=RAG_ID)
    candidate = SentencePatchCandidate(
        op="replace" if chunk_ids else "delete",
        before_text="이전 문장",
        after_text="바뀐 문장" if chunk_ids else "",
        citations=[
            ProposalCitation(source_chunk_id=str(i), quote_text="인용문") for i in chunk_ids
        ],
        sentence_id="s1",
        source_version_id=source_version_id,
    )
    return Proposal.objects.create(
        wiki_page=page,
        base_version=current_version(page),
        reason=Proposal.Reason.CONFLICT,
        candidate_json=candidate.model_dump(),
    )


@pytest.mark.django_db
def test_uncited_source_is_deleted_with_its_proposals_unless_a_wiki_job_is_running(api):
    version = _add_source("03-reinforce-hybrid-rrf.md")
    document_id = version.document_id
    chunk_id = version.sourcechunk_set.first().pk
    cites_chunk = _patch_proposal([chunk_id])
    from_version = _patch_proposal(source_version_id=str(version.id))
    page = WikiPage.objects.get(pk=RAG_ID)
    compaction_draft = compaction._replace_pending_proposal(
        page,
        current_version(page),
        after_body_md="## 개요\n다시 쓴 문장[1]",
        sentences=[],
        citations=[{"sentence_id": "s1", "source_chunk_id": str(chunk_id), "quote_text": "인용문"}],
        metadata={},
        schema_id=str(current_version(page).schema_id),
        change_summary="다듬기",
    )
    unrelated = _patch_proposal([_prose_chunk(NOTES_DOC).pk])
    running = Job.objects.create(
        job_type=Job.JobType.DREAMING,
        input_hash="0" * 64,
        status=Job.Status.RUNNING,
        started_at=timezone.now(),
    )

    blocked = api.delete(f"/api/sources/{document_id}/")

    assert blocked.status_code == 409
    assert blocked.json()["error_code"] == "JOB_IN_PROGRESS"
    assert SourceDocument.objects.filter(pk=document_id).exists()
    # 인용된 원문도 막는다: 실행 중인 작업이 숨긴 원문을 새 현재 버전에 다시 인용하지 않게 한다
    assert api.delete(f"/api/sources/{SEARCH_DOC}/").status_code == 409
    assert SourceDocument.objects.get(pk=SEARCH_DOC).archived_at is None
    assert not Proposal.objects.filter(status=Proposal.Status.REJECTED).exists()

    # 프로세스가 죽어 running으로 남은 Job은 삭제를 막지 않는다
    Job.objects.filter(pk=running.pk).update(started_at=timezone.now() - timedelta(hours=3))
    response = api.delete(f"/api/sources/{document_id}/")

    assert response.status_code == 200
    assert response.json() == {"result": "deleted"}
    assert not SourceDocument.objects.filter(pk=document_id).exists()
    assert not SourceVersion.objects.filter(document_id=document_id).exists()
    assert not SourceChunk.objects.filter(pk=chunk_id).exists()
    for proposal in (cites_chunk, from_version, compaction_draft):
        proposal.refresh_from_db()
        assert proposal.status == Proposal.Status.REJECTED
    unrelated.refresh_from_db()
    assert unrelated.status == Proposal.Status.PENDING
    assert Job.objects.count() == 1
    assert api.delete(f"/api/sources/{document_id}/").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_archiving_cited_source_proposes_recompaction_only_for_pages_citing_it_now(
    api, monkeypatch
):
    _cite_also(RAG_ID, _prose_chunk(SEARCH_DOC))
    stale = _patch_proposal([_prose_chunk(SEARCH_DOC).pk])
    versions_before = dict(WikiPage.objects.values_list("slug", "current_version_no"))
    recompiled = []
    real = compaction.mock.compaction_result

    def spy(page, current, sources, rules, protected):
        recompiled.append((page.slug, {str(document.id) for document, _ in sources}))
        return real(page, current, sources, rules, protected)

    monkeypatch.setattr(compaction.mock, "compaction_result", spy)

    response = api.delete(f"/api/sources/{SEARCH_DOC}/")

    assert response.status_code == 202
    accepted = response.json()
    assert set(accepted) == {"result", "job_id", "job_type", "status"}
    assert accepted["result"] == "archived" and accepted["job_type"] == "compact"
    job = _wait(api, accepted["job_id"])
    assert job["status"] == "succeeded", job["error_message"]
    assert job["result_summary"]["failed_pages"] == []
    assert job["result_summary"]["proposals_created"] == 3
    assert sorted(job["result_summary"]["wiki_page_ids"]) == [RAG_ID, BM25_ID, HYBRID_ID]

    # 숨기기만 한다: 원문 행과 과거 인용은 그대로 남고, 목록에서만 빠진다
    document = SourceDocument.objects.get(pk=SEARCH_DOC)
    assert document.archived_at is not None
    assert SourceChunk.objects.filter(source_version__document=document).count() == 7
    listed = [row["id"] for row in api.get("/api/sources/").json()["results"]]
    assert listed == [NOTES_DOC]
    stale.refresh_from_db()
    assert stale.status == Proposal.Status.REJECTED

    # 남은 원문이 있는 문서만 LLM으로 다시 쓰고, 그 입력에 숨긴 원문은 없다
    assert recompiled == [("rag", {NOTES_DOC})]
    pending = {
        p.wiki_page_id: p
        for p in Proposal.objects.filter(status=Proposal.Status.PENDING).select_related()
    }
    assert {str(pk) for pk in pending} == {RAG_ID, BM25_ID, HYBRID_ID}
    hidden_chunks = {
        str(pk)
        for pk in SourceChunk.objects.filter(source_version__document=document).values_list(
            "pk", flat=True
        )
    }
    for proposal in pending.values():
        candidate = proposal.candidate_json
        assert proposal.reason == Proposal.Reason.COMPACTION and candidate["op"] == "compact"
        assert "검색 기법 정리: BM25와 벡터 검색" in candidate["change_summary"]
        assert not {c["source_chunk_id"] for c in candidate["citations"]} & hidden_chunks
    rag = next(p for pk, p in pending.items() if str(pk) == RAG_ID).candidate_json
    assert rag["after_body_md"] and rag["citations"]
    emptied = next(p for pk, p in pending.items() if str(pk) == BM25_ID).candidate_json
    assert emptied["after_body_md"] == "" and emptied["citations"] == []
    # 자동 반영하지 않는다: 위키 버전은 제안을 수락할 때 바뀐다
    assert dict(WikiPage.objects.values_list("slug", "current_version_no")) == versions_before


@pytest.mark.django_db
def test_source_cited_only_by_past_versions_is_archived_without_a_job(api, monkeypatch):
    version = _add_source("03-reinforce-hybrid-rrf.md")
    _cite_also(RAG_ID, _prose_chunk(version.document_id))
    rolled = api.post(f"/api/wiki/pages/{RAG_ID}/rollback/", {"version_no": 1}, format="json")
    assert rolled.status_code == 200 and rolled.json()["current_version_no"] == 3
    monkeypatch.setattr(
        compaction, "compact_page", lambda *a, **k: pytest.fail("LLM 재구성을 불렀다")
    )

    response = api.delete(f"/api/sources/{version.document_id}/")

    assert response.status_code == 200
    assert response.json() == {"result": "archived"}
    assert SourceDocument.objects.get(pk=version.document_id).archived_at is not None
    assert Job.objects.count() == 0
    assert not Proposal.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_accepting_empty_page_proposal_reindexes_and_leaves_nothing_to_compact(api, reindex_calls):
    job = _wait(api, api.delete(f"/api/sources/{SEARCH_DOC}/").json()["job_id"])
    assert job["result_summary"]["proposals_created"] == 2
    proposal = Proposal.objects.get(wiki_page_id=BM25_ID, status=Proposal.Status.PENDING)
    # 제안을 거절했거나 기준 버전이 달라져 못 쓰게 돼도, 문서 다듬기가 빈 본문 제안을 다시 만든다
    decision = f"/api/proposals/{proposal.id}/decision/"
    assert api.post(decision, {"decision": "reject"}, format="json").status_code == 200
    retried = api.post(f"/api/wiki/pages/{BM25_ID}/compact/", {}, format="json")
    assert retried.status_code == 202
    assert _wait(api, retried.json()["job_id"])["status"] == "succeeded"
    proposal = Proposal.objects.get(wiki_page_id=BM25_ID, status=Proposal.Status.PENDING)
    assert proposal.candidate_json["after_body_md"] == ""
    reindex_calls.clear()

    accepted = api.post(
        f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
    )

    assert accepted.status_code == 200
    page = WikiPage.objects.get(pk=BM25_ID)
    version = current_version(page)
    assert (page.current_version_no, version.body_md, version.sentences_json) == (2, "", [])
    assert not WikiCitation.objects.filter(wiki_version=version).exists()
    assert [str(pk) for pk in reindex_calls] == [BM25_ID]
    detail = api.get(f"/api/wiki/pages/{BM25_ID}/")
    assert detail.status_code == 200 and detail.json()["version"]["sentences"] == []
    again = api.post(f"/api/wiki/pages/{BM25_ID}/compact/", {}, format="json")
    assert again.status_code == 400 and again.json()["error_code"] == "INVALID"


@pytest.mark.django_db
def test_recompaction_records_failed_pages_and_keeps_the_rest(api, monkeypatch):
    _cite_also(RAG_ID, _prose_chunk(SEARCH_DOC))
    SourceDocument.objects.filter(pk=SEARCH_DOC).update(archived_at=timezone.now())
    # 남은 청크가 있는 rag만 LLM을 거치고, 제목순으로 그 뒤인 hybrid-search는 빈 본문 제안이다
    monkeypatch.setattr(
        compaction,
        "_generate",
        lambda *a, **k: (_ for _ in ()).throw(compaction.CitationVerificationFailed()),
    )

    summary = compaction.recompact_without_archived_sources([RAG_ID, HYBRID_ID], "검색 기법")

    assert summary["failed_pages"] == [
        {"slug": "rag", "error_code": "CITATION_VERIFICATION_FAILED"}
    ]
    assert summary["wiki_page_ids"] == [HYBRID_ID] and summary["proposals_created"] == 1


@pytest.mark.django_db
def test_archived_source_is_kept_out_of_rollback_compaction_dreaming_and_compile(api):
    fresh = _add_source("03-reinforce-hybrid-rrf.md")
    assert fresh in select_sources()
    assert load_sources([NOTES_DOC])
    rag = WikiPage.objects.get(pk=RAG_ID)
    assert linked_source_chunks(current_version(rag))
    api.put(
        f"/api/wiki/pages/{RAG_ID}/",
        {"base_version_no": 1, "body_md": "## 개요\n직접 다시 썼다."},
        format="json",
    )

    archived_at = timezone.now()
    SourceDocument.objects.filter(pk__in=[NOTES_DOC, fresh.document_id]).update(
        archived_at=archived_at
    )

    rollback = api.post(f"/api/wiki/pages/{RAG_ID}/rollback/", {"version_no": 1}, format="json")
    stale = _patch_proposal([_prose_chunk(NOTES_DOC).pk])
    accept = api.post(f"/api/proposals/{stale.pk}/decision/", {"decision": "accept"}, format="json")
    assert accept.status_code == 409 and accept.json()["error_code"] == "SOURCE_ARCHIVED"
    assert rollback.status_code == 409
    assert rollback.json()["error_code"] == "SOURCE_ARCHIVED"
    assert rollback.json()["message"] == "삭제한 원문을 인용한 버전으로는 되돌릴 수 없습니다."
    assert WikiPage.objects.get(pk=RAG_ID).current_version_no == 2
    v1 = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=1)
    assert linked_source_chunks(v1) == []
    assert fresh not in select_sources()
    assert load_sources([NOTES_DOC]) == []
    schema_id = str(v1.schema_id)
    compile_request = api.post(
        "/api/wiki/compile/",
        {"source_document_ids": [NOTES_DOC], "schema_id": schema_id},
        format="json",
    )
    assert compile_request.status_code == 400


@pytest.mark.django_db
def test_delete_source_archives_without_touching_wiki_history(api):
    citations_before = WikiCitation.objects.count()
    versions_before = WikiVersion.objects.count()

    result, job = delete_source(NOTES_DOC)

    assert result == "archived" and job.job_type == Job.JobType.COMPACT
    assert WikiCitation.objects.count() == citations_before
    assert WikiVersion.objects.count() == versions_before
    assert SourceVersion.objects.filter(document_id=NOTES_DOC).count() == 1


@pytest.mark.django_db(transaction=True)
def test_rollback_waits_for_concurrent_archive(api):
    version = _add_source("03-reinforce-hybrid-rrf.md")
    _cite_also(RAG_ID, _prose_chunk(version.document_id))
    url = f"/api/wiki/pages/{RAG_ID}/rollback/"
    assert api.post(url, {"version_no": 1}, format="json").status_code == 200
    started = Event()

    def rollback():
        try:
            started.set()
            return APIClient().post(url, {"version_no": 2}, format="json")
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            assert delete_source(version.document_id) == ("archived", None)
            future = pool.submit(rollback)
            assert started.wait(5)
            # 커밋 전에 롤백이 완료되면 숨긴 원문이 현재 버전으로 되살아난다.
            with pytest.raises(TimeoutError):
                future.result(timeout=0.3)
        response = future.result(timeout=5)
    assert response.status_code == 409 and response.json()["error_code"] == "SOURCE_ARCHIVED"
    assert WikiPage.objects.get(pk=RAG_ID).current_version_no == 3
