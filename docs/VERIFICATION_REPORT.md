# 검증 결과 보고서 (`docs/VERIFICATION_REPORT.md`)

단순화 리팩토링(Option C: PostgreSQL 16 SoT + Elasticsearch 8.15.3 Nori/768차원 `dense_vector`) 적용 후, 브랜치 `refactor/T15-compaction-and-slim-mvp`에서 **2026-12-15** 직접 실행·관찰한 검증 결과입니다.

---

## 1. 검증 환경

- **컨테이너 ([`infra/docker-compose.yml`](../infra/docker-compose.yml))**: `llm-wiki-postgres` (PostgreSQL 16, `5432`) + `llm-wiki-es` (Elasticsearch 8.15.3 + `analysis-nori 8.15.3`, `9200`) 2개 컨테이너 기동 (`healthy`).
- **데이터**: 데모 시드 위키 **5개 문서 · 14개 섹션** (`loaddata demo` → `manage.py reindex_wiki`).
- **모델 및 스위칭**:
  - `SEARCH_BACKEND=elasticsearch`, `USE_MOCK_LLM=false`
  - 답변 LLM: `gpt-6-sol`, 경량 LLM: `gpt-6-luna`, 임베딩: `gemini-embedding-2` (`EMBEDDING_DIM=768`, SSAFY GMS 경유)
  - 1차 보류 임계값: `RAG_SCORE_THRESHOLD_KEYWORD=3.5`, `RAG_SCORE_THRESHOLD_VECTOR=0.77`

---

## 2. 자동화 품질 게이트 요약

| 항목 | 실행 명령 / 조건 | 검증 결과 |
| --- | --- | --- |
| **백엔드 린트·포맷** | `cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .` | **`All checks passed!`** (`119 files already formatted`) |
| **프론트엔드 린트·빌드** | `cd frontend && npm run lint && npm run build` | `eslint` **0오류**, Vite `1,867`모듈 **`1.77s`** 빌드 |
| **Django 시스템·마이그레이션** | `manage.py check`, `makemigrations --check --dry-run` | `System check identified no issues (0 silenced)`, `No changes detected` (`wiki.0008` 적용) |
| **백엔드 전체 테스트** | `POSTGRES_HOST=localhost USE_MOCK_LLM=true SEARCH_BACKEND=db .venv/bin/pytest -o addopts="" --tb=short` | **`442 passed in 30.27s`** (실패 0, 스킵 0) |
| **ES 768차원 재색인** | `POSTGRES_HOST=localhost .venv/bin/python manage.py reindex_wiki` | **`재색인 5건, 실패 0건`**, ES `wiki_sections` **`14`문서** (`embedding` 길이 `768`) 확인 |
| **문서 링크 검사** | 저장소 문서 대상 깨진 참조 및 `file:///Users/` 검사 | 깨진 참조 **0건**, 로컬 절대 경로 링크 **0건** |

---

## 3. ES 10문항 검색 평가 (`python manage.py eval_search`)

### 3.1 임계값 보정 기록 (실측 기반)

1. **키워드 보류 임계값 (`RAG_SCORE_THRESHOLD_KEYWORD`: `1.0 → 3.5`)**
   - `1.0` 기준에서 무관 질문 `Q10` (`"2026년 프로야구 한국시리즈 우승팀은?"`)의 `"한국"` 형태소가 본문 `"한국어 문서..."`에 걸려 `2.2739`점으로 통과했습니다(`Refusal 1/2`).
   - 정답 질의 점수 분포(`6.34 ~ 17.811`)와 노이즈 점수(`2.2739`) 사이인 **`3.5`**로 상향해 `Refusal 2/2`를 확보했습니다.
2. **벡터 보류 임계값 (`RAG_SCORE_THRESHOLD_VECTOR`: `0.55 → 0.77`)**
   - Elasticsearch `dense_vector(similarity: cosine)`은 원시 코사인 `[-1, 1]`이 아니라 `(1 + cos) / 2` (`[0, 1]`) 점수를 반환합니다. 원시 코사인 기준 `0.55`를 그대로 두자 무관 질문(`Q09=0.7152`, `Q10=0.7237`)이 모두 통과해 `Refusal 0/2`가 발생했습니다.
   - 평가 세트 외 4개 추가 질의를 포함해 분리 분포를 확인했습니다:
     - 무관 질의 (평가 외 2건): `"오늘 서울 날씨는?"` **`0.7269`**, `"파이썬 딕셔너리 정렬 방법"` **`0.736`** (전체 무관 최대 `0.736`)
     - 정답 질의 (평가 외 2건): `"벡터 검색과 키워드 검색의 장단점"` **`0.8375`**, `"embedding vector dimensionality cosine"` **`0.8381`** (전체 정답 범위 `0.8062 ~ 0.8766`)
   - 무관 최대(`0.736`)와 정답 최소(`0.8062`)의 중간값이자 원시 코사인 `0.55`의 ES 환산값(`0.775`)에 맞춰 **`0.77`**을 채택한 결과 `vector`·`hybrid` 모두 `Refusal 2/2`를 달성했습니다.

