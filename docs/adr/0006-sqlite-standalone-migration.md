# ADR 0006: 데스크톱 기본 저장소·검색을 SQLite(WAL) + FTS5 + numpy로 바꾼다

- **상태**: accepted (2026-12-18 선기준 확정 → 같은 날 실측 후 채택)
- **관련 문서**: `docs/PLAN.md` §4 M6, `docs/VERIFICATION_REPORT.md` §3.3, `docs/adr/0001-wiki-retrieval-design.md`, `docs/adr/0004-local-first-execution.md`
- **코드**: `backend/config/settings.py`, `backend/wiki/locks.py`, `backend/wiki/services.py`, `backend/search_rag/contracts.py`, `backend/search_rag/sqlite_index.py`, `src-tauri/src/main.rs`

---

## 1. 배경

`v0.1.0` 데스크톱 앱은 실행할 때마다 Docker로 PostgreSQL 16과 Elasticsearch 8.15.3(Nori)을 띄운다. 사용자는 Docker Desktop을 먼저 설치하고 켜 두어야 하며, ES JVM이 상주 메모리를 차지한다. M6는 Docker 의존성을 없애되 검색 품질, 근거 부족 보류(AGENTS.md §6.6), 불변 이력과 `409` 동시 편집 보호(§6.2·§6.5)를 그대로 지키는 것이 목표다.

이 문서는 **실험 전에 채택/기각 기준을 먼저 고정**했다(PLAN.md §4 공통 완료 원칙, 커밋 `dc11cf3`). §2~§7은 그때의 기준이고, 실측 결과와 결정은 §8~§9에 덧붙였다.

## 2. 비교 대상과 실험 조건

| 조합 | SoT | 검색 | 임베딩 |
| --- | --- | --- | --- |
| ① `PG+ES(GMS)` | PostgreSQL 16 (Docker) | ES Nori BM25 + `dense_vector` kNN + Python RRF `k=60` | GMS `gemini-embedding-2` 768d |
| ② `PG+ES(Qwen3)` | PostgreSQL 16 (Docker) | 위와 같음 | `Qwen3-Embedding-0.6B` ONNX INT8 768d |
| ③ `SQLite(FTS5+numpy, Qwen3)` | SQLite 3 (WAL, `BEGIN IMMEDIATE`) | FTS5 BM25(`-bm25`) + float32 BLOB numpy 코사인 `(1+cos)/2` + 같은 RRF | `Qwen3-Embedding-0.6B` |

- **데이터**: 세 조합 모두 같은 데모 시드(`loaddata demo`)를 넣고 `reindex_wiki` → `eval_search` 10문항(`Q01~Q08` 정답, `Q09~Q10` 무관)을 3회 실행한다.
- **격리**: 기존 개발 DB·색인은 건드리지 않는다. PG는 별도 DB `wikify_m6_eval`, ES는 `wiki_sections_m6_gms`·`wiki_sections_m6_qwen3`, SQLite는 새 파일을 쓰고 실험 후 지운다.

## 3. 채택 기준 (③을 데스크톱 기본값으로 채택하려면 모두 충족)

1. **품질 (기본 모드 `hybrid`)**: Hit@3가 ②와 같고, Refusal `2/2`, 정답 8문항의 1차 관문 통과 수가 `7/8` 이상이면서 ②보다 1건 넘게 적지 않다. 보류 관문이 모두 막아도 Refusal은 `2/2`가 되므로 관문 통과 수를 따로 본다. `keyword`·`vector` 단독 모드는 Hit@3 하락 1건 이하(기록용).
2. **2글자 토큰**: `keyword` 모드에서 `"검색"`과 `"AI"`가 각각 1건 이상 나온다(`trigram` 단독은 0건).
3. **벡터 점수 동등성**: 10문항 모두 1위 `vector_score`가 ②와 `±0.005` 이내이고, `0.735` 기준으로 정답 `Q07`과 무관 질의 `"파이썬 딕셔너리 정렬 방법"`이 ②와 같은 쪽(통과/보류)에 남는다. 못 맞추면 ③ 전용 벡터 임계값을 §4 절차로 정한다.
4. **지연**: `hybrid` 평균 검색 지연이 ② + `20ms` 이하(프로세스 첫 질의 포함·제외 모두 기록).
5. **운영**: Docker Desktop을 끄고 PATH에서 `docker`를 뺀 상태에서 실번들이 기동 → 오프라인 검색(로컬 임베딩 모델 다운로드 이후) → 온라인 LLM 답변 생성까지 통과. 콜드 부팅이 ② 이하, 유휴 RAM 합계가 ②의 50% 이하, 설치 의존성에 Docker가 없다.
6. **무결성**: SQLite 기본 `pytest -q` 전부 통과 + CI PG 매트릭스 통과. 병렬 경합 테스트(동시 저장 2건 → `200` 1건·`409` 1건, 같은 입력 동시 Job 시작 → Job 1건)를 20회 반복해 실패 0회, `database is locked` 0건.

