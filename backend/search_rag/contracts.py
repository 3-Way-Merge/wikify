"""`wiki/`가 부르는 검색 공용 계약 (`docs/SPEC.md` §6.2, AGENTS.md §6).

규칙:
- `wiki/`는 Elasticsearch 클라이언트에 직접 접근하지 않고 이 모듈의 함수만 호출한다.
- ES, `pgvector`, SQLite3 FTS5 등으로 바꿔도 세 함수의 시그니처와 핵심 반환 필드는 유지한다.
- `SEARCH_BACKEND=sqlite`(기본): FTS5 BM25 + float32 BLOB numpy 코사인 + RRF (`sqlite_index.py`).
- `SEARCH_BACKEND=elasticsearch`(비교·개발용): Nori BM25 + dense_vector kNN + RRF 하이브리드.
- `SEARCH_BACKEND=db`: 단위 테스트용 SoT 메모리 BM25 폴백.
"""

import math
import re
from collections import Counter
from typing import Any, Literal

from django.conf import settings
from django.db.models import F

from config.exceptions import ServiceUnavailable

RetrievalMode = Literal["keyword", "vector", "hybrid"]

K1, B = 1.2, 0.75
TITLE_WEIGHT = 2
TOKEN = re.compile(r"[0-9a-z가-힣]+")
# 긴 것부터 떼야 "에서"가 "서"보다 먼저 맞는다
JOSA = sorted(
    [
        "은",
        "는",
        "이",
        "가",
        "을",
        "를",
        "의",
        "에",
        "에서",
        "에게",
        "와",
        "과",
        "로",
        "으로",
        "도",
        "만",
        "까지",
        "부터",
        "이다",
        "이며",
        "이고",
        "란",
        "이란",
        "보다",
        "처럼",
    ],
    key=len,
    reverse=True,
)
WIKI_LINK = re.compile(r"\[\[[\w-]+\|([^\]]+)\]\]")


def tokenize(text: str) -> list[str]:
    """소문자 토큰과, 끝이 조사처럼 보이면 뗀 형태도 함께 낸다."""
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
            title = (HEADING.match(body, h.start()) or h).group(2).strip()
            cuts.append((h.start(), title, h.end()))
    sections = []
    for i, (_, title, text_start) in enumerate(cuts):
        end = cuts[i + 1][0] if i + 1 < len(cuts) else len(body)
        raw = body[text_start:end]
        if i == 0:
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
                "aliases": version.metadata_json.get("aliases", []),
                "section_title": title,
                "content": content,
                "citations": [c for n in markers for c in citations_by_sentence.get(f"s{n}", [])],
            }
        )
    return sections


def _citations_map(versions: list) -> dict[tuple, list[dict[str, Any]]]:
    from wiki.models import WikiCitation

    citations: dict[tuple, list[dict[str, Any]]] = {}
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
    return citations


def _all_sections() -> list[dict[str, Any]]:
    from wiki.models import WikiPage, WikiVersion

    pages = {p.id: p for p in WikiPage.objects.all()}
    versions = list(WikiVersion.objects.filter(version_no=F("wiki_page__current_version_no")))
    citations = _citations_map(versions)
    sections = []
    for v in versions:
        by_sentence = {sid: cs for (vid, sid), cs in citations.items() if vid == v.id}
        sections += _sections(pages[v.wiki_page_id], v, by_sentence)
    return sections


def _page_sections(wiki_page_id: str) -> list[dict[str, Any]]:
    from wiki.models import WikiPage
    from wiki.versions import current_version

    page = WikiPage.objects.filter(pk=wiki_page_id).first()
    if page is None:
        return []
    version = current_version(page)
    if version is None:
        return []
    citations = _citations_map([version])
    by_sentence = {sid: cs for (vid, sid), cs in citations.items() if vid == version.id}
    return _sections(page, version, by_sentence)


def _db_search(query: str, top_k: int) -> list[dict[str, Any]]:
    terms = set(tokenize(query))
    sections = _all_sections()
    if not terms or not sections or top_k <= 0:
        return []
    docs = []
    for s in sections:
        title = (
            tokenize(" ".join([s["page_title"], *s["aliases"], s["section_title"]])) * TITLE_WEIGHT
        )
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
            item = {k: v for k, v in s.items() if k not in ("page_title", "aliases")}
            scored.append({**item, "score": round(score, 4)})
    scored.sort(key=lambda x: -x["score"])
    return scored[:top_k]


def search_wiki(
    query: str,
    top_k: int = 5,
    mode: RetrievalMode = "hybrid",
    rrf_weights: tuple[float, float] = (1.0, 1.0),
) -> list[dict[str, Any]]:
    """위키 소제목(H2/H3) 단위 검색. 점수 내림차순 최대 `top_k`건, 없으면 빈 리스트.

    `rrf_weights`는 `(키워드, 벡터)` 가중치로 `hybrid`의 RRF 결합에만 쓰인다.
    """
    if settings.SEARCH_BACKEND == "db":
        return _db_search(query, top_k)
    from search_rag import es_client, sqlite_index

    backend = sqlite_index if settings.SEARCH_BACKEND == "sqlite" else es_client
    try:
        return backend.search_sections(query, top_k=top_k, mode=mode, rrf_weights=rrf_weights)
    except ServiceUnavailable:
        raise
    except Exception as exc:
        raise ServiceUnavailable() from exc


def reindex_wiki_page(wiki_page_id: str) -> None:
    """저장·수락·롤백·Dreaming 커밋 뒤 해당 위키 문서를 검색 색인에 다시 반영한다."""
    if settings.SEARCH_BACKEND == "db":
        return
    from search_rag import es_client, sqlite_index

    backend = sqlite_index if settings.SEARCH_BACKEND == "sqlite" else es_client
    backend.index_sections(str(wiki_page_id), _page_sections(str(wiki_page_id)))


def reset_index() -> None:
    """검색 색인을 비우고 현재 임베딩 설정으로 새로 만든다(`reindex_wiki` 첫 단계)."""
    if settings.SEARCH_BACKEND == "db":
        return
    from search_rag import es_client, sqlite_index

    (sqlite_index if settings.SEARCH_BACKEND == "sqlite" else es_client).reset_index()
