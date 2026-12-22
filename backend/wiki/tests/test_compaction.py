"""문서 다듬기·재구성(Compaction) 및 Dreaming 후보 문맥 토큰 최적화 테스트 (docs/SPEC.md §8.2)."""

import time

import pytest
from django.core.management import call_command
from django.db import transaction
from rest_framework.test import APIClient

from search_rag import contracts
from wiki import llm
from wiki.compaction import (
    compact_page,
    linked_source_chunks,
    needs_compaction,
    versions_since_compaction,
)
from wiki.compiler import mock, prompt
from wiki.compiler.output import LlmCitation, LlmCompileResult, LlmPage, LlmSentence
from wiki.errors import CitationVerificationFailed, VersionConflict
from wiki.models import Job, Proposal, WikiCitation, WikiPage, WikiVersion
from wiki.review.services import decide_proposal, rollback
from wiki.services import run_dreaming, save_user_edit
from wiki.tests.test_dreaming import PAGE_IDS, _add_source
from wiki.versions import citations_of, create_version, current_version

RAG_ID = "00000006-0000-4000-8000-000000000001"
HYBRID_ID = "00000006-0000-4000-8000-000000000004"


@pytest.fixture
def demo(db):
    call_command("loaddata", "demo", verbosity=0)


@pytest.fixture
def api(demo, settings):
    settings.DEV_BYPASS_AUTH = True
    return APIClient()


def test_dreaming_prompt_avoids_duplication_and_scopes_large_page_to_matched_sections(demo):
    page = WikiPage.objects.get(pk=RAG_ID)
    huge_intro = "가나다라마바사아자차카타파하 " * 80
    huge_other = "타겟이아닌섹션본문텍스트입니다 " * 80
    body = (
        f"## 개요\n{huge_intro}[^1]\n\n"
        f"## 관련 없는 긴 섹션\n{huge_other}[^2]\n\n"
        "## 핵심 원리\n핵심 원리 섹션의 타겟 문장이다.[^3]"
    )
    save_user_edit(page.pk, 1, body)
    page.refresh_from_db()
    version = current_version(page)
    src = _add_source("03-reinforce-hybrid-rrf.md")
    chunks = list(src.sourcechunk_set.order_by("ordinal"))

    messages = prompt.build_dreaming_messages(
        {"sections": ["개요", "핵심 원리"]},
        src.document,
        chunks,
        [(page, version)],
        [page],
        matched_sections={str(page.pk): ["핵심 원리"]},
        max_candidate_chars=500,
    )
    human = messages[1][1]

    assert "목차: 개요, 관련 없는 긴 섹션, 핵심 원리" in human
    assert "### 핵심 원리" in human
    assert "s3: 핵심 원리 섹션의 타겟 문장이다." in human
    assert "타겟이아닌섹션본문텍스트입니다" not in human
    assert "생략됨" in human
    assert "문장 목록:" not in human


def test_compact_endpoint_returns_202_reuses_active_job_and_rejects_citationless_page(api):
    first = api.post(f"/api/wiki/pages/{RAG_ID}/compact/", {}, format="json")
    second = api.post(f"/api/wiki/pages/{RAG_ID}/compact/", {}, format="json")

    assert first.status_code == 202
    assert set(first.json()) == {"job_id", "job_type", "status"}
    assert first.json()["job_type"] == "compact"
    assert second.json()["job_id"] == first.json()["job_id"]
    assert Job.objects.filter(job_type=Job.JobType.COMPACT).count() == 1

    # 모든 마커를 지워 연결된 인용 청크가 없는 문서는 400 INVALID
    api.put(
        f"/api/wiki/pages/{HYBRID_ID}/",
        {"base_version_no": 1, "body_md": "## 개요\n출처 없는 직접 작성 문장."},
        format="json",
    )
    no_chunks = api.post(f"/api/wiki/pages/{HYBRID_ID}/compact/", {}, format="json")
    assert no_chunks.status_code == 400
    assert no_chunks.json()["error_code"] == "INVALID"