**기각 기준 (하나라도 해당하면 ③ 기각, `PG+ES` 유지)**: `hybrid` Hit@3 또는 Refusal 하락, 2글자 토큰 0건, 경합 테스트 1회라도 실패, 번들 sidecar에서 FTS5 가상 테이블 생성 실패.

## 4. 임계값 보정 절차 (실행 전 고정)

- **키워드(`RAG_SCORE_THRESHOLD_KEYWORD`, FTS5 `-bm25`)**: FTS5 BM25는 IDF 하한과 토큰화가 ES Nori와 달라 점수 척도가 다르다(데모 2문서 실측 `2.1e-06`). 보정 질의는 10문항 + §3.1의 평가 외 4문항(`"오늘 서울 날씨는?"`, `"파이썬 딕셔너리 정렬 방법"`, `"벡터 검색과 키워드 검색의 장단점"`, `"embedding vector dimensionality cosine"`)이다. 무관 질의 최대와 정답 최소의 중간값을 쓰고, 두 분포가 겹치면 보류를 우선해 무관 최대 바로 위로 잡는다. `hybrid`의 강한 BM25 규칙(`× 1.5`)은 이 값에서 따라 나오므로 따로 정하지 않는다.
- **벡터**: §3 기준 3을 만족하면 `0.735`(local)·`0.77`(api)을 유지한다.
- **한계**: 평가 문항으로 보정하는 표본 내 보정이며 새 질문에 대한 일반화는 검증하지 않는다.

## 5. FTS5 토크나이저 비교 (③ 내부, 실험 전 고정)

- **후보**: (A) `trigram`, (B) 원문 그대로 `unicode61`, (C) 기존 `contracts.tokenize()`(조사 분리)로 색인·질의를 모두 전처리한 뒤 `unicode61`.
- **선택 규칙**: 기준 2를 통과한 후보 중 `keyword` Hit@3가 가장 높은 것, 같으면 코드가 짧은 것. 채택안만 커밋하고 나머지는 실험 스크립트로 측정한다.
- **열 가중치**: ES `page_title^2`, `section_title^2`, `content`에 맞춰 `bm25()` 가중치 2/2/1.

## 6. 측정 방법

- **콜드 부팅**: 빌드된 sidecar로 `migrate` + `runserver` → `/api/health/` `200`까지. ①·②는 컨테이너를 멈춘 상태에서 `docker compose up -d --wait`를 포함한다(Docker Desktop 자체 기동 시간은 제외). 3회 중앙값.
- **유휴 RAM**: 기동 + `hybrid` 질의 1회(모델 로드) 뒤 30초 대기, sidecar RSS + `docker stats` PG·ES 메모리 합계(Docker VM 자체 오버헤드는 제외).
- **설치 의존성**: 실행에 필요한 외부 런타임 목록과 번들 크기.

## 7. 범위 밖 (실증 없이 만들지 않음)

- `sqlite-vec` 등 C 확장·ANN 색인: numpy 전수 코사인으로 충분한 규모에서 시작한다.
- 별도 프로세스 락: sidecar는 프로세스 하나이고 SQLite 쓰기 잠금은 파일 단위라 다중 프로세스에도 걸린다. 사전 실측에서 `IMMEDIATE`만으로 같은 입력 동시 Job이 1건으로 직렬화됐다.
- `v0.1.0` 사용자의 Docker PG 데이터 자동 이전: 트레이드오프로 기록하고 `dumpdata`/`loaddata` 안내만 둔다.

---

## 8. 실측 결과와 결정 (2026-12-18)

수치와 측정 조건은 `docs/VERIFICATION_REPORT.md` §9에 있다.