### 3.2 최종 3모드 비교 (`eval_search`)

| 검색 모드 | Hit@3 (`Q01~Q08`) | 한국어 (`Q01~Q05`) | 한영 교차 (`Q06~Q08`) | 보류 정확도 (`Q09~Q10`) | 점수 분포 (정답 / 무관 최대) | 평균 지연 (최종 실행) |
| --- | --- | --- | --- | --- | --- | --- |
| `keyword` (ES Nori BM25) | **6 / 8** | 5 / 5 | 1 / 3 (`Q07`·`Q08` `NONE`) | **2 / 2** | `kw 6.34~17.811` / `2.274` | `22.6 ms` |
| `vector` (`gemini-embedding-2` 768d kNN) | **8 / 8** | 5 / 5 | **3 / 3** (`Q07=0.8472`, `Q08=0.8491`) | **2 / 2** | `vec 0.806~0.877` / `0.724` | `953.1 ms` |
| `hybrid` (Nori + kNN RRF `k=60`) | **8 / 8** | 5 / 5 | **3 / 3** | **2 / 2** | `kw 5.551~17.811`, `vec 0.806~0.877` / `kw=2.274, vec=0.724` | `849.7 ms` |

- `hybrid` 1차 보류 관문([`chatbot.py`](../backend/search_rag/chatbot.py))은 항상 `0.016~0.033` 범위인 RRF 순위 점수가 아니라 각 hit에 함께 실은 raw `vector_score`·`keyword_score`로 판정합니다.

---

## 4. 실제 RAG 챗봇 E2E 검증 (`POST /api/chat/`, `gpt-6-sol` + ES)

`USE_MOCK_LLM=false`, `SEARCH_BACKEND=elasticsearch` 환경에서 6개 시나리오를 실제 API 직렬화 경로(`APIClient` + `ChatLog`)로 호출했습니다.

| 구분 | 질의 | 모드 | HTTP / 지연 | 결과 및 판정 경로 |
| --- | --- | --- | --- | --- |
| 한국어 정답 | `"청킹 권장 크기와 겹침 크기는 얼마인가요?"` | `hybrid` | `200` / `4,600 ms` | `"권장 청크 크기는 약 500토큰이며, 앞뒤 청크는 약 50토큰 겹치게 합니다.[1]"` (`권장 설정` 섹션 · 원문 청크 인용 1건) |
| 한영 교차 `Q07` | `"chunking split size overlap tokens context preservation"` | `keyword` | `200` / `16 ms` | `"현재 위키에서 근거를 찾지 못했습니다."` (`citations=[]`, 키워드 0건 보류) |
| 한영 교차 `Q07` | `"chunking split size overlap tokens context preservation"` | `hybrid` | `200` / `4,205 ms` | **768d 벡터로 한국어 섹션 회수** → `"RAG에서 문서를 청킹할 때는 청크 크기를 약 500토큰으로 하고, 인접한 청크를 약 50토큰씩 겹치게 두는 것이 권장된다.[1] ...[1]"` (인용 1건) |
| 무관 질문 1 | `"성수동 카페 영업시간은?"` | `hybrid` | `200` / `792 ms` | **1차 임계값 관문 보류** (LLM 미호출) → `"현재 위키에서 근거를 찾지 못했습니다."` |
| 무관 질문 2 | `"2026년 프로야구 한국시리즈 우승팀은?"` | `hybrid` | `200` / `932 ms` | **1차 임계값 관문 보류** (LLM 미호출) → `"현재 위키에서 근거를 찾지 못했습니다."` |
| 도메인 내 무근거 | `"BM25 알고리즘을 만든 1994년 논문 저자의 대학 연구실 주소는?"` | `hybrid` | `200` / `3,215 ms` | 1차 검색 통과 후 **2차 `gpt-6-sol` `insufficient=true` 판정** → 환각 없이 보류 |

- **로그 적재 확인 (`GET /api/chat/logs/`)**: HTTP `200`, `count=6`, 최신순 적재 확인 완료.

---

## 5. 미검증 및 후속 검증 범위

1. **실제 GMS 키(`USE_MOCK_LLM=false`) 기반 쓰기 파이프라인 E2E**: 원문 업로드 → LLM Compile(출처 4단 검증 및 1회 수리율) → Dreaming 자동 반영/`Proposal` 분기 → Compaction Diff 승인 흐름의 실측.
2. **Phase 2 관심 토픽 자동 수집**: arXiv/RSS 수집기 + `light=True` 신규성 필터 및 수집 실행 엔드포인트 연동 검증.
3. **원문 청크 RAG 대비 정량 비교(선택 확장)**: 동일 질의 세트 기준 컴파일된 Gold 위키 색인 vs 원문 Bronze 청크 직접 색인의 노이즈 혼입률·상충 응답률·토큰 소모 비교.
