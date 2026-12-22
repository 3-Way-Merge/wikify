import threading
import time

import pytest
from django.core.management import call_command
from django.db import connection
from rest_framework.test import APIClient

from collector.models import SourceDocument, SourceVersion
from wiki import services
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiVersion
from wiki.versions import citations_of, create_version

RAG_ID = "00000006-0000-4000-8000-000000000001"
DOC_IDS = ["00000002-0000-4000-8000-000000000001", "00000002-0000-4000-8000-000000000002"]
SCHEMA_ID = "00000005-0000-4000-8000-000000000001"

PAGE_LIST_KEYS = {
    "count": None,
    "next": None,
    "previous": None,
    "results": [
        {
            "id": None,
            "slug": None,
            "title": None,
            "current_version_no": None,
            "user_edited": None,
            "updated_at": None,
            "pending_proposal_count": None,
        }
    ],
}
PAGE_DETAIL_KEYS = {
    "id": None,
    "slug": None,
    "title": None,
    "current_version_no": None,
    "user_edited": None,
    "versions_since_compaction": None,
    "needs_compaction": None,
    "updated_at": None,
    "version": {
        "id": None,
        "version_no": None,
        "schema_id": None,
        "body_md": None,
        "metadata_json": {},
        "change_summary": None,
        "author_type": None,
        "created_at": None,
        "sentences": [
            {
                "sentence_id": None,
                "text": None,
                "user_edited": None,
                "citations": [{"source_chunk_id": None, "quote_text": None, "original_url": None}],
            }
        ],
    },
}


@pytest.fixture
def api(db, settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    return APIClient()


def _keys(value):
    """중첩 객체의 키 구조. 목록은 첫 항목만 본다."""
    if isinstance(value, dict):
        return {k: _keys(v) for k, v in value.items()}
    if isinstance(value, list) and value:
        return [_keys(value[0])]
    return None


def _rag_body():
    return WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=1).body_md


def test_compile_returns_202_and_reuses_active_job(api):
    request = {"source_document_ids": DOC_IDS, "schema_id": SCHEMA_ID}

    first = api.post("/api/wiki/compile/", request, format="json")
    second = api.post("/api/wiki/compile/", request, format="json")

    assert first.status_code == 202
    assert set(first.json()) == {"job_id", "job_type", "status"}
    assert first.json()["job_type"] == "compile"
    assert second.json()["job_id"] == first.json()["job_id"]
    assert Job.objects.count() == 1


def test_compile_with_unknown_source_returns_400(api):
    request = {"source_document_ids": [SCHEMA_ID], "schema_id": SCHEMA_ID}

    response = api.post("/api/wiki/compile/", request, format="json")

    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID"
    assert "source_document_ids" in response.json()["detail"]


def test_compile_with_unknown_schema_or_chunkless_source_returns_400(api):
    empty = SourceDocument.objects.create(source_type="text", external_id="empty", title="빈 원문")
    SourceVersion.objects.create(document=empty, version_no=1, content_hash="0" * 64, body_md="")

    unknown_schema = {"source_document_ids": DOC_IDS, "schema_id": RAG_ID}
    chunkless = {"source_document_ids": [str(empty.id)], "schema_id": SCHEMA_ID}

    for request, field in ((unknown_schema, "schema_id"), (chunkless, "source_document_ids")):
        response = api.post("/api/wiki/compile/", request, format="json")
        assert response.status_code == 400
        assert response.json()["error_code"] == "INVALID"
        assert field in response.json()["detail"]
    assert Job.objects.count() == 0


def test_list_matches_contract_keys_and_counts_pending_proposals(api):
    version = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=1)
    for status in ("pending", "rejected"):
        Proposal.objects.create(
            wiki_page_id=RAG_ID,
            base_version=version,
            reason="conflict",
            candidate_json={},
            status=status,
        )

    body = api.get("/api/wiki/pages/").json()

    assert _keys(body) == PAGE_LIST_KEYS
    counts = {item["slug"]: item["pending_proposal_count"] for item in body["results"]}
    assert counts["rag"] == 1 and counts["bm25"] == 0


def test_detail_matches_contract_keys(api):
    body = api.get(f"/api/wiki/pages/{RAG_ID}/").json()

    assert _keys(body) == PAGE_DETAIL_KEYS
    assert body["version"]["sentences"][0]["citations"][0]["original_url"].startswith("https://")


def test_put_keeps_citations_and_marks_changed_sentence(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    body = _rag_body().replace("덕분에 모델이", "덕분에 LLM이")
    request = {"base_version_no": 1, "body_md": body, "change_summary": "표현 수정"}

    with django_capture_on_commit_callbacks(execute=True):
        response = api.put(f"/api/wiki/pages/{RAG_ID}/", request, format="json")

    data = response.json()
    sentences = {s["sentence_id"]: s for s in data["version"]["sentences"]}
    assert response.status_code == 200
    assert data["current_version_no"] == 2 and data["user_edited"] is True
    assert data["version"]["author_type"] == "user"
    assert sentences["s1"]["user_edited"] is False
    assert sentences["s2"]["user_edited"] is True and sentences["s2"]["citations"]
    assert reindex_calls == [RAG_ID]


def test_put_with_removed_marker_drops_sentence_and_citations(api):
    body = _rag_body().replace(
        " 덕분에 모델이 학습하지 않은 최신 정보나 사내 문서도 답변에 담을 수 있다.[^2]", ""
    )

    api.put(f"/api/wiki/pages/{RAG_ID}/", {"base_version_no": 1, "body_md": body}, format="json")

    version = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=2)
    assert "s2" not in [s["sentence_id"] for s in version.sentences_json]
    assert not WikiCitation.objects.filter(wiki_version=version, sentence_id="s2").exists()


