# `search_rag/` — 위키 섹션 하이브리드 검색 · RAG 챗봇

`wiki/`는 `contracts.py`의 세 함수(`search_wiki`, `reindex_wiki_page`, `reset_index`)만 호출하며 SQLite 색인이나 Elasticsearch에 직접 의존하지 않습니다.

## 1. 구성 파일

| 파일 | 역할 |
| --- | --- |
| `contracts.py` | 검색 경계 (`SEARCH_BACKEND=sqlite`(기본) ↔ `elasticsearch` ↔ `db`) |
| `sqlite_index.py` | SQLite `search.sqlite3` FTS5 `unicode61` BM25(`-bm25`, 열 가중치 2/2/1) + float32 BLOB numpy 코사인 `(1+cos)/2`, `elasticsearch` 패키지를 불러오지 않음 |
| `es_client.py` | ES `wiki_sections` 인덱스 관리(Nori `wiki_nori` + 768차원 cosine `dense_vector`), 두 백엔드가 같이 쓰는 임베딩·Python-side RRF(`k=60`). ES 패키지는 쓸 때만 불러옴 |
| `chatbot.py` | 2단계 보류 관문(1차 모드별 점수 임계값 + 2차 LLM `insufficient`/인용 검증) 및 `POST /api/chat/` 처리. `history`가 있으면 검색 전 질의 재작성, 질의별 RRF 가중치, `insufficient`이면 인용 원문 청크로 1회 드릴다운(인용 재검증, 실패 시 보류) |
| `management/commands/eval_search.py` | 10문항(`keyword` · `vector` · `hybrid`) Hit@3 · 보류 정확도 · 평균 지연 실측 커맨드 |
| `management/commands/eval_rag.py` | ADR 0007 실험 커맨드. `seeds/eval/` 평가 세트로 기준선 → `+aliases/RRF` → `+history` → `+drilldown` 단계와 Gold·Bronze 비교를 실제 LLM으로 채점(문자열 대조) |

## 2. 검색 모드별 점수·보류 규칙

- **`keyword`**: SQLite는 FTS5 `unicode61` BM25(`RAG_SCORE_THRESHOLD_KEYWORD=0.73`), ES는 Nori 형태소 분석 multi_match(`3.5`). 두 척도가 달라 백엔드를 바꾸면 임계값도 바꿉니다. 필드 가중치는 둘 다 `page_title^2`, `section_title^2`, `content`.
- **`vector`**: contextual 임베딩(`title: {page} > {section} | text: {content}`) cosine `(1+cos)/2`. SQLite numpy 전수 계산과 ES kNN의 점수 차이는 최대 `0.0028`이라 같은 임계값을 씁니다(`RAG_SCORE_THRESHOLD_VECTOR=0.77`, 로컬 Qwen3는 `0.735`).
- **`hybrid`**: BM25와 kNN 풀을 각각 조회해 Python RRF(`k=60`)로 결합. RRF 순위 점수는 임계값으로 쓰지 않고 raw `vector_score` / 강한 `keyword_score`로 1차 보류를 판정하며, 임베딩 키가 없으면 자동으로 `keyword`로 폴백.

## 3. 실행 · 평가 · 테스트

```bash
cd backend
.venv/bin/python manage.py reindex_wiki        # 기본 DB=sqlite, SEARCH_BACKEND=sqlite
.venv/bin/python manage.py eval_search         # Hit@3 · Gate(정답 관문 통과) · Refusal · 지연
DB=postgres SEARCH_BACKEND=elasticsearch RAG_SCORE_THRESHOLD_KEYWORD=3.5 .venv/bin/python manage.py eval_search  # 비교용(Docker)
DB=sqlite SQLITE_PATH=/tmp/wikify-eval/g.sqlite3 SEARCH_BACKEND=sqlite .venv/bin/python manage.py eval_rag --out /tmp/wikify-eval/rag.json  # gold.json을 넣은 DB(seeds/README.md), 실제 LLM 호출(--max-llm-calls 기본 400)
SEARCH_BACKEND=db .venv/bin/pytest search_rag -q
```

임베딩 모델이나 `EMBEDDING_DIM`을 바꾸면 `reindex_wiki`를 실행합니다. 그 전까지 색인 `_meta`(SQLite는 `meta` 테이블)가 달라 검색이 503으로 끝납니다. 3조합 비교와 토크나이저 선택 근거는 `docs/adr/0006-sqlite-standalone-migration.md`에 있습니다.
