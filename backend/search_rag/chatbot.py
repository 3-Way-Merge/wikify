"""F12: 출처 기반 RAG 챗봇 (docs/SPEC.md §7.3, docs/adr/0001-wiki-retrieval-design.md §6.1).

검색 점수(1차)와 답변 LLM의 근거 판정·인용(2차) 두 관문을 모두 넘어야 답하고, 아니면 보류한다.
"""

import logging
import re
import time

from django.conf import settings
from pydantic import BaseModel, Field

from search_rag import contracts
from search_rag.models import ChatLog
from wiki import llm

logger = logging.getLogger(__name__)

HOLD_ANSWER = "현재 위키에서 근거를 찾지 못했습니다."
TOP_K = 5
# 위키 본문 규칙과 달리 [1][2]처럼 붙은 마커도 하나씩 잡는다
MARKER = re.compile(r"\[(\d+)\]")
FIRST_SENTENCE = re.compile(r".+?[.!?。](?=\s|$)", re.S)

SYSTEM = """너는 사용자의 개인 위키만 근거로 질문에 답한다.
- 아래 번호가 붙은 근거 섹션에 적힌 내용으로만 한국어로 답한다. 일반 상식이나 추측을 더하지 않는다.
- 답의 문장마다 끝에 그 문장의 근거 섹션 번호를 [n]으로 붙인다(예: ...이다.[2]).
- 근거 섹션만으로 답할 수 없으면 insufficient를 true로 하고 answer는 빈 문자열로 둔다."""


class LlmChatAnswer(BaseModel):
    insufficient: bool = Field(description="근거 섹션만으로 답할 수 없으면 true")
    answer: str = Field(description="문장마다 근거 섹션 번호 [n]을 붙인 답변")


def answer_question(question: str, retrieval_mode: str) -> ChatLog:
    """질문 하나에 답하거나 보류하고, 어느 쪽이든 `ChatLog`로 남긴다."""
    started = time.monotonic()
    hits = contracts.search_wiki(question, top_k=TOP_K, mode=retrieval_mode)
    # 출처가 없는 섹션은 [n]이 인용으로 이어질 수 없으므로 근거 번호를 주지 않는다
    evidence = [hit for hit in hits if hit["citations"]]
    answer, citations = HOLD_ANSWER, []
    if _passes_score_gate(hits) and evidence:
        result = _generate(question, evidence)
        if not result.insufficient:
            answer, citations = _cite(result.answer, evidence)
    return ChatLog.objects.create(
        question=question,
        answer=answer,
        citations_json=citations,
        retrieval_mode=retrieval_mode,
        latency_ms=int((time.monotonic() - started) * 1000),
    )


def _passes_score_gate(hits: list[dict]) -> bool:
    # shortcut: 임베딩이 없어 search_wiki가 모든 모드를 BM25로 계산하므로 keyword 임계값만 본다.
    # T16에서 vector·hybrid가 cosine 점수를 내면 RAG_SCORE_THRESHOLD_VECTOR로 판정한다(§7.3)
    threshold = settings.RAG_SCORE_THRESHOLD_KEYWORD
    if threshold is None:
        # 명세대로 모두 보류하지만, 예전 .env에 빈 값이 남은 설정 누락과 구별되게 남긴다
        logger.warning("RAG_SCORE_THRESHOLD_KEYWORD is not set; every question is held")
        return False
    return bool(hits) and hits[0]["score"] >= threshold


def _generate(question: str, evidence: list[dict]) -> LlmChatAnswer:
    if settings.USE_MOCK_LLM:
        # 모의 LLM: 1위 근거 섹션의 첫 문장을 그대로 답한다
        content = evidence[0]["content"]
        first = FIRST_SENTENCE.match(content)
        return LlmChatAnswer(insufficient=False, answer=f"{first.group() if first else content}[1]")
    sections = "\n\n".join(
        f"[{n}] {hit['section_title']}\n{hit['content']}" for n, hit in enumerate(evidence, 1)
    )
    messages = [("system", SYSTEM), ("human", f"## 근거 섹션\n{sections}\n\n## 질문\n{question}")]
    return llm.invoke_structured(messages, LlmChatAnswer)


def _cite(answer: str, evidence: list[dict]) -> tuple[str, list[dict]]:
    """근거 번호 [n]을 응답 `citations` 순번으로 바꾼다. 이어지는 근거가 하나도 없으면 보류한다.

    인용한 섹션마다 첫 출처 하나를 처음 나온 순서대로 싣고, 없는 번호의 마커는 지운다.
    """
    order: dict[int, int] = {}

    def renumber(m: re.Match) -> str:
        n = int(m.group(1))
        if not 1 <= n <= len(evidence):
            return ""
        return f"[{order.setdefault(n, len(order) + 1)}]"

    text = MARKER.sub(renumber, answer).strip()
    if not order:
        return HOLD_ANSWER, []
    citations = []
    for n in order:
        hit = evidence[n - 1]
        source = hit["citations"][0]
        citations.append(
            {
                "wiki_page_id": hit["wiki_page_id"],
                "version_id": hit["version_id"],
                "section_title": hit["section_title"],
                "source_chunk_id": source["source_chunk_id"],
                "quote_text": source["quote_text"],
                "original_url": source["original_url"],
            }
        )
    return text, citations