def test_put_same_body_creates_no_version(api):
    response = api.put(
        f"/api/wiki/pages/{RAG_ID}/", {"base_version_no": 1, "body_md": _rag_body()}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["current_version_no"] == 1
    assert response.json()["user_edited"] is False


def test_put_with_stale_base_returns_409_with_latest_version(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    body = _rag_body() + "\n추가 문장."
    api.put(f"/api/wiki/pages/{RAG_ID}/", {"base_version_no": 1, "body_md": body}, format="json")
    reindex_calls.clear()

    with django_capture_on_commit_callbacks(execute=True):
        response = api.put(
            f"/api/wiki/pages/{RAG_ID}/",
            {"base_version_no": 1, "body_md": "## 구버전"},
            format="json",
        )

    data = response.json()
    latest = WikiVersion.objects.get(wiki_page_id=RAG_ID, version_no=2)
    assert response.status_code == 409
    assert data["error_code"] == "VERSION_CONFLICT"
    assert data["detail"] == {
        "current_version_no": 2,
        "latest_version_id": str(latest.id),
        "latest_body_md": latest.body_md,
    }
    assert reindex_calls == []
    assert WikiPage.objects.get(pk=RAG_ID).current_version_no == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_puts_with_same_base_save_one_and_conflict_the_other(settings, monkeypatch):
    """같은 기준 버전의 동시 저장 2건은 200 1건·409 1건이다(SQLite는 BEGIN IMMEDIATE가 직렬화)."""
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    body = _rag_body()
    real_carry = services.carry_sentences

    def slow_carry(*args):
        # 기준 버전 확인을 통과한 뒤 쓰기 전에 머물러, 잠금이 없으면 두 요청 모두 확인을 통과한다
        time.sleep(0.3)
        return real_carry(*args)

    monkeypatch.setattr(services, "carry_sentences", slow_carry)
    barrier = threading.Barrier(2)
    statuses = []

    def put(suffix):
        barrier.wait()
        try:
            response = APIClient().put(
                f"/api/wiki/pages/{RAG_ID}/",
                {"base_version_no": 1, "body_md": f"{body}\n{suffix}"},
                format="json",
            )
            statuses.append(response.status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=put, args=(f"동시 저장 {n}.",)) for n in (1, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(statuses) == [200, 409]
    assert WikiPage.objects.get(pk=RAG_ID).current_version_no == 2
    assert WikiVersion.objects.filter(wiki_page_id=RAG_ID).count() == 2


@pytest.mark.django_db(transaction=True)
def test_compile_job_runs_to_success_and_is_polled(settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    api = APIClient()
    request = {"source_document_ids": DOC_IDS, "schema_id": SCHEMA_ID}

    job_id = api.post("/api/wiki/compile/", request, format="json").json()["job_id"]
    deadline = time.monotonic() + 10
    while (job := api.get(f"/api/jobs/{job_id}/").json())["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, "컴파일 Job이 10초 안에 끝나지 않았다"
        time.sleep(0.1)

    assert job["status"] == "succeeded", job["error_message"]
    assert job["result_summary"]["pages_created"] == 2


def test_put_accept_and_rollback_carry_category(api):
    page = WikiPage.objects.get(pk=RAG_ID)
    v1 = WikiVersion.objects.get(wiki_page=page, version_no=1)
    category = {"category": "검색"}
    create_version(
        page,
        schema_id=v1.schema_id,
        body_md=v1.body_md,
        sentences=v1.sentences_json,
        citations=list(citations_of(v1)),
        metadata=category,
        change_summary="분류 추가",
        author_type="llm",
    )
    body = _rag_body().replace("덕분에 모델이", "덕분에 LLM이")
    api.put(f"/api/wiki/pages/{RAG_ID}/", {"base_version_no": 2, "body_md": body}, format="json")
    cited = WikiCitation.objects.filter(wiki_version=v1).first()
    proposal = Proposal.objects.create(
        wiki_page=page,
        base_version=WikiVersion.objects.get(wiki_page=page, version_no=3),
        reason="conflict",
        candidate_json={
            "before_text": "",
            "after_text": "보강 문장이다.",
            "citations": [
                {"source_chunk_id": str(cited.source_chunk_id), "quote_text": cited.quote_text}
            ],
            "op": "add",
            "sentence_id": None,
            "section_title": None,
            "change_summary": "보강",
        },
    )
    api.post(f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json")
    for version_no in (1, 2):
        api.post(f"/api/wiki/pages/{RAG_ID}/rollback/", {"version_no": version_no}, format="json")

    versions = WikiVersion.objects.filter(wiki_page=page, version_no__gte=3).order_by("version_no")
    # 새 버전은 그때의 제목도 남긴다 (롤백이 제목을 되돌리는 근거)
    titled = {**category, "title": page.title}
    assert [(v.author_type, v.metadata_json) for v in versions] == [
        ("user", titled),
        ("proposal_accept", titled),
        ("rollback", {"title": page.title}),
        ("rollback", titled),
    ]