| 기준 | ② `PG+ES(Qwen3)` | ③ `SQLite(FTS5+numpy, Qwen3)` | 판정 |
| --- | --- | --- | --- |
| 1. `hybrid` Hit@3 / Gate / Refusal | `8/8` / `7/8` / `2/2` | `8/8` / `7/8` / `2/2` | 충족 |
| 2. 2글자 토큰 `"검색"` · `"AI"` | (Nori) | `3`건 · `1`건 (`trigram`은 0 · 0) | 충족 |
| 3. 1위 벡터 점수 차이 | 기준 | 최대 `0.0028`, `0.735` 양쪽 판정 같음 | 충족 |
| 4. `hybrid` 평균 지연 (3회) | `62~116 ms` | `48~67 ms` | 충족 |
| 5. 콜드 부팅 / 유휴 RAM / Docker | `14.6 s` / `~1,701 MiB` / 필요 | `3.9 s` / `~701 MiB` (41%) / 불필요 | 충족 |
| 6. 테스트 / 경합 20회 | 전체 통과 | SQLite·PG 각 `490 passed`, 20/20, `database is locked` 0건 | 충족 |

참고로 ① `PG+ES(GMS)`는 `hybrid` Gate `8/8`로 가장 높지만 평균 `615~651 ms`이고 질의마다 외부 임베딩 API를 부른다. 오프라인 검색이 목표라 비교 기준선으로만 둔다.

**결정**: 기각 기준에 해당하는 항목이 없어 ③을 채택한다. 데스크톱 기본값은 `DB=sqlite`, `SEARCH_BACKEND=sqlite`, `RAG_SCORE_THRESHOLD_KEYWORD=0.73`이다. `DB=postgres`와 `SEARCH_BACKEND=elasticsearch`는 비교·개발용으로 남기고 CI는 두 DB를 모두 돌린다.

- **잠금**: SQLite는 `select_for_update()`를 무시한다. 그래서 `transaction_mode="IMMEDIATE"`로 트랜잭션 시작에 DB 쓰기 잠금을 잡아 `409` 동시 편집 보호와 Job 중복 방지를 대신했고, `advisory_xact_lock`은 SQLite에서 할 일이 없다. 잠금을 빼면 동시 저장 테스트가 `[200, 500]`으로 깨지는 것을 확인했다.
- **토크나이저**: (B) `unicode61` 원문을 채택했다. (C) 조사 분리와 10문항 결과가 같아 사전 규칙(같으면 짧은 코드)을 따랐다.
- **임계값**: 벡터는 ES와 같은 `(1+cos)/2` 척도라 `0.735`(local) · `0.77`(api)를 유지한다. 키워드는 FTS5 척도로 사전 절차에 따라 `0.73`을 새로 정했다.

## 9. 트레이드오프

- **조사 처리**: `unicode61`은 `"검색은"`과 `"검색"`을 다른 단어로 본다. `keyword` 단독 모드에서 조사가 붙은 질의를 놓칠 수 있고, 기본 `hybrid`에서는 벡터가 보완한다. 실제 질의에서 누락이 보이면 (C) 전처리로 바꾼다(M7 독립 질문 세트에서 재평가).
- **FTS5 IDF 바닥값**: 섹션 절반 이상에 나오는 단어는 키워드 점수가 0에 가깝다. 흔한 단어만으로 된 질의가 1차 관문을 넘지 못하는 보수적인 방향이고, 문서가 아주 적은 초기에는 키워드 점수가 전반적으로 낮다.
- **임계값 여유**: 키워드 `0.73`은 정답 최소 `1.47`과 무관 0건 사이, 벡터 `0.735`는 무관 질의 최대(딕셔너리 `0.723`)보다 `0.012` 높을 뿐이고, 정답 `Q07`(`0.729`)은 그 아래라 이 데모에서 보류된다(②도 같다). 둘 다 14문항 표본 안에서 정한 값이다.
- **벡터 전수 계산**: 질의마다 모든 벡터를 읽어 numpy 내적을 계산한다. 14섹션에서 검색 40 ms(대부분 임베딩)이고, 섹션 수만 개에서 지연이 커지면 행렬 캐시나 ANN 색인을 검토한다.
- **기존 데이터**: `v0.1.0`의 Docker PostgreSQL 데이터는 자동으로 옮기지 않는다. 필요하면 `DB=postgres`로 `dumpdata`한 뒤 `DB=sqlite`로 `loaddata`하고 `reindex_wiki`를 실행한다(이 이전 절차는 실행해 보지 않았다).
- **Docker 경로 유지 비용**: `infra/`, ES 이미지 배포, PG CI 매트릭스는 비교 실험 재현을 위해 남긴다.
