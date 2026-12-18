"""RAG 품질 평가 커맨드 (ADR 0007 §3~§6).

실험 ①: 기준선 → `+aliases/적응형 RRF` → `+history Rewrite` → `+2단 드릴다운` 4단계(A~H 48문항)와
단계 1의 검색 전용 분해(`별칭만`·`가중치만`). 실험 ②: `Gold` · `Bronze` · `Gold+드릴다운`
(`history`가 없는 A~D·G·H·I 44문항). 단계 전환은 제품 코드의 플래그 없이 이 커맨드 안에서
`chatbot._rrf_weights`·`chatbot._drilldown`을 바꿔 끼우고 `history`를 비워서만 한다.
채점은 모두 문자열 대조이고 LLM 채점은 없다.
"""

from __future__ import annotations

import json
import re
import tempfile
import time
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

import tiktoken
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.test import override_settings

from collector.models import SourceChunk, SourceDocument
from search_rag import chatbot, contracts, sqlite_index
from wiki.models import WikiPage

EVAL_DIR = Path(settings.BASE_DIR) / "seeds" / "eval"
MODE = "hybrid"
# 숫자 사이 쉼표만 뺀다(`1,740` = `1740`). 그 밖의 정규화는 하지 않는다(실측 전 고정)
DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d)")
ANSWER_SCHEMAS = ("LlmChatAnswer", "LlmDrilldownAnswer")
# (이름, 색인, 적응형 RRF 가중치, history, 드릴다운)
STAGES = [
    ("0 기준선", "noalias", False, False, False),
    ("1 +aliases/RRF", "alias", True, False, False),
    ("2 +history", "alias", True, True, False),
    ("3 +drilldown", "alias", True, True, True),
]
# 검색 전용 분해: (이름, 색인, 적응형 RRF 가중치)
SEARCH_ONLY = [("별칭만", "alias", False), ("가중치만", "noalias", True)]


def _has(text: str, term: str) -> bool:
    return DIGIT_COMMA.sub("", term) in DIGIT_COMMA.sub("", text)


def hit_at_3(
    hits: list[dict], doc_of: dict[str, str], gold_doc: str, gold_terms: list[str]
) -> bool:
    """상위 3건 안에 정답 문서의 섹션·청크가 있고 그 내용에 `gold_terms` 중 하나가 있다."""
    return any(
        doc_of.get(h["wiki_page_id"]) == gold_doc
        and any(_has(f"{h['section_title']}\n{h['content']}", t) for t in gold_terms)
        for h in hits[:3]
    )


def is_correct(answer: str, answer_terms: list[str]) -> bool:
    return answer != chatbot.HOLD_ANSWER and all(_has(answer, t) for t in answer_terms)


def is_contaminated(
    query: str, history_terms: list[str], citations: list[dict], history_page_id: str
) -> bool:
    """재작성한 질의에 앞 주제 핵심어가 있거나 답변 인용에 앞 주제 문서가 있다."""
    return any(_has(query, t) for t in history_terms) or any(
        c["wiki_page_id"] == history_page_id for c in citations
    )


def has_noise(evidence: list[dict], noise_chunk_ids: set[str]) -> bool:
    """답변 LLM에 넘긴 근거 중 하나라도 노이즈 원문의 청크이거나 그 청크를 인용한다."""
    return any(c["source_chunk_id"] in noise_chunk_ids for h in evidence for c in h["citations"])


def has_conflict(answer: str, conflict_terms: list[str]) -> bool:
    return any(_has(answer, t) for t in conflict_terms)


class LlmLimitReached(Exception):
    pass


class Recorder:
    """검색·답변 생성·LLM 호출을 감싸 문항마다 실제로 쓴 값과 호출 수를 남긴다."""

    def __init__(self, max_calls: int, invoke, search, generate):
        self.max_calls, self.total = max_calls, 0
        self._invoke, self._search, self._generate = invoke, search, generate
        self.reset()

    def reset(self) -> None:
        self.calls: Counter = Counter()
        self.tokens = 0
        self.query: str | None = None
        self.hits: list[dict] = []
        self.search_ms = 0.0
        self.evidence: list[dict] = []
        self.insufficient: bool | None = None
        self.drilldown_insufficient: bool | None = None

    def invoke(self, messages, schema):
        # 상한을 넘는 호출은 공급자에 보내기 전에 멈춘다
        if self.total >= self.max_calls:
            raise LlmLimitReached
        self.total += 1
        self.calls[schema.__name__] += 1
        if schema.__name__ in ANSWER_SCHEMAS:
            text = "\n".join(content for _, content in messages)
            self.tokens += len(tiktoken.get_encoding("o200k_base").encode(text))
        result = self._invoke(messages, schema)
        if schema is chatbot.LlmRewrite:
            self.query = result.query
        if schema is chatbot.LlmDrilldownAnswer:
            self.drilldown_insufficient = result.insufficient
        return result

    def search(self, query, **kwargs):
        started = time.monotonic()
        self.hits = self._search(query, **kwargs)
        self.search_ms = (time.monotonic() - started) * 1000
        return self.hits

    def generate(self, question, evidence):
        self.evidence = evidence
        result = self._generate(question, evidence)
        self.insufficient = result.insufficient
        return result


