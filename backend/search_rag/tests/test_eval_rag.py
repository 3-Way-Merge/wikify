import pytest

from search_rag import chatbot
from search_rag.management.commands.eval_rag import (
    LlmLimitReached,
    Recorder,
    has_conflict,
    has_noise,
    hit_at_3,
    is_contaminated,
    is_correct,
)


def _hit(page_id, content, chunk_ids=()):
    return {
        "wiki_page_id": page_id,
        "section_title": "제목",
        "content": content,
        "citations": [{"source_chunk_id": c} for c in chunk_ids],
    }


def test_hit_at_3_needs_gold_doc_with_gold_term_in_top_three():
    doc_of = {"p1": "gold", "p2": "other"}
    hits = [_hit("p2", "12분"), _hit("p2", "x"), _hit("p1", "RPO는 12분이다")]
    assert hit_at_3(hits, doc_of, "gold", ["12분"])
    # 정답 문서가 4위면 놓친 것이다
    assert not hit_at_3([_hit("p2", "x"), *hits], doc_of, "gold", ["12분"])


def test_is_correct_needs_every_answer_term_and_no_hold():
    assert is_correct("한도는 6,300회이고 1분 단위다.[1]", ["6,300", "1분"])
    assert not is_correct("한도는 6,300회다.[1]", ["6,300", "1분"])
    assert not is_correct(chatbot.HOLD_ANSWER, [])


def test_digit_comma_is_ignored_on_both_sides_only_between_digits():
    assert is_correct("기본값은 1740회입니다.[1]", ["1,740"])
    assert is_correct("기본값은 1,740회입니다.[1]", ["1740"])
    # 숫자 사이가 아닌 쉼표와 공백·단위는 정규화하지 않는다
    assert not is_correct("기본값은 1 740회입니다.[1]", ["1,740"])


def test_is_contaminated_by_history_term_or_history_citation():
    citations = [{"wiki_page_id": "new"}]
    assert is_contaminated("logq 분당 호출 한도", ["로그", "logq"], citations, "old")
    assert is_contaminated("분당 호출 한도", ["로그"], [{"wiki_page_id": "old"}], "old")
    assert not is_contaminated("분당 호출 한도", ["로그", "logq"], citations, "old")


def test_has_noise_when_any_evidence_cites_noise_chunk():
    evidence = [_hit("p1", "a", ["c1"]), _hit("p2", "b", ["c2", "n1"])]
    assert has_noise(evidence, {"n1"})
    assert not has_noise(evidence, {"n2"})


def test_has_conflict_when_unapproved_value_appears():
    assert has_conflict("기본값은 2150회입니다.[1]", ["2,150"])
    assert not has_conflict("기본값은 1,740회입니다.[1]", ["2,150"])


def test_recorder_counts_calls_keeps_rewrite_and_stops_before_exceeding_cap():
    sent = []

    def invoke(messages, schema):
        sent.append(schema)
        return schema(query="배포 금지 시간대 승인 인원")

    rec = Recorder(1, invoke, search=None, generate=None)
    rec.invoke([("human", "q")], chatbot.LlmRewrite)
    assert rec.calls == {"LlmRewrite": 1} and rec.query == "배포 금지 시간대 승인 인원"
    with pytest.raises(LlmLimitReached):
        rec.invoke([("human", "q")], chatbot.LlmRewrite)
    assert len(sent) == 1 and rec.total == 1
