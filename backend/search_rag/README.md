# `search_rag/` — 위키 섹션 ES 하이브리드 검색 · RAG 챗봇

`wiki/`는 `contracts.py`의 세 함수(`search_wiki`, `reindex_wiki_page`, `reset_index`)만 호출하며 Elasticsearch에 직접 의존하지 않습니다.

## 1. 구성 파일

| 파일 | 역할 |
| --- | --- |
| `contracts.py` | 검색 경계 (`SEARCH_BACKEND=elasticsearch` ↔ `db`, 추후 SQLite3 FTS5+BLOB 또는 `pgvector` 교체 지점) |
| `es_client.py` | ES `wiki_sections` 인덱스 관리(Nori `wiki_nori` + 768차원 cosine `dense_vector`), 임베딩, Python-side RRF(`k=60`) |
| `chatbot.py` | 2단계 보류 관문(1차 모드별 점수 임계값 + 2차 LLM `insufficient`/인용 검증) 및 `POST /api/chat/` 처리 |
| `management/commands/eval_search.py` | 10문항(`keyword` · `vector` · `hybrid`) Hit@3 · 보류 정확도 · 평균 지연 실측 커맨드 |

## 2. 검색 모드별 점수·보류 규칙

- **`keyword`**: Nori 형태소 분석 + `page_title^2`, `section_title^2`, `content` multi_match (`RAG_SCORE_THRESHOLD_KEYWORD=3.5`로 1차 보류).
- **`vector`**: contextual 임베딩(`title: {page} > {section} | text: {content}`) ES cosine `(1+cos)/2` kNN (`RAG_SCORE_THRESHOLD_VECTOR=0.77`).
- **`hybrid`**: BM25와 kNN 풀을 각각 조회해 Python RRF(`k=60`)로 결합. RRF 순위 점수는 임계값으로 쓰지 않고 raw `vector_score` / 강한 `keyword_score`로 1차 보류를 판정하며, 임베딩 키가 없으면 자동으로 `keyword`로 폴백.

## 3. 실행 · 평가 · 테스트

```bash
cd backend
POSTGRES_HOST=localhost .venv/bin/python manage.py reindex_wiki
POSTGRES_HOST=localhost SEARCH_BACKEND=elasticsearch .venv/bin/python manage.py eval_search
POSTGRES_HOST=localhost SEARCH_BACKEND=db .venv/bin/pytest search_rag -q
```

임베딩 모델이나 `EMBEDDING_DIM`을 바꾸면 `reindex_wiki`를 실행합니다. 그 전까지 색인 `_meta`가 달라 검색이 503으로 끝납니다.