def _bronze_answer(question: str) -> tuple[str, list[dict]]:
    """원문 청크 색인으로 Gold와 같은 1차 관문·답변·인용 경로를 탄다."""
    hits = contracts.search_wiki(
        question, top_k=chatbot.TOP_K, mode=MODE, rrf_weights=chatbot._rrf_weights(question)
    )
    evidence, total = [], 0
    for hit in hits:
        total += len(hit["content"])
        if total > chatbot.DRILLDOWN_MAX_CHARS:
            break
        evidence.append(hit)
    if not (chatbot._passes_score_gate(hits) and evidence):
        return chatbot.HOLD_ANSWER, []
    result = chatbot._generate(question, evidence)
    if result.insufficient:
        return chatbot.HOLD_ANSWER, []
    return chatbot._cite(result.answer, evidence)


def _ratio(rows: list[dict], key: str, categories: str = "ABCDEFGHI") -> str | None:
    picked = [r for r in rows if r["category"] in categories and r.get(key) is not None]
    return f"{sum(bool(r[key]) for r in picked)}/{len(picked)}" if picked else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _summary(rows: list[dict]) -> dict[str, Any]:
    correct_vec = [
        r["top_vector"] for r in rows if r.get("correct") and r["top_vector"] is not None
    ]
    hold_vec = [
        r["top_vector"] for r in rows if r["expected"] == "hold" and r.get("top_vector") is not None
    ]
    return {
        "n": len(rows),
        "hit3": _ratio(rows, "hit3"),
        "gate": _ratio(rows, "gate"),
        "correct": _ratio(rows, "correct"),
        "false_hold": _ratio(rows, "held", "ABCDEF"),
        "false_answer": sum(not r["held"] for r in rows if r["expected"] == "hold"),
        "contamination": _ratio(rows, "contaminated"),
        "g_correct": _ratio(rows, "correct", "G"),
        "noise": _ratio(rows, "noise"),
        "conflict": _ratio(rows, "conflict"),
        "avg_input_tokens": _mean([r["tokens"] for r in rows]),
        "avg_search_ms": _mean([r["search_ms"] for r in rows]),
        "avg_total_ms": _mean([r["total_ms"] for r in rows]),
        "llm_calls_per_question": _mean([sum(r["llm_calls"].values()) for r in rows]),
        "llm_calls": dict(sum((Counter(r["llm_calls"]) for r in rows), Counter())),
        "hold_margin": {
            "correct_min_vector": min(correct_vec) if correct_vec else None,
            "hold_max_vector": max(hold_vec) if hold_vec else None,
        },
        "hit3_by_category": {c: _ratio(rows, "hit3", c) for c in "ABCDEFGHI"},
        "correct_by_category": {c: _ratio(rows, "correct", c) for c in "ABCDEFGHI"},
    }


