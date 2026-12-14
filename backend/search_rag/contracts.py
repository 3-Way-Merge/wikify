"""`wiki/`가 부르는 검색 공용 계약 (`docs/SPEC.md` §6.2, AGENTS.md §6).

규칙:
- `wiki/`는 Elasticsearch 클라이언트에 직접 접근하지 않고 이 모듈의 함수만 호출한다.
- `dags/`는 내부 HTTP 엔드포인트만 호출하므로 이 모듈을 import하지 않는다.
- ES나 Plan B(`pgvector`)로 바꿔도 두 함수의 시그니처와 반환 필드는 유지한다.

shortcut: 지금은 PostgreSQL에서 최신 위키 버전을 질의마다 읽어 섹션 단위 BM25를 직접 계산한다
(FR-18 DB Mock). 형태소 분석 대신 조사만 떼고, 임베딩이 없어 vector·hybrid도 keyword로 내려간다.
문서 수백 건을 넘거나 의미 검색이 필요해지면 T16(ES Nori + dense_vector)으로 이 두 함수 안만 바꾼다.
"""

import math
import re
from collections import Counter
from typing import Any, Literal

from django.db.models import F

RetrievalMode = Literal["keyword", "vector", "hybrid"]

K1, B = 1.2, 0.75
TITLE_WEIGHT = 2  # 페이지·소제목 제목 토큰을 본문보다 두 번 센다 (§6.2 선택 필드 page_title)
TOKEN = re.compile(r"[0-9a-z가-힣]+")
# 긴 것부터 떼야 "에서"가 "서"보다 먼저 맞는다
JOSA = sorted(
    (
        "은 는 이 가 을 를 의 에 에서 에게 와 과 로 으로 도 만 "
        "까지 부터 이다 이며 이고 란 이란 보다 처럼"
    ).split(),
    key=len,
    reverse=True,
)
WIKI_LINK = re.compile(r"\[\[[\w-]+\|([^\]]+)\]\]")


def tokenize(text: str) -> list[str]:
    """소문자 토큰과, 끝이 조사처럼 보이면 뗀 형태도 함께 낸다.

    '유사도'처럼 조사로 끝나는 듯한 명사도 원형이 남아야 '유사도로'와 맞는다.
    """
    tokens = []
    for token in TOKEN.findall(text.lower()):
        tokens.append(token)
        for josa in JOSA:
            if len(token) > len(josa) + 1 and token.endswith(josa):
                tokens.append(token[: -len(josa)])
                break
    return tokens


def _clean(text: str) -> str:
    """색인 텍스트 정리(§6.2): 출처 마커를 지우고 내부 링크는 표시제목만 남긴다."""
    from wiki.sentences import MARKER, mask_code

    # 코드 안의 [n]은 마커가 아니다(§8.1). 가린 글에서 찾은 자리만 원문에서 지운다
    for m in reversed(list(MARKER.finditer(mask_code(text)))):
        text = text[: m.start()] + text[m.end() :]
    return WIKI_LINK.sub(r"\1", text).strip()


def _sections(page, version, citations_by_sentence: dict) -> list[dict[str, Any]]:
    """최신 버전 본문을 H2/H3 소제목 단위로 자른다. 첫 소제목 앞 글은 페이지 제목 섹션이 된다."""
    from wiki.sentences import HEADING, MARKER, mask_code

    body = version.body_md
    cuts = [(0, page.title, 0)]
    for h in HEADING.finditer(mask_code(body)):
        if len(h.group(1)) in (2, 3):
            # 위치만 가린 글에서 찾고 제목은 원문 줄에서 읽는다(인라인 코드가 든 제목).
            # "##`x`"처럼 원문으로는 소제목이 아닌 줄은 가린 글의 제목을 쓴다
            title = (HEADING.match(body, h.start()) or h).group(2).strip()
            cuts.append((h.start(), title, h.end()))
    sections = []
    for i, (_, title, text_start) in enumerate(cuts):
        end = cuts[i + 1][0] if i + 1 < len(cuts) else len(body)
        raw = body[text_start:end]
        if i == 0:  # 본문 맨 위 H1 제목 줄은 섹션 글이 아니다
            raw = re.sub(r"^\s*#\s+[^\n]*\n?", "", raw)
        content = _clean(raw)
        if not content:
            continue
        markers = dict.fromkeys(int(n) for n in MARKER.findall(mask_code(raw)))
        sections.append(
            {
                "wiki_page_id": str(page.id),
                "version_id": str(version.id),
                "page_title": page.title,
                "section_title": title,
                "content": content,
                "citations": [c for n in markers for c in citations_by_sentence.get(f"s{n}", [])],
            }
        )
    return sections


