from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError
from rest_framework.test import APIClient

from wiki.compaction import hide_page
from wiki.jobs import INTERRUPTED_MESSAGE
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiVersion
from wiki.proposals import parse_candidate
from wiki.review.services import STALE_PROPOSAL

CHUNKING_ID = "00000006-0000-4000-8000-000000000005"
CHUNK_ID = "00000004-0000-4000-8000-000001000004"
QUOTE = "청크 크기는 보통 500토큰 안팎으로 잡고"
PROPOSAL_KEYS = {
    "id",
    "wiki_page_id",
    "base_version_id",
    "reason",
    "candidate_json",
    "status",
    "wiki_page_title",
}


@pytest.fixture
def api(db, settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    return APIClient()


def _v1():
    return WikiVersion.objects.get(wiki_page_id=CHUNKING_ID, version_no=1)


def _propose(op, sentence_id=None, after="청크는 200토큰으로 잘게 나눈다.", reason="conflict"):
    v1 = _v1()
    texts = {s["sentence_id"]: s["text"] for s in v1.sentences_json}
    return Proposal.objects.create(
        wiki_page_id=CHUNKING_ID,
        base_version=v1,
        reason=reason,
        candidate_json={
            "before_text": texts.get(sentence_id, ""),
            "after_text": "" if op == "delete" else after,
            "citations": [{"source_chunk_id": CHUNK_ID, "quote_text": QUOTE}],
            "op": op,
            "sentence_id": sentence_id,
            "section_title": None,
            "change_summary": f"{op} 제안",
        },
    )


def _decide(api, proposal, decision="accept"):
    return api.post(
        f"/api/proposals/{proposal.id}/decision/", {"decision": decision}, format="json"
    )


def test_pending_proposals_are_listed_with_page_title(api):
    _propose("replace", "s1")
    Proposal.objects.filter(pk=_propose("delete", "s2").pk).update(status="rejected")

    body = api.get("/api/proposals/").json()

    assert body["count"] == 1
    assert set(body["results"][0]) == PROPOSAL_KEYS
    assert body["results"][0]["wiki_page_title"] == "청킹"


def test_accepting_replace_creates_version_with_new_citation(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    proposal = _propose("replace", "s1")

    with django_capture_on_commit_callbacks(execute=True):
        response = _decide(api, proposal)

    v2 = WikiVersion.objects.get(wiki_page_id=CHUNKING_ID, version_no=2)
    s1 = next(s for s in v2.sentences_json if s["sentence_id"] == "s1")
    assert response.status_code == 200
    assert response.json() == {
        "id": str(proposal.id),
        "status": "accepted",
        "wiki_page_id": CHUNKING_ID,
        "new_version_no": 2,
    }
    assert v2.author_type == "proposal_accept" and v2.change_summary == "replace 제안"
    assert s1["text"] == "청크는 200토큰으로 잘게 나눈다." and s1["user_edited"] is False
    s1_quotes = WikiCitation.objects.filter(wiki_version=v2, sentence_id="s1")
    assert [c.quote_text for c in s1_quotes] == [QUOTE]
    assert reindex_calls == [CHUNKING_ID]


def test_two_proposals_on_same_page_can_both_be_accepted(api):
    first, second = _propose("replace", "s1"), _propose("delete", "s2")

    assert _decide(api, first).status_code == 200
    response = _decide(api, second)

    v3 = WikiVersion.objects.get(wiki_page_id=CHUNKING_ID, version_no=3)
    assert response.json()["new_version_no"] == 3
    assert "s2" not in [s["sentence_id"] for s in v3.sentences_json]
    assert not WikiCitation.objects.filter(wiki_version=v3, sentence_id="s2").exists()


def test_accepting_add_appends_new_sentence(api):
    proposal = _propose("add", after="청크 사이에 일부 문장을 겹치게 둘 수 있다.")

    _decide(api, proposal)

    v2 = WikiVersion.objects.get(wiki_page_id=CHUNKING_ID, version_no=2)
    new_id = f"s{len(_v1().sentences_json) + 1}"
    assert v2.sentences_json[-1] == {
        "sentence_id": new_id,
        "text": "청크 사이에 일부 문장을 겹치게 둘 수 있다.",
        "user_edited": False,
    }
    assert WikiCitation.objects.filter(wiki_version=v2, sentence_id=new_id).exists()


def test_proposal_whose_sentence_changed_is_rejected_with_409(api):
    proposal = _propose("replace", "s1")
    body = _v1().body_md.replace(_v1().sentences_json[0]["text"], "사용자가 바꾼 문장이다.")
    api.put(
        f"/api/wiki/pages/{CHUNKING_ID}/", {"base_version_no": 1, "body_md": body}, format="json"
    )

    response = _decide(api, proposal)

    assert response.status_code == 409
    assert response.json() == {
        "error_code": "VERSION_CONFLICT",
        "message": STALE_PROPOSAL,
        "detail": {},
    }
    assert Proposal.objects.get(pk=proposal.pk).status == "pending"


def test_decided_proposal_cannot_be_decided_again(api):
    proposal = _propose("replace", "s1")
    rejected = _decide(api, proposal, "reject")

    again = _decide(api, proposal)

    assert rejected.json()["status"] == "rejected" and rejected.json()["new_version_no"] is None
    assert again.status_code == 409 and again.json()["error_code"] == "PROPOSAL_NOT_PENDING"
    assert WikiPage.objects.get(pk=CHUNKING_ID).current_version_no == 1


def test_briefing_without_dreaming_returns_empty_card(api):
    _propose("replace", "s1")

    body = api.get("/api/briefing/latest/").json()

    assert body == {
        "job_id": None,
        "finished_at": None,
        "result_summary": None,
        "updated_pages": [],
        "last_failed_at": None,
        "pending_proposal_count": 1,
        "hidden_page_count": 0,
    }


def test_briefing_summarizes_latest_succeeded_dreaming(api):
    v1 = _v1()
    summary = {
        "sources_read": 2,
        "pages_updated": 1,
        "proposals_created": 1,
        "wiki_version_ids": [str(v1.id)],
        "source_version_ids": [],
        "failed_source_version_ids": ["x"],
    }
    old = timezone.now() - timedelta(days=1)
    Job.objects.create(job_type="dreaming", input_hash="z", status="failed", finished_at=old)
    job = Job.objects.create(
        job_type="dreaming",
        input_hash="x",
        status="succeeded",
        result_summary=summary,
        finished_at=timezone.now(),
    )
    Job.objects.create(job_type="dreaming", input_hash="y", status="failed")

    body = api.get("/api/briefing/latest/").json()

    assert set(body) == {
        "job_id",
        "finished_at",
        "result_summary",
        "updated_pages",
        "last_failed_at",
        "pending_proposal_count",
        "hidden_page_count",
    }
    assert body["job_id"] == str(job.id)
    assert body["result_summary"] == {
        "sources_read": 2,
        "sources_failed": 1,
        "pages_updated": 1,
        "proposals_created": 1,
    }
    assert body["last_failed_at"] is None  # 성공보다 앞선 실패는 알리지 않는다
    assert body["updated_pages"] == [
        {"wiki_page_id": CHUNKING_ID, "title": "청킹", "change_summary": v1.change_summary}
    ]

    Job.objects.filter(input_hash="y").update(finished_at=timezone.now())
    with transaction.atomic():
        hide_page(
            WikiPage.objects.select_for_update().get(pk=CHUNKING_ID),
            v1,
            change_summary="숨김",
            author_type="llm",
            dreaming_orphan=True,
        )
    after_failure = api.get("/api/briefing/latest/").json()
    assert after_failure["job_id"] == str(job.id) and after_failure["last_failed_at"]
    assert after_failure["hidden_page_count"] == 1

    Job.objects.filter(input_hash="y").update(error_message=INTERRUPTED_MESSAGE)
    assert api.get("/api/briefing/latest/").json()["last_failed_at"] is None  # 앱을 꺼서 중단됨


def test_accepting_delete_does_not_revive_a_duplicate_marker(api):
    v1 = _v1()
    body = v1.body_md + "\n\n## 덧붙임\n같은 번호를 다시 쓴 문장이다.[^1]"
    api.put(
        f"/api/wiki/pages/{CHUNKING_ID}/", {"base_version_no": 1, "body_md": body}, format="json"
    )
    WikiPage.objects.filter(pk=CHUNKING_ID).update(user_edited=False)
    proposal = _propose("delete", "s1")

    response = _decide(api, proposal)

    v3 = WikiVersion.objects.get(wiki_page_id=CHUNKING_ID, version_no=3)
    assert response.status_code == 200
    assert "s1" not in [s["sentence_id"] for s in v3.sentences_json]


def test_accepting_citation_only_change_creates_version_with_new_source(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    v1 = _v1()
    s1 = v1.sentences_json[0]["text"]
    proposal = _propose("replace", "s1", after=s1)

    with django_capture_on_commit_callbacks(execute=True):
        response = _decide(api, proposal)

    v2 = WikiVersion.objects.get(wiki_page_id=CHUNKING_ID, version_no=2)
    assert response.json()["new_version_no"] == 2
    assert v2.body_md == v1.body_md
    quotes = WikiCitation.objects.filter(wiki_version=v2, sentence_id="s1")
    assert [c.quote_text for c in quotes] == [QUOTE]
    assert reindex_calls == [CHUNKING_ID]


def test_whitespace_only_user_edit_of_target_sentence_blocks_stale_proposal(api):
    v1 = _v1()
    s1 = v1.sentences_json[0]["text"]
    proposal = _propose("replace", "s1")
    edited = v1.body_md.replace(s1, s1.replace(" ", "  ", 1))
    api.put(
        f"/api/wiki/pages/{CHUNKING_ID}/", {"base_version_no": 1, "body_md": edited}, format="json"
    )

    response = _decide(api, proposal)

    assert response.status_code == 409
    assert Proposal.objects.get(pk=proposal.pk).status == "pending"


def test_candidate_without_op_is_rejected():
    with pytest.raises(ValidationError):
        parse_candidate({"before_text": "a", "after_text": "b", "citations": []})