class Command(BaseCommand):
    help = "ADR 0007 실험 ①(4단계·검색 전용 분해)과 실험 ②(Gold·Bronze·Gold+드릴다운)를 채점한다."

    def add_arguments(self, parser):
        parser.add_argument("--out", help="결과 JSON 경로")
        parser.add_argument("--max-llm-calls", type=int, default=400)

    def handle(self, *args, **options):
        if settings.SEARCH_BACKEND != "sqlite":
            raise CommandError(
                "eval_rag는 SEARCH_BACKEND=sqlite에서만 단계별 색인을 바꿀 수 있습니다."
            )
        questions = json.loads((EVAL_DIR / "questions.json").read_text(encoding="utf-8"))
        files = {
            p.read_text(encoding="utf-8").partition("\n")[0].removeprefix("# ").strip(): p.name
            for p in (EVAL_DIR / "sources").glob("*.md")
        }
        docs = list(SourceDocument.objects.all())
        self.source_of = {str(d.id): files.get(d.title) for d in docs}
        if sorted(map(str, self.source_of.values())) != sorted(files.values()):
            raise CommandError(
                "DB 원문이 평가 원문 16건과 맞지 않습니다. seeds/eval/gold.json을 넣으세요."
            )
        noise_titles = [t for t, name in files.items() if "-noise-" in name]
        self.noise_chunk_ids = {
            str(pk)
            for pk in SourceChunk.objects.filter(
                source_version__document__title__in=noise_titles
            ).values_list("id", flat=True)
        }
        self.slug_of = {str(pk): slug for pk, slug in WikiPage.objects.values_list("id", "slug")}
        self.page_of = {slug: pk for pk, slug in self.slug_of.items()}
        exp1 = [q for q in questions if q["category"] in "ABCDEFGH"]
        exp2 = [q for q in questions if "history" not in q and q["category"] in "ABCDGHI"]

        self.runs: dict[str, list[dict]] = {}
        self.search_only: dict[str, list[dict]] = {}
        self.rec = Recorder(
            options["max_llm_calls"],
            chatbot.llm.invoke_structured,
            contracts.search_wiki,
            chatbot._generate,
        )
        stopped = False
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            stack.enter_context(patch.object(chatbot.llm, "invoke_structured", self.rec.invoke))
            stack.enter_context(patch.object(contracts, "search_wiki", self.rec.search))
            stack.enter_context(patch.object(chatbot, "_generate", self.rec.generate))
            self.paths = self._build_indexes(Path(tmp))
            try:
                self._experiment_1(exp1)
                self._experiment_2(exp2)
            except LlmLimitReached:
                stopped = True
                self.stdout.write(
                    self.style.WARNING(f"LLM 호출 상한 {self.rec.max_calls}회에 닿아 멈춤")
                )

        result = {
            "llm_calls": self.rec.total,
            "stopped": stopped,
            "search_only": {
                name: {
                    "hit3": _ratio(rows, "hit3"),
                    "gate": _ratio(rows, "gate"),
                    "hit3_by_category": {c: _ratio(rows, "hit3", c) for c in "ABCDEFGH"},
                    "questions": rows,
                }
                for name, rows in self.search_only.items()
            },
            "runs": {
                name: {"summary": _summary(rows), "questions": rows}
                for name, rows in self.runs.items()
            },
        }
        self._print_summary(result)
        if options["out"]:
            Path(options["out"]).write_text(
                json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
            )

    def _build_indexes(self, tmp: Path) -> dict[str, Path]:
        """별칭 있는 위키·별칭 없는 위키·Bronze(원문 청크) 색인을 임시 폴더에 따로 만든다."""
        gold = contracts._all_sections()
        bronze = [
            {
                "wiki_page_id": str(chunk.source_version.document_id),
                "version_id": str(chunk.source_version_id),
                "page_title": chunk.source_version.document.title,
                "aliases": [],
                "section_title": chunk.locator,
                "content": chunk.body_text,
                "citations": [
                    {
                        "source_chunk_id": str(chunk.id),
                        "quote_text": chunk.body_text,
                        "original_url": chunk.source_version.document.original_url,
                        "collected_at": chunk.source_version.created_at.isoformat(),
                    }
                ],
            }
            for chunk in SourceChunk.objects.select_related("source_version__document")
        ]
        sets = {
            "alias": gold,
            "noalias": [{**s, "aliases": []} for s in gold],
            "bronze": bronze,
        }
        paths = {}
        for name, sections in sets.items():
            paths[name] = tmp / f"{name}.sqlite3"
            by_page: dict[str, list[dict]] = {}
            for s in sections:
                by_page.setdefault(s["wiki_page_id"], []).append(s)
            with override_settings(SEARCH_SQLITE_PATH=paths[name]):
                for page_id, page_sections in by_page.items():
                    sqlite_index.index_sections(page_id, page_sections)
        return paths

    def _stage(self, stack: ExitStack, index: str, weights: bool, drilldown: bool) -> None:
        stack.enter_context(override_settings(SEARCH_SQLITE_PATH=self.paths[index]))
        if not weights:
            stack.enter_context(patch.object(chatbot, "_rrf_weights", return_value=(1.0, 1.0)))
        if not drilldown:
            stack.enter_context(
                patch.object(chatbot, "_drilldown", return_value=(chatbot.HOLD_ANSWER, []))
            )

    def _experiment_1(self, questions: list[dict]) -> None:
        for name, index, weights in SEARCH_ONLY:
            rows = self.search_only.setdefault(name, [])
            with ExitStack() as stack:
                self._stage(stack, index, weights, drilldown=True)
                for q in questions:
                    hits = contracts.search_wiki(
                        q["question"],
                        top_k=chatbot.TOP_K,
                        mode=MODE,
                        rrf_weights=chatbot._rrf_weights(q["question"]),
                    )
                    row = {
                        "id": q["id"],
                        "category": q["category"],
                        "hit3": hit_at_3(hits, self.slug_of, q["gold_slug"], q["gold_terms"])
                        if "gold_terms" in q
                        else None,
                        "gate": chatbot._passes_score_gate(hits),
                    }
                    rows.append(row)
                    self.stdout.write(f"{name:16s} {q['id']} hit3={row['hit3']} gate={row['gate']}")
        for name, index, weights, history, drilldown in STAGES:
            with ExitStack() as stack:
                self._stage(stack, index, weights, drilldown)
                for q in questions:
                    self._ask(name, q, q.get("history", []) if history else [])

    def _experiment_2(self, questions: list[dict]) -> None:
        # history가 없는 문항은 단계 2·3과 설정이 같으므로 그 행을 다시 쓰고 I 문항만 새로 돈다
        for name, stage in (("Gold", STAGES[2]), ("Gold+drilldown", STAGES[3])):
            done = {r["id"]: r for r in self.runs[stage[0]]}
            self.runs[name] = [done[q["id"]] for q in questions if q["id"] in done]
            _, index, weights, _, drilldown = stage
            with ExitStack() as stack:
                self._stage(stack, index, weights, drilldown)
                for q in questions:
                    if q["id"] not in done:
                        self._ask(name, q, [])
        with override_settings(SEARCH_SQLITE_PATH=self.paths["bronze"]):
            for q in questions:
                self._ask("Bronze", q, [], bronze=True)

    def _ask(self, run: str, q: dict, history: list[dict], bronze: bool = False) -> None:
        rec = self.rec
        rec.reset()
        started = time.monotonic()
        if bronze:
            answer, citations = _bronze_answer(q["question"])
        else:
            log = chatbot.answer_question(q["question"], MODE, history=history)
            answer, citations = log.answer, log.citations_json
        total_ms = (time.monotonic() - started) * 1000
        query = rec.query or q["question"]
        doc_of, gold_doc = (
            (self.source_of, q.get("gold_source")) if bronze else (self.slug_of, q.get("gold_slug"))
        )
        row = {
            "id": q["id"],
            "category": q["category"],
            "expected": q["expected"],
            "query": query,
            "answer": answer,
            "held": answer == chatbot.HOLD_ANSWER,
            "hit3": hit_at_3(rec.hits, doc_of, gold_doc, q["gold_terms"])
            if "gold_terms" in q
            else None,
            "gate": chatbot._passes_score_gate(rec.hits),
            "correct": is_correct(answer, q["answer_terms"]) if "answer_terms" in q else None,
            "contaminated": is_contaminated(
                query, q["history_terms"], citations, self.page_of.get(q["history_slug"], "")
            )
            if q["category"] == "F"
            else None,
            "noise": has_noise(rec.evidence, self.noise_chunk_ids),
            "conflict": has_conflict(answer, q["conflict_terms"])
            if "conflict_terms" in q
            else None,
            "insufficient": rec.insufficient,
            # 드릴다운 LLM이 답했는데 보류면 인용 재검증 실패다
            "drilldown_insufficient": rec.drilldown_insufficient,
            "llm_calls": dict(rec.calls),
            "tokens": rec.tokens,
            "search_ms": round(rec.search_ms, 1),
            "total_ms": round(total_ms, 1),
            "top_vector": rec.hits[0].get("vector_score") if rec.hits else None,
        }
        self.runs.setdefault(run, []).append(row)
        self.stdout.write(
            f"{run:16s} {q['id']} hit3={row['hit3']} gate={row['gate']} held={row['held']}"
            f" correct={row['correct']} calls={sum(rec.calls.values())}"
            f" | {row['search_ms']}ms / {row['total_ms']}ms"
        )

    def _print_summary(self, result: dict) -> None:
        self.stdout.write(f"\n=== SUMMARY (LLM 호출 {result['llm_calls']}회) ===")
        for name, stats in result["search_only"].items():
            self.stdout.write(
                f"  {name:16s} 검색 전용 Hit@3={stats['hit3']} Gate={stats['gate']}"
                f" | {stats['hit3_by_category']}"
            )
        for name, run in result["runs"].items():
            s = run["summary"]
            self.stdout.write(
                f"  {name:16s} Hit@3={s['hit3']} 정답={s['correct']} 오보류={s['false_hold']}"
                f" 오답변={s['false_answer']} 오염={s['contamination']} G정답={s['g_correct']}"
                f" 노이즈={s['noise']} 상충={s['conflict']} 토큰={s['avg_input_tokens']}"
                f" | 검색 {s['avg_search_ms']}ms 전체 {s['avg_total_ms']}ms"
                f" 호출/문항 {s['llm_calls_per_question']} {s['llm_calls']}"
                f" | 마진 {s['hold_margin']}"
            )
            self.stdout.write(
                f"  {'':16s} Hit@3 범주별 {s['hit3_by_category']}"
                f" 정답 범주별 {s['correct_by_category']}"
            )