def _all_sections() -> list[dict[str, Any]]:
    from wiki.models import WikiCitation, WikiPage, WikiVersion

    pages = {p.id: p for p in WikiPage.objects.all()}
    versions = list(WikiVersion.objects.filter(version_no=F("wiki_page__current_version_no")))
    citations: dict = {}
    rows = WikiCitation.objects.filter(wiki_version__in=versions).select_related(
        "source_chunk__source_version__document"
    )
    for c in rows.order_by("id"):
        version = c.source_chunk.source_version
        citations.setdefault((c.wiki_version_id, c.sentence_id), []).append(
            {
                "source_chunk_id": str(c.source_chunk_id),
                "quote_text": c.quote_text,
                "original_url": version.document.original_url,
                "collected_at": version.created_at.isoformat(),
            }
        )
    sections = []
    for v in versions:
        by_sentence = {sid: cs for (vid, sid), cs in citations.items() if vid == v.id}
        sections += _sections(pages[v.wiki_page_id], v, by_sentence)
    return sections


def search_wiki(
    query: str,
    top_k: int = 5,
    mode: RetrievalMode = "hybrid",
) -> list[dict[str, Any]]:
    """위키 소제목(H2/H3) 단위 검색. 점수 내림차순 최대 `top_k`건, 없으면 빈 리스트.

    반환 항목(§6.2 필드명): `wiki_page_id`, `version_id`, `section_title`, `content`, `score`,
    `citations`(`source_chunk_id`, `quote_text`, `original_url`, `collected_at`).
    임베딩이 없으므로 `vector`·`hybrid`도 keyword BM25로 계산한다. `score`는 BM25 점수다.
    §5는 임베딩이 없을 때 `vector`는 오류, `hybrid`는 경고 뒤 keyword라고 정한다(T16에서 맞춤).
    """
    terms = set(tokenize(query))
    sections = _all_sections()
    if not terms or not sections:
        return []
    docs = []
    for s in sections:
        title = tokenize(f"{s['page_title']} {s['section_title']}") * TITLE_WEIGHT
        docs.append(Counter(title + tokenize(s["content"])))
    avg_len = sum(sum(d.values()) for d in docs) / len(docs)
    df = {t: sum(1 for d in docs if t in d) for t in terms}
    scored = []
    for s, d in zip(sections, docs, strict=True):
        length = sum(d.values())
        score = 0.0
        for t in terms:
            if not d[t]:
                continue
            idf = math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * d[t] * (K1 + 1) / (d[t] + K1 * (1 - B + B * length / avg_len))
        if score > 0:
            item = {k: v for k, v in s.items() if k != "page_title"}
            scored.append({**item, "score": round(score, 4)})
    scored.sort(key=lambda x: -x["score"])
    return scored[:top_k]


def reindex_wiki_page(wiki_page_id: str) -> None:
    """최신 버전을 검색 색인에 반영한다. DB 검색은 질의마다 최신 버전을 읽으므로 할 일이 없다.

    호출 시점: 첫 컴파일 완료, Dreaming 자동 반영, Proposal 수락, 사용자 직접 편집 저장 직후.
    """
