"""10문항 검색 평가 커맨드 (`keyword` · `vector` · `hybrid` Hit@3 및 보류 정확도 실측)."""

from __future__ import annotations

import time
from typing import Any

from django.core.management.base import BaseCommand

from config.exceptions import ServiceUnavailable
from search_rag import chatbot, contracts
from wiki.models import WikiPage

EVAL_SET: list[dict[str, Any]] = [
    {
        "id": "Q01",
        "type": "exact_kr",
        "question": "BM25 문서 길이 보정 가중치 원리",
        "gold_terms": ["bm25", "길이"],
        "expected_refusal": False,
    },
    {
        "id": "Q02",
        "type": "exact_kr",
        "question": "청킹 권장 크기 500토큰 겹침 50토큰",
        "gold_terms": ["500", "청킹", "청크"],
        "expected_refusal": False,
    },
    {
        "id": "Q03",
        "type": "paraphrase_kr",
        "question": "쓰인 표현이 달라도 뜻이 비슷한 문서를 찾아내는 방법",
        "gold_terms": ["임베딩", "코사인", "유사도"],
        "expected_refusal": False,
    },
    {
        "id": "Q04",
        "type": "paraphrase_kr",
        "question": "고유명사나 에러 코드 검색이 왜 의미 검색에서 잘 안 잡히나",
        "gold_terms": ["고유명사", "에러 코드", "숫자"],
        "expected_refusal": False,
    },
    {
        "id": "Q05",
        "type": "paraphrase_kr",
        "question": "사내 최신 문서를 반영하고 출처를 추적하는 파이프라인 구조",
        "gold_terms": ["색인", "질의", "rag"],
        "expected_refusal": False,
    },
    {
        "id": "Q06",
        "type": "cross_en",
        "question": "hybrid search combining keyword BM25 and vector scores",
        "gold_terms": ["하이브리드", "bm25", "rrf"],
        "expected_refusal": False,
    },
    {
        "id": "Q07",
        "type": "cross_en",
        "question": "chunking split size overlap tokens context preservation",
        "gold_terms": ["청킹", "청크", "500", "200"],
        "expected_refusal": False,
    },
    {
        "id": "Q08",
        "type": "cross_en",
        "question": "cosine similarity dense vector embedding model reindexing",
        "gold_terms": ["임베딩", "코사인"],
        "expected_refusal": False,
    },
    {
        "id": "Q09",
        "type": "unrelated",
        "question": "성수동 카페 영업시간은?",
        "gold_terms": [],
        "expected_refusal": True,
    },
    {
        "id": "Q10",
        "type": "unrelated",
        "question": "2026년 프로야구 한국시리즈 우승팀은?",
        "gold_terms": [],
        "expected_refusal": True,
    },
]


def _is_hit(hits: list[dict[str, Any]], gold_terms: list[str], slugs: dict[str, str]) -> bool:
    for h in hits[:3]:
        slug = slugs.get(h["wiki_page_id"], "")
        haystack = f"{slug} {h['section_title']} {h['content']}".lower()
        if any(term.lower() in haystack for term in gold_terms):
            return True
    return False


class Command(BaseCommand):
    help = "10문항 검색 평가(keyword · vector · hybrid Hit@3, 보류율, 지연시간)를 실행한다."

    def handle(self, *args, **options):
        slugs = {str(pk): slug for pk, slug in WikiPage.objects.values_list("id", "slug")}
        modes = ("keyword", "vector", "hybrid")
        summary: dict[str, dict[str, Any]] = {}

        for mode in modes:
            ans_hits = 0
            ans_gate = 0
            ans_total = 0
            refusal_ok = 0
            refusal_total = 0
            latencies: list[float] = []
            ans_kw_scores: list[float] = []
            ans_vec_scores: list[float] = []
            unrel_kw_scores: list[float] = []
            unrel_vec_scores: list[float] = []

            self.stdout.write(f"\n=== MODE: {mode} ===")
            for item in EVAL_SET:
                t0 = time.monotonic()
                try:
                    # 챗봇과 같은 가중치로 hybrid 회귀를 본다
                    weights = (
                        chatbot._rrf_weights(item["question"]) if mode == "hybrid" else (1.0, 1.0)
                    )
                    hits = contracts.search_wiki(
                        item["question"], top_k=3, mode=mode, rrf_weights=weights
                    )
                except ServiceUnavailable as exc:
                    self.stdout.write(self.style.WARNING(f"  [{mode}] skipped ({exc})"))
                    summary[mode] = {"skipped": True}
                    break
                ms = (time.monotonic() - t0) * 1000.0
                latencies.append(ms)
                gate = chatbot._passes_score_gate(hits)
                top = hits[0] if hits else None
                kw_s = top.get("keyword_score") if top else None
                vec_s = top.get("vector_score") if top else None

                if item["expected_refusal"]:
                    refusal_total += 1
                    ok = not gate
                    if ok:
                        refusal_ok += 1
                    if kw_s is not None:
                        unrel_kw_scores.append(kw_s)
                    if vec_s is not None:
                        unrel_vec_scores.append(vec_s)
                    status = f"refused={not gate}"
                else:
                    ans_total += 1
                    ok = _is_hit(hits, item["gold_terms"], slugs)
                    if ok:
                        ans_hits += 1
                    # 보류 관문이 전부 막아도 Refusal은 만점이므로 정답 문항의 관문 통과도 센다
                    ans_gate += gate
                    if kw_s is not None:
                        ans_kw_scores.append(kw_s)
                    if vec_s is not None:
                        ans_vec_scores.append(vec_s)
                    status = f"hit@3={ok}, gate={gate}"

                top_desc = (
                    f"{top['section_title']} (score={top['score']}, kw={kw_s}, vec={vec_s})"
                    if top
                    else "NONE"
                )
                self.stdout.write(
                    f"  {item['id']} [{item['type']:13s}] {status:22s}"
                    f" | {ms:5.1f}ms | top={top_desc}"
                )
            else:
                avg_ms = sum(latencies) / len(latencies) if latencies else 0.0
                summary[mode] = {
                    "skipped": False,
                    "hit3": f"{ans_hits}/{ans_total}",
                    "gate": f"{ans_gate}/{ans_total}",
                    "refusal": f"{refusal_ok}/{refusal_total}",
                    "avg_ms": round(avg_ms, 1),
                    "ans_kw": (round(min(ans_kw_scores), 3), round(max(ans_kw_scores), 3))
                    if ans_kw_scores
                    else None,
                    "ans_vec": (round(min(ans_vec_scores), 3), round(max(ans_vec_scores), 3))
                    if ans_vec_scores
                    else None,
                    "unrel_kw": round(max(unrel_kw_scores), 3) if unrel_kw_scores else None,
                    "unrel_vec": round(max(unrel_vec_scores), 3) if unrel_vec_scores else None,
                }

        self.stdout.write("\n=== SUMMARY ===")
        for mode, stats in summary.items():
            if stats.get("skipped"):
                self.stdout.write(f"  {mode:8s}: SKIPPED (no embedding key)")
            else:
                self.stdout.write(
                    f"  {mode:8s}: Hit@3={stats['hit3']} | Gate={stats['gate']}"
                    f" | Refusal={stats['refusal']}"
                    f" | avg={stats['avg_ms']}ms | ans_kw={stats['ans_kw']}"
                    f" | ans_vec={stats['ans_vec']}"
                    f" | unrel_max(kw={stats['unrel_kw']}, vec={stats['unrel_vec']})"
                )
