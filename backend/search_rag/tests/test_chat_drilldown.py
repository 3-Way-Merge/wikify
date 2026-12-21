import pytest
from django.utils import timezone

from collector.models import SourceChunk, SourceDocument
from search_rag import chatbot
from search_rag.chatbot import HOLD_ANSWER
from search_rag.models import ChatLog
from search_rag.tests.test_chat_api import ANSWERABLE, UNRELATED
from wiki.validator.citations import match_quote

INSUFFICIENT = {"insufficient": True, "answer": "", "citations": []}


@pytest.fixture
def fake_llm(settings, monkeypatch):
    """스키마 이름마다 정해 둔 출력을 돌려주고 `(schema, messages)`를 기록한다."""
    settings.USE_MOCK_LLM = False
    calls = []

    def use(outputs):
        def invoke(messages, schema):
            calls.append((schema, messages))
            return schema.model_validate(outputs[schema.__name__])

        monkeypatch.setattr(chatbot.llm, "invoke_structured", invoke)
        return calls

    return use


@pytest.fixture
def evidence(api):
    hits = chatbot.contracts.search_wiki(ANSWERABLE, top_k=chatbot.TOP_K)
    return [hit for hit in hits if hit["citations"]]


def _quote(chunk_id) -> str:
    """청크 본문에서 그대로 따온 인용문 하나."""
    return " ".join(SourceChunk.objects.get(pk=chunk_id).body_text.split())[:30]


def _drilldown_output(chunk_id, quote_text) -> dict:
    citations = [{"source_chunk_id": str(chunk_id), "quote_text": quote_text}]
    return {"insufficient": False, "answer": "원문에 따르면 그렇다.[1]", "citations": citations}


def test_drilldown_answers_from_linked_chunk(api, fake_llm, evidence):
    hit = evidence[0]
    source = hit["citations"][0]
    chunk_id = source["source_chunk_id"]
    quote = _quote(chunk_id)
    calls = fake_llm(
        {"LlmChatAnswer": INSUFFICIENT, "LlmDrilldownAnswer": _drilldown_output(chunk_id, quote)}
    )

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert [schema for schema, _ in calls] == [chatbot.LlmChatAnswer, chatbot.LlmDrilldownAnswer]
    assert body["answer"] == "원문에 따르면 그렇다.[1]"
    assert body["citations"] == [
        {
            "wiki_page_id": hit["wiki_page_id"],
            "version_id": hit["version_id"],
            "section_title": hit["section_title"],
            "source_chunk_id": chunk_id,
            "quote_text": match_quote(quote, SourceChunk.objects.get(pk=chunk_id).body_text),
            "original_url": source["original_url"],
        }
    ]
    assert ChatLog.objects.get(pk=body["chat_log_id"]).citations_json == body["citations"]


def test_drilldown_never_reads_chunks_of_an_archived_source(api, fake_llm, evidence):
    chunk_id = evidence[0]["citations"][0]["source_chunk_id"]
    SourceDocument.objects.filter(sourceversion__sourcechunk__pk=chunk_id).update(
        archived_at=timezone.now()
    )
    output = _drilldown_output(chunk_id, _quote(chunk_id))
    calls = fake_llm({"LlmChatAnswer": INSUFFICIENT, "LlmDrilldownAnswer": output})

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    # 숨긴 원문의 본문은 LLM 입력에 싣지 않고, 그 청크를 인용한 답도 통과시키지 않는다
    drilldown = [messages for schema, messages in calls if schema is chatbot.LlmDrilldownAnswer]
    assert all(f'<chunk id="{chunk_id}">' not in m[1][1] for m in drilldown)
    assert body["answer"] == HOLD_ANSWER and body["citations"] == []


def test_drilldown_quote_mismatch_is_held(api, fake_llm, evidence):
    chunk_id = evidence[0]["citations"][0]["source_chunk_id"]
    output = _drilldown_output(chunk_id, "원문 어디에도 없는 문장을 지어냈다")
    calls = fake_llm({"LlmChatAnswer": INSUFFICIENT, "LlmDrilldownAnswer": output})

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert [schema for schema, _ in calls] == [chatbot.LlmChatAnswer, chatbot.LlmDrilldownAnswer]
    assert body["answer"] == HOLD_ANSWER and body["citations"] == []


def test_drilldown_citing_unlinked_chunk_is_held(api, fake_llm, evidence):
    cited = {c["source_chunk_id"] for hit in evidence for c in hit["citations"]}
    unlinked = SourceChunk.objects.exclude(pk__in=cited).first()
    output = _drilldown_output(unlinked.pk, _quote(unlinked.pk))
    calls = fake_llm({"LlmChatAnswer": INSUFFICIENT, "LlmDrilldownAnswer": output})

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert [schema for schema, _ in calls] == [chatbot.LlmChatAnswer, chatbot.LlmDrilldownAnswer]
    assert body["answer"] == HOLD_ANSWER and body["citations"] == []


def test_score_gate_hold_skips_drilldown(api, fake_llm, monkeypatch):
    drilldowns = []
    monkeypatch.setattr(chatbot, "_drilldown", lambda *args: drilldowns.append(args))
    calls = fake_llm({"LlmChatAnswer": INSUFFICIENT, "LlmDrilldownAnswer": INSUFFICIENT})

    body = api.post("/api/chat/", {"question": UNRELATED}, format="json").json()

    assert body["answer"] == HOLD_ANSWER
    assert calls == [] and drilldowns == []


def test_sufficient_answer_skips_drilldown(api, fake_llm):
    calls = fake_llm({"LlmChatAnswer": {"insufficient": False, "answer": "답.[1]"}})

    body = api.post("/api/chat/", {"question": ANSWERABLE}, format="json").json()

    assert body["answer"] != HOLD_ANSWER
    assert chatbot.LlmDrilldownAnswer not in [schema for schema, _ in calls]