@pytest.mark.django_db(transaction=True)
def test_compact_job_creates_pending_proposal_without_overwriting_page(settings):
    settings.DEV_BYPASS_AUTH = True
    call_command("loaddata", "demo", verbosity=0)
    client = APIClient()

    job_id = client.post(f"/api/wiki/pages/{RAG_ID}/compact/", {}, format="json").json()["job_id"]
    deadline = time.monotonic() + 10
    while (job := client.get(f"/api/jobs/{job_id}/").json())["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, "Compaction Job이 10초 안에 끝나지 않았다"
        time.sleep(0.1)

    assert job["status"] == "succeeded", job["error_message"]
    proposal_id = job["result_summary"]["proposal_id"]
    assert proposal_id is not None
    proposal = Proposal.objects.get(pk=proposal_id)
    assert proposal.reason == Proposal.Reason.COMPACTION
    assert proposal.status == Proposal.Status.PENDING
    assert proposal.candidate_json["op"] == "compact"
    assert proposal.candidate_json["before_body_md"] != proposal.candidate_json["after_body_md"]
    assert proposal.candidate_json["citations"]
    # 자동 덮어쓰기 금지: 사람 승인 전까지 페이지 버전은 그대로 v1
    assert WikiPage.objects.get(pk=RAG_ID).current_version_no == 1


def test_compaction_without_schema_id_uses_latest_revision_of_page_schema(demo):
    from wiki.schema.services import create_schema

    old = current_version(WikiPage.objects.get(pk=RAG_ID)).schema
    newer = create_schema(old.name, old.mode, {**old.rules_json, "summary_depth": "concise"})

    result = compact_page(RAG_ID)

    proposal = Proposal.objects.get(pk=result["proposal_id"])
    assert proposal.candidate_json["schema_id"] == str(newer.id)
    assert newer.revision == old.revision + 1


def test_compact_verifies_citations_repairs_once_and_rejects_persistent_forgery(
    demo, monkeypatch, settings
):
    settings.USE_MOCK_LLM = False
    page = WikiPage.objects.get(pk=RAG_ID)
    sources = linked_source_chunks(current_version(page))
    chunk = sources[0][1][0]
    real_quote = chunk.body_text[:25]

    forged_page = LlmPage(
        title=page.title,
        slug=page.slug,
        change_summary="위조 인용",
        body_md="## 개요\n근거 없는 문장이다.[^1]",
        sentences=[
            LlmSentence(
                sentence_id="s1",
                text="근거 없는 문장이다.",
                citations=[
                    LlmCitation(
                        source_chunk_id=str(chunk.id),
                        quote_text="원문에 절대 없는 위조 문장입니다.",
                    )
                ],
            )
        ],
        category=None,
    )
    valid_page = LlmPage(
        title=page.title,
        slug=page.slug,
        change_summary="수리 통과 재구성",
        body_md="## 개요\n원문 근거를 살려 정리한 문장이다.[^1]",
        sentences=[
            LlmSentence(
                sentence_id="s1",
                text="원문 근거를 살려 정리한 문장이다.",
                citations=[LlmCitation(source_chunk_id=str(chunk.id), quote_text=real_quote)],
            )
        ],
        category=None,
    )

    calls = []

    def invoke_repair(messages, schema):
        calls.append(messages)
        return LlmCompileResult(pages=[forged_page if len(calls) == 1 else valid_page])

    monkeypatch.setattr(llm, "invoke_structured", invoke_repair)
    res = compact_page(RAG_ID)
    assert len(calls) == 2
    assert res["proposal_id"] is not None

    # 2회 연속 실패하면 예외를 내고 새 제안을 만들지 않는다
    before_count = Proposal.objects.count()
    monkeypatch.setattr(
        llm, "invoke_structured", lambda m, s: LlmCompileResult(pages=[forged_page])
    )
    with pytest.raises(CitationVerificationFailed):
        compact_page(RAG_ID)
    assert Proposal.objects.count() == before_count


def test_compact_rejects_link_flattening_that_creates_unverified_marker(
    demo, monkeypatch, settings
):
    settings.USE_MOCK_LLM = False
    page = WikiPage.objects.get(pk=RAG_ID)
    chunk = linked_source_chunks(current_version(page))[0][1][0]
    flattened = LlmPage(
        title=page.title,
        slug=page.slug,
        change_summary="링크 풀기 마커 오염",
        body_md="## 개요\n원문 근거 [[[ghost|^7]]] 덧붙임.[^1]",
        sentences=[
            LlmSentence(
                sentence_id="s1",
                text="원문 근거 [[[ghost|^7]]] 덧붙임.",
                citations=[
                    LlmCitation(source_chunk_id=str(chunk.id), quote_text=chunk.body_text[:25])
                ],
            )
        ],
        category=None,
    )
    before_count = Proposal.objects.count()
    monkeypatch.setattr(llm, "invoke_structured", lambda m, s: LlmCompileResult(pages=[flattened]))

    with pytest.raises(CitationVerificationFailed):
        compact_page(RAG_ID)
    assert Proposal.objects.count() == before_count


def test_accepting_compaction_creates_version_reindexes_and_resets_counter(
    api, django_capture_on_commit_callbacks, reindex_calls
):
    # 직접 편집으로 user_edited=True + 버전 2로 올린 뒤 compaction 생성
    page = WikiPage.objects.get(pk=RAG_ID)
    v1 = current_version(page)
    save_user_edit(page.pk, 1, v1.body_md + "\n추가 메모.")
    page.refresh_from_db()
    assert versions_since_compaction(page) == 1

    res = compact_page(RAG_ID)
    proposal = Proposal.objects.get(pk=res["proposal_id"])

    with django_capture_on_commit_callbacks(execute=True):
        decision = api.post(
            f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
        )

    assert decision.status_code == 200
    assert decision.json()["new_version_no"] == 3
    page.refresh_from_db()
    v3 = current_version(page)
    assert v3.author_type == WikiVersion.AuthorType.PROPOSAL_ACCEPT
    assert v3.metadata_json.get("compacted_version") == 3
    assert versions_since_compaction(page, v3) == 0
    assert page.user_edited is True
    assert WikiCitation.objects.filter(wiki_version=v3).exists()
    assert reindex_calls == [RAG_ID]


EDITED = "사용자가 직접 고친 하이브리드 검색 설명 문장이다."


def _edit_hybrid_s3():
    """hybrid-search v1의 s3을 직접 고쳐 v2(user_edited 문장 1개)를 만든다."""
    page = WikiPage.objects.get(pk=HYBRID_ID)
    v1 = current_version(page)
    save_user_edit(page.pk, 1, v1.body_md.replace(v1.sentences_json[2]["text"], EDITED))
    return WikiCitation.objects.get(
        wiki_version__wiki_page=page, wiki_version__version_no=2, sentence_id="s3"
    )


def _edited_citations(version):
    sid = next(s["sentence_id"] for s in version.sentences_json if s["user_edited"])
    return {
        (str(c.source_chunk_id), c.quote_text)
        for c in WikiCitation.objects.filter(wiki_version=version, sentence_id=sid)
    }


def test_compaction_keeps_user_edited_sentence_and_its_flag_through_accept(api):
    cited = _edit_hybrid_s3()

    proposal = Proposal.objects.get(pk=compact_page(HYBRID_ID)["proposal_id"])

    candidate = proposal.candidate_json
    assert EDITED in candidate["after_body_md"]
    assert [s["text"] for s in candidate["sentences"] if s["user_edited"]] == [EDITED]
    response = api.post(
        f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
    )
    assert response.status_code == 200
    v3 = current_version(WikiPage.objects.get(pk=HYBRID_ID))
    assert [s["text"] for s in v3.sentences_json if s["user_edited"]] == [EDITED]
    assert _edited_citations(v3) == {(str(cited.source_chunk_id), cited.quote_text)}


def test_user_edited_sentences_keep_flag_when_links_differ(api):
    """링크 표기만 다른 사용자 문장은 같은 문장이다. 재구성이 제목에 링크를 넣어도 보호가 남는다."""
    page = WikiPage.objects.get(pk=HYBRID_ID)
    v1 = current_version(page)
    texts = {s["sentence_id"]: s["text"] for s in v1.sentences_json}
    plain = "직접 고친 문장으로 청킹과 함께 쓰면 결과가 안정적이다."
    linked = "자세한 비교는 [[bm25|BM25]]"
    body = v1.body_md.replace(texts["s3"], plain).replace(f"{texts['s5']}[^5]", f"{linked} [^5]")
    save_user_edit(page.pk, 1, body)

    proposal = Proposal.objects.get(pk=compact_page(HYBRID_ID)["proposal_id"])

    flagged = [s["text"] for s in proposal.candidate_json["sentences"] if s["user_edited"]]
    assert flagged == [
        "직접 고친 문장으로 [[chunking|청킹]]과 함께 쓰면 결과가 안정적이다.",
        linked,
    ]
    response = api.post(
        f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
    )
    assert response.status_code == 200
    v3 = current_version(WikiPage.objects.get(pk=HYBRID_ID))
    assert [s["text"] for s in v3.sentences_json if s["user_edited"]] == flagged


def test_compaction_dropping_user_edited_sentence_is_repaired_once_then_rejected(
    demo, monkeypatch, settings
):
    settings.USE_MOCK_LLM = False
    cited = _edit_hybrid_s3()
    page = WikiPage.objects.get(pk=HYBRID_ID)
    citation = LlmCitation(source_chunk_id=str(cited.source_chunk_id), quote_text=cited.quote_text)

    def output(*texts):
        body = " ".join(f"{t}[^{i}]" for i, t in enumerate(texts, 1))
        sentences = [
            LlmSentence(sentence_id=f"s{i}", text=t, citations=[citation])
            for i, t in enumerate(texts, 1)
        ]
        return LlmCompileResult(
            pages=[
                LlmPage(
                    title=page.title,
                    slug=page.slug,
                    change_summary="재구성",
                    body_md=f"## 개념\n{body}",
                    sentences=sentences,
                    category=None,
                )
            ]
        )

    dropped = output("원문 근거로 다시 정리한 문장이다.")
    kept = output("원문 근거로 다시 정리한 문장이다.", EDITED)
    calls = []

    def invoke(messages, schema):
        calls.append(messages)
        return dropped if len(calls) == 1 else kept

    monkeypatch.setattr(llm, "invoke_structured", invoke)
    proposal = Proposal.objects.get(pk=compact_page(HYBRID_ID)["proposal_id"])

    assert EDITED in calls[0][1][1] and "사용자가 직접 고친 문장" in calls[0][1][1]
    assert "사용자가 고친 문장을 글자 그대로 남기지 않았습니다" in calls[1][-1][1]
    assert EDITED in proposal.candidate_json["after_body_md"]

    monkeypatch.setattr(llm, "invoke_structured", lambda m, s: dropped)
    before = Proposal.objects.count()
    with pytest.raises(CitationVerificationFailed):
        compact_page(HYBRID_ID)
    assert Proposal.objects.count() == before


def test_user_edited_page_gets_add_then_compaction_that_keeps_edits_e2e(api, monkeypatch, settings):
    """직접 편집 → Dreaming add 자동 반영 → 누적 Compaction 제안 → 수락까지 고친 문장이 남는다."""
    settings.WIKI_COMPACTION_VERSION_THRESHOLD = 2
    cited = _edit_hybrid_s3()
    _add_source("03-reinforce-hybrid-rrf.md")
    hits = [{"wiki_page_id": HYBRID_ID, "section_title": "개념"}]
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": hits)

    summary = run_dreaming()

    page = WikiPage.objects.get(pk=HYBRID_ID)
    v3 = current_version(page)
    assert (summary["pages_updated"], summary["proposals_created"]) == (1, 1)
    assert v3.version_no == 3 and v3.author_type == "llm" and page.user_edited is True
    assert [s["text"] for s in v3.sentences_json if s["user_edited"]] == [EDITED]
    proposal = Proposal.objects.get(wiki_page=page)
    assert proposal.reason == "compaction" and proposal.base_version == v3
    response = api.post(
        f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
    )
    assert response.status_code == 200
    v4 = current_version(WikiPage.objects.get(pk=HYBRID_ID))
    assert [s["text"] for s in v4.sentences_json if s["user_edited"]] == [EDITED]
    assert _edited_citations(v4) == {(str(cited.source_chunk_id), cited.quote_text)}


def test_stale_compaction_proposal_returns_409_on_accept(api):
    res = compact_page(RAG_ID)
    proposal = Proposal.objects.get(pk=res["proposal_id"])
    page = WikiPage.objects.get(pk=RAG_ID)
    save_user_edit(page.pk, 1, current_version(page).body_md + "\n동시 편집.")

    response = api.post(
        f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json"
    )

    assert response.status_code == 409
    assert response.json()["error_code"] == "VERSION_CONFLICT"
    assert Proposal.objects.get(pk=proposal.id).status == Proposal.Status.PENDING


def test_dreaming_auto_triggers_compaction_proposal_when_threshold_reached(
    demo, monkeypatch, settings
):
    settings.WIKI_COMPACTION_VERSION_THRESHOLD = 1
    _add_source("03-reinforce-hybrid-rrf.md")
    hits = [{"wiki_page_id": PAGE_IDS["hybrid-search"], "section_title": "개요"}]
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": hits)

    summary = run_dreaming()

    hybrid = WikiPage.objects.get(slug="hybrid-search")
    assert hybrid.current_version_no == 2
    assert summary["pages_updated"] == 1
    assert summary["proposals_created"] == 1
    proposal = Proposal.objects.get(wiki_page=hybrid, reason=Proposal.Reason.COMPACTION)
    assert proposal.status == Proposal.Status.PENDING
    assert proposal.base_version.version_no == 2
    assert not needs_compaction(hybrid)


def test_compact_resolves_short_chunk_alias_and_logs_safe_reasons(
    demo, monkeypatch, settings, caplog
):
    settings.USE_MOCK_LLM = False
    cited = _edit_hybrid_s3()
    page = WikiPage.objects.get(pk=HYBRID_ID)
    chunk_id = str(cited.source_chunk_id)
    alias_page = LlmPage(
        title=page.title,
        slug=page.slug,
        change_summary="별칭 재구성",
        body_md=f"## 개념\n{EDITED}[^1]",
        sentences=[
            LlmSentence(
                sentence_id="s1",
                text=EDITED,
                citations=[LlmCitation(source_chunk_id="c1", quote_text=cited.quote_text)],
            )
        ],
        category=None,
    )
    sources = linked_source_chunks(current_version(page))
    chunks_flat = [c for _, chunks in sources for c in chunks]
    alias_of = {str(c.id): f"c{i}" for i, c in enumerate(chunks_flat, 1)}
    alias_page.sentences[0].citations[0].source_chunk_id = alias_of[chunk_id]
    seen = {}

    def invoke_alias(messages, schema):
        seen["prompt"] = messages[1][1]
        return LlmCompileResult(pages=[alias_page])

    monkeypatch.setattr(llm, "invoke_structured", invoke_alias)
    res = compact_page(HYBRID_ID)
    assert "[chunk c1]" in seen["prompt"] and chunk_id not in seen["prompt"]
    assert f'"source_chunk_id": "{alias_of[chunk_id]}"' in seen["prompt"]
    assert res["proposal_id"] is not None

    secret_quote = "비밀컴팩션인용문은절대로로그에남으면안된다."
    forged_page = alias_page.model_copy(deep=True)
    forged_page.sentences[0].citations[0].quote_text = secret_quote
    monkeypatch.setattr(
        llm, "invoke_structured", lambda m, s: LlmCompileResult(pages=[forged_page])
    )
    with (
        caplog.at_level("WARNING", logger="wiki.compaction"),
        pytest.raises(CitationVerificationFailed),
    ):
        compact_page(HYBRID_ID)
    assert "quote_mismatch" in caplog.text
    assert secret_quote not in caplog.text


def test_uncited_user_memo_and_custom_heading_survive_repeated_compaction(api):
    page = WikiPage.objects.get(pk=HYBRID_ID)
    v1 = current_version(page)
    memo = "개인 메모: 배포 전 임계값 [99] 확인 필요."
    custom_heading = "## 개인 체크리스트"
    custom_note = "- 다음 주 회의에서 RRF 가중치 논의"
    body = f"{v1.body_md}\n\n{memo}\n\n{custom_heading}\n{custom_note}\n"
    save_user_edit(page.pk, 1, body)

    # 1차 Compaction + API 수락
    first = compact_page(HYBRID_ID)
    proposal = Proposal.objects.get(pk=first["proposal_id"])
    assert memo in proposal.candidate_json["after_body_md"]
    assert custom_heading in proposal.candidate_json["after_body_md"]
    assert custom_note in proposal.candidate_json["after_body_md"]
    # 사용자 메모의 [99]는 sentences/citations에 섞이지 않는다
    assert all(s["sentence_id"] != "s99" for s in proposal.candidate_json["sentences"])
    res = api.post(f"/api/proposals/{proposal.id}/decision/", {"decision": "accept"}, format="json")
    assert res.status_code == 200

    # 2차 Compaction에서도 그대로 보존된다
    second = compact_page(HYBRID_ID)
    if second["proposal_id"]:
        after = Proposal.objects.get(pk=second["proposal_id"]).candidate_json["after_body_md"]
    else:
        after = current_version(WikiPage.objects.get(pk=HYBRID_ID)).body_md
    assert memo in after
    assert custom_heading in after
    assert custom_note in after


def test_typed_bracket_numbers_never_take_over_a_cited_sentence(demo):
    """사용자가 적은 `[1]`은 글자다. 실제 문장보다 위에 적어도 s1과 그 출처는 그대로다."""
    page = WikiPage.objects.get(pk=HYBRID_ID)
    v1 = current_version(page)
    memo = "[1]번: 이 출처는 다시 읽어볼 것"
    save_user_edit(page.pk, 1, f"{memo}\n\n{v1.body_md}\n\n메모: 위 [2]번 문장은 시험에 나온다 [1]")

    v2 = current_version(WikiPage.objects.get(pk=HYBRID_ID))

    assert v2.sentences_json == v1.sentences_json
    assert not any(s["user_edited"] for s in v2.sentences_json)
    assert WikiCitation.objects.filter(wiki_version=v2).count() == len(v1.sentences_json)


def test_reattached_memo_with_bracket_number_leaves_renumbered_sentences_intact():
    from wiki.compaction import _merge_user_blocks
    from wiki.sentences import parse_markers

    verified = "## 개념\n두 검색을 합친다.[^1]\n## 벡터 검색\n거리가 가까운 문서를 찾는다.[^2]\n"

    merged = _merge_user_blocks(verified, [("개념", "메모: 위 [2]번 문장은 시험에 나온다")])

    assert "메모: 위 [2]번 문장은 시험에 나온다" in merged
    assert [(n, text) for n, text, *_ in parse_markers(merged)] == [
        (1, "두 검색을 합친다."),
        (2, "거리가 가까운 문서를 찾는다."),
    ]


def test_user_edited_sentence_with_literal_bracket_number_survives_compaction(demo):
    page = WikiPage.objects.get(pk=HYBRID_ID)
    v1 = current_version(page)
    edited = "직접 고친 문장이다. [3]번 실험 결과와 [1]번 표를 함께 본다."
    save_user_edit(page.pk, 1, v1.body_md.replace(v1.sentences_json[2]["text"], edited))

    proposal = Proposal.objects.get(pk=compact_page(HYBRID_ID)["proposal_id"])

    kept = [s["text"] for s in proposal.candidate_json["sentences"] if s["user_edited"]]
    assert kept == [edited]
    assert edited in proposal.candidate_json["after_body_md"]


# ── Compaction 제목 변경 (slug 고정, 수락 시 새 버전, 롤백 시 당시 제목) ─────────────────────


def _retitle(monkeypatch, title):
    """모의 Compaction이 본문은 그대로 만들고 제목만 `title`로 바꿔 답하게 한다."""
    original = mock.compaction_result

    def retitled(*args, **kwargs):
        result = original(*args, **kwargs)
        result.pages[0].title = title
        return result

    monkeypatch.setattr(mock, "compaction_result", retitled)


def test_title_changes_only_through_accepted_compaction_and_rollback_restores_it(demo, monkeypatch):
    """시드 버전은 제목 기록 전 버전이다. 바꾼 제목도, 기록 전 제목도 롤백으로 되돌린다."""
    page = WikiPage.objects.get(pk=RAG_ID)
    old_title, slug = page.title, page.slug
    assert "title" not in current_version(page).metadata_json
    _retitle(monkeypatch, "RAG 파이프라인 전체")

    proposal = Proposal.objects.get(pk=compact_page(RAG_ID)["proposal_id"])

    candidate = proposal.candidate_json
    assert (candidate["before_title"], candidate["after_title"]) == (
        old_title,
        "RAG 파이프라인 전체",
    )
    page.refresh_from_db()
    assert page.title == old_title  # 제안만으로는 바뀌지 않는다
    _, new_no = decide_proposal(proposal.id, "accept")
    page.refresh_from_db()
    assert (page.slug, page.title, new_no) == (slug, "RAG 파이프라인 전체", 2)
    assert current_version(page).metadata_json["title"] == "RAG 파이프라인 전체"

    rollback(RAG_ID, 1)
    page.refresh_from_db()
    assert (page.slug, page.title, page.current_version_no) == (slug, old_title, 3)
    assert current_version(page).metadata_json["title"] == old_title
    rollback(RAG_ID, 2)
    page.refresh_from_db()
    assert page.title == "RAG 파이프라인 전체"


def test_title_only_change_is_still_reviewed_and_creates_a_version(demo, monkeypatch):
    decide_proposal(compact_page(RAG_ID)["proposal_id"], "accept")
    assert compact_page(RAG_ID)["unchanged"] is True  # 본문·출처·제목이 같으면 제안이 없다
    _retitle(monkeypatch, "검색 증강 생성 개요")

    proposal = Proposal.objects.get(pk=compact_page(RAG_ID)["proposal_id"])
    candidate = proposal.candidate_json
    assert candidate["after_body_md"] == candidate["before_body_md"]
    decide_proposal(proposal.id, "accept")

    page = WikiPage.objects.get(pk=RAG_ID)
    assert (page.title, page.current_version_no) == ("검색 증강 생성 개요", 3)


def test_noop_saves_on_versions_without_title_metadata_create_no_version(demo):
    page = WikiPage.objects.get(pk=RAG_ID)
    v1 = current_version(page)
    assert "title" not in v1.metadata_json

    save_user_edit(RAG_ID, 1, v1.body_md)
    with transaction.atomic():
        created = create_version(
            WikiPage.objects.select_for_update().get(pk=RAG_ID),
            schema_id=v1.schema_id,
            body_md=v1.body_md,
            sentences=v1.sentences_json,
            citations=list(citations_of(v1)),
            metadata=v1.metadata_json,
            change_summary=None,
            author_type=WikiVersion.AuthorType.LLM,
        )

    assert created is None
    assert WikiPage.objects.get(pk=RAG_ID).current_version_no == 1


def test_stale_or_pre_title_proposals_never_rename_the_page(demo, monkeypatch):
    _retitle(monkeypatch, "바뀐 제목")
    proposal = Proposal.objects.get(pk=compact_page(RAG_ID)["proposal_id"])
    page = WikiPage.objects.get(pk=RAG_ID)
    old_title = page.title
    save_user_edit(RAG_ID, 1, f"{current_version(page).body_md}\n\n직접 적은 메모")

    with pytest.raises(VersionConflict):
        decide_proposal(proposal.id, "accept")
    assert WikiPage.objects.get(pk=RAG_ID).title == old_title

    # 제목 필드가 생기기 전에 만든 제안은 수락해도 제목을 그대로 둔다
    page.refresh_from_db()
    legacy = Proposal.objects.create(
        wiki_page_id=RAG_ID,
        base_version=current_version(page),
        reason=Proposal.Reason.COMPACTION,
        candidate_json={
            k: v
            for k, v in proposal.candidate_json.items()
            if k not in ("before_title", "after_title")
        },
    )
    _, new_no = decide_proposal(legacy.id, "accept")
    page.refresh_from_db()
    assert (page.title, new_no) == (old_title, 3)
