# Wikify — 출처 검증 LLM 위키 · Dreaming · 하이브리드 RAG

흩어진 개인 노트(Notion·로컬 Markdown·URL·PDF)를 **불변 원문 버전(Bronze)**으로 적재한 뒤, LLM이 스키마에 맞춰 **문장 단위 원문 출처가 코드로 검증된 개념별 위키(Gold)**로 컴파일하고, 새 원문 유입 시 **증분 갱신·문서 재구성(Dreaming & Compaction)**을 거쳐 **SQLite FTS5 + numpy 코사인 하이브리드 RAG**(비교용 Elasticsearch Nori + `dense_vector`)로 답하는 로컬 단독 실행 AI·데이터 파이프라인입니다.

> **한 줄 차별점**: LLM 요약의 비결정성을 **코드 기반 출처 검증(`citations.py`) + 결정론적 `Proposal` 격리(`services.py`) + 타입 안전 후보 스키마(`proposals.py`)**로 통제하고, 패치 누적 시 연결 원문 청크 기반 **Compaction Diff 승인**으로 문서 일관성을 복원합니다.

---

## 1. 아키텍처 및 데이터 흐름 (Bronze → Gold)

로컬 PC에서 Django/DRF + Vue 3를 직접 실행하고, 기본 저장소는 Docker 없이 **SQLite 파일 2개**(SoT `wikify.sqlite3` + 파생 검색 색인 `search.sqlite3`)입니다. **PostgreSQL 16 + Elasticsearch 8.15.3 with Nori**(Docker)는 비교·개발용 스위치(`DB=postgres`, `SEARCH_BACKEND=elasticsearch`)로 남겼습니다([ADR 0006](docs/adr/0006-sqlite-standalone-migration.md)). Airflow 3컨테이너와 서버 전용 배포 설정은 로컬 단독 구조에 맞지 않아 제거했습니다.

```mermaid
flowchart LR
    S["원문 입력 (Notion / URL / PDF / 로컬 .md)"] --> PG_RAW["SQLite(WAL) · Bronze<br/>source_document / version / chunk (불변)"]
    PG_RAW --> COMPILE["1. LLM Compile<br/>스키마 기반 위키 생성 + 4단 출처 코드 검증"]
    PG_RAW --> DREAM["2. Dreaming & Compaction<br/>add 자동 반영 / 충돌·삭제·편집 → Proposal"]
    COMPILE --> PG_WIKI["SQLite(WAL) · Gold<br/>wiki_page / wiki_version (불변) / wiki_citation"]
    DREAM -->|자동 add · 사람 수락| PG_WIKI
    PG_WIKI -->|transaction.on_commit| ES["SQLite FTS5 (파생 색인)<br/>BM25 + 768d float32 BLOB 코사인"]
    ES -->|Python RRF k=60| RAG["3. 하이브리드 RAG 챗봇<br/>1차 점수 임계값 + 2차 LLM 근거/인용 관문"]
    PG_WIKI <-->|편집 409 · Diff 검수| UI["Vue 3 워크스페이스 (localhost:5173)"]
```

- **SQLite 3 WAL (SoT, 비교용 PostgreSQL 16)**: `source_version`·`wiki_version` 불변 이력(DB·ORM 이중 차단), 문장↔청크 출처 FK, 동시 편집 `409 Conflict`, 중복 없는 `Job` 상태를 단일 진실 공급원으로 관리합니다. SQLite는 `BEGIN IMMEDIATE`로 쓰기 트랜잭션을 직렬화해 PostgreSQL의 행 잠금·advisory lock을 대신합니다.
- **검색 (`contracts.py` 경계 분리)**: 기본은 SQLite FTS5 `unicode61` BM25와 float32 BLOB numpy 코사인을, 비교용 Elasticsearch는 Nori 형태소 BM25와 768차원 `dense_vector` kNN을 같은 Python-side RRF(`k=60`)로 결합합니다. `wiki/`는 [contracts.py](backend/search_rag/contracts.py)의 함수만 호출하므로 `SEARCH_BACKEND`만 바꿔 같은 10문항으로 비교할 수 있습니다(SQLite `hybrid` Hit@3 `8/8` · 평균 `48~67 ms`, [VERIFICATION_REPORT.md](docs/VERIFICATION_REPORT.md) §9).

---

## 2. 핵심 로직 3축

1. **LLM Compile (원문 → 출처 검증 위키)** — [compiler/service.py](backend/wiki/compiler/service.py), [citations.py](backend/wiki/validator/citations.py)
   - LLM 출력을 문서 단위로 검증합니다: ① 서술 줄 끝 `[n]` 마커 누락 검사, ② 본문 `[n]`↔`sentences_json` 1:1 매핑, ③ 입력 `source_chunk_id` 실존 여부, ④ 공백·강조·Unicode NFC 정규화 후 10자 이상 원문 부분문자열 일치(`match_quote`) 확인 및 실제 원문 슬라이스로 치환.
   - 실패한 문서만 오류 사유를 넣어 **1회 수리 재프롬프트**하고, 재실패한 문서는 반영하지 않아 환각을 차단합니다.
2. **Dreaming & Compaction (증분 갱신 + 충돌 보호 + 재구성)** — [services.py](backend/wiki/services.py), [compaction.py](backend/wiki/compaction.py), [proposals.py](backend/wiki/proposals.py)
   - **일상 Dreaming**: 이전 버전에 이미 있던 동일 문단 청크를 건너뛰고, 관련 위키 상위 3건과 대조해 모순 없는 추가(`add`)만 자동 반영합니다. 기존 내용 교체(`replace`)·삭제(`delete`)·사용자 직접 편집(`user_edited=True`) 문서의 변경은 모두 `Proposal(status="pending")`으로 격리합니다.
   - **Compaction**: 패치가 누적(`>=5`회)되거나 문서가 길어지면(`>=4,000`자) 연결된 원문 청크만으로 문서를 재구성하고, 동일한 출처 검증을 통과한 뒤 `diff2html` 전체 Diff 검토·승인을 거쳐 새 버전으로 저장합니다.
3. **하이브리드 RAG 챗봇 (2단계 보류 관문)** — [sqlite_index.py](backend/search_rag/sqlite_index.py)(기본), [es_client.py](backend/search_rag/es_client.py)(비교용), [chatbot.py](backend/search_rag/chatbot.py)
   - 승인된 위키 최신 버전의 H2/H3 섹션 단위만 색인합니다(노이즈 원문과 미승인 충돌 제외).
   - 1차 관문(모드별 원시 점수 임계값)과 2차 관문(답변 LLM의 `insufficient` 판정 및 인용 번호 검증)을 모두 통과하지 못하면 `"현재 위키에서 근거를 찾지 못했습니다."`로 보류합니다.

---

## 3. 검색 평가 현황 (`python manage.py eval_search`)

시드 위키 5문서·14섹션(ES `wiki_sections`)에 대한 10문항(`Q01~Q08` 정답 섹션 Hit@3, `Q09~Q10` 무관 질문 보류율) 실측 결과입니다.

| 검색 모드 | Hit@3 (전체 8) | 한국어 정확/의역 (`Q01~Q05`) | 한영 교차 (`Q06~Q08`) | 보류 정확도 (`Q09~Q10`) | 평균 지연 (측정 시) | 상태 |
| --- | --- | --- | --- | --- | --- | --- |
| `keyword` (ES Nori BM25) | **6 / 8** | 5 / 5 | 1 / 3 (`Q07`, `Q08` 누락) | **2 / 2** (`100%`) | 23.3 ms | 실측 완료 |
| `vector` (`gemini-embedding-2` 768d kNN) | **8 / 8** | 5 / 5 | **3 / 3** | **2 / 2** (`100%`) | 897.3 ms | 실측 완료 |
| `hybrid` (Nori + kNN RRF `k=60`) | **8 / 8** | 5 / 5 | **3 / 3** | **2 / 2** (`100%`) | 803.7 ms | 실측 완료 |

- **실제 RAG 챗봇 검증 (`POST /api/chat/`, `gpt-6-sol` + ES Hybrid)**: 한국어 질의·영문 교차 질의(`Q07`에서 `keyword` 보류 → `hybrid` 한국어 인용 답변 복원)·무관 질문 2건(1차 임계값 보류)·인도메인 무근거 질문(2차 LLM `insufficient` 보류) 모두 기대대로 동작함을 확인했습니다.

---

## 4. 트러블슈팅 기록 (What Broke & How We Fixed It)

1. **ES Nori 단일 형태소 오매칭 (`Refusal 1/2 → 2/2`)**: 임시 DB BM25에 맞춰 둔 `RAG_SCORE_THRESHOLD_KEYWORD=1.0`을 ES Nori에 그대로 적용하자, 무관한 질문 `"2026년 프로야구 한국시리즈 우승팀은?"`의 `"한국"` 형태소가 본문 `"한국어 문서..."`에 걸려 `2.2739`점으로 통과했습니다. 실측 분포(정답 `6.34~17.81` vs 노이즈 `2.274`)를 확인해 임계값을 **`3.5`**로 보정해 보류율 100%를 복구했습니다.
2. **RRF 순위 점수 임계값 함정**: RRF(`1 / (60 + rank)`)는 질문 관련성과 무관하게 항상 `0.016~0.033` 범위를 가집니다. [chatbot.py](backend/search_rag/chatbot.py)에서 RRF 결합 점수 대신 응답에 함께 실어 보낸 raw `vector_score`(cosine)와 `keyword_score`(BM25)로 1차 관문을 판정하도록 분리했습니다.
3. **ES Cosine 점수 스케일링 보정 (`Refusal 0/2 → 2/2`)**: ES `dense_vector(similarity: cosine)`는 원시 코사인 `[-1, 1]`이 아니라 `(1 + cos) / 2`(`[0, 1]`) 점수를 반환합니다. 원시 코사인 기준값 `0.55`를 그대로 쓰자 무관 질의(`Q09=0.715`, `Q10=0.724`, 평가 세트 외 질의 최대 `0.736`)가 전부 1차 관문을 통과(`Refusal 0/2`)했습니다. 정답 최소(`0.806`)와의 중간값이자 원시 코사인 `0.55`의 ES 환산값(`0.775`)에 맞춰 `RAG_SCORE_THRESHOLD_VECTOR=0.77`로 보정해 `vector`·`hybrid` 모두 `Hit@3 8/8` · `Refusal 2/2`를 달성했습니다.
4. **영어 논문/질의의 Nori BM25 재현율 0% 한계**: `eval_search` 실측 결과 `"chunking split size..."`(`Q07`), `"cosine similarity dense vector..."`(`Q08`)가 `keyword`에서 0건을 반환했지만, `gemini-embedding-2` 768차원 벡터·하이브리드 결합 후 `Q06~Q08` 재현율이 `1/3 → 3/3`으로 회복되었습니다.
5. **프론트엔드 빌드 실패 (`lucide-vue-next` 누락 & PostCSS 상위 탐색)**: `node_modules` 미설치 및 `frontend/` 내 PostCSS 설정 부재로 Vite가 상위 디렉터리를 탐색하던 문제를 `npm install` + `vite.config.js` `css.postcss` 고정으로 해결했습니다.

---

## 5. 빠른 실행 (로컬 개발)

```bash
# 1) 환경변수 준비 (.env에 LLM_API_KEY 입력: S16=GMS / sk-ant- / AIza / sk-proj-)
cp .env.example .env

# 2) (비교용만) PostgreSQL + Elasticsearch(Nori) 기동 — 기본 DB=sqlite·SEARCH_BACKEND=sqlite는 Docker가 필요 없다
# docker compose -f infra/docker-compose.yml up -d --build   # .env에 DB=postgres, SEARCH_BACKEND=elasticsearch, RAG_SCORE_THRESHOLD_KEYWORD=3.5

# 3) 백엔드 초기화 · 재색인 · 실행
cd backend
.venv/bin/python manage.py migrate
.venv/bin/python manage.py loaddata demo
.venv/bin/python manage.py reindex_wiki
.venv/bin/python manage.py runserver

# 4) 프론트엔드 실행 (새 터미널)
cd frontend && npm install && npm run dev
```

- 기본 접속: `http://localhost:5173` (위키 화면 우측 상단 **"Dreaming 실행"** 버튼으로 즉시 Dreaming 시연 가능)
- 테스트·린트:
  - 백엔드: `cd backend && .venv/bin/ruff check . && SEARCH_BACKEND=db .venv/bin/pytest -q` (기본 SQLite, PostgreSQL은 `DB=postgres`)
  - 프론트엔드: `cd frontend && npm run lint && npm run build`
- CI/CD (GitHub Actions):
  - **CI** ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)): `main` PR·push 시 커밋 컨벤션, Ruff, Django/마이그레이션/`pytest`, ESLint/Prettier/`vite build`, Compose·ES Nori 이미지를 자동 검증합니다.
  - [**CD**](.github/workflows/cd-release.yml)는 CI 통과 후 설치 파일과 체크섬을 Actions에 올립니다. GitHub Release에는 `main`에 병합될 때마다(`v<앱 버전>-build.<실행 번호>` 사전 릴리스), `v*` 태그, 수동 실행 시 `publish_release=true`인 경우에 게시합니다. GHCR 이미지는 `v*` 태그와 `publish_release=true`에서만 올립니다.

### 미서명 데스크톱 데모 실행 (M5)

- M6부터 Docker가 필요 없습니다. 데이터는 OS 앱 데이터 폴더의 `Wikify/wikify.sqlite3`·`search.sqlite3`에 저장합니다. `v0.1.0`의 Docker PostgreSQL 데이터는 자동으로 옮기지 않습니다. 신뢰하는 빌드에서 받은 설치 파일의 SHA-256이 동봉된 `SHA256SUMS-*.txt`와 일치하는지 확인합니다.
- **macOS**에서 `.dmg`를 열어 Wikify를 **응용 프로그램** 폴더로 복사한 뒤 실행합니다. Gatekeeper가 차단하면 **시스템 설정 → 개인정보 보호 및 보안 → 그래도 열기**를 선택합니다.
- **Windows**에서 `.msi` 또는 `.exe`를 엽니다. SmartScreen 경고가 뜨면 **추가 정보 → 실행**을 선택합니다.
- **Linux**에서 실제 파일명으로 `chmod +x Wikify_0.1.0_amd64.AppImage` 후 `./Wikify_0.1.0_amd64.AppImage`를 실행하거나 `sudo apt install ./Wikify_0.1.0_amd64.deb`로 설치합니다.
- 빈 DB에는 컴파일용 프리셋이 없습니다. 데모용 DB만 `SQLITE_PATH=<앱 데이터 폴더>/Wikify/wikify.sqlite3`(Linux는 소문자 `wikify/`)로 위 3단계의 `loaddata demo`와 `reindex_wiki`를 둘 다 실행해 초기화하고(`loaddata`는 검색 색인을 만들지 않음) 앱 설정에 API 키를 입력합니다.
- **로컬 Qwen3**를 선택하면 첫 실행 시 모델을 내려받습니다. 데모 데이터는 다운로드 후 같은 `SQLITE_PATH`와 `EMBEDDING_BACKEND=local`로 `reindex_wiki`를 실행합니다.

---

## 6. 저장소 구조 및 주요 문서

```text
├── backend/
│   ├── collector/    # Notion·URL·PDF·텍스트·로컬 Markdown 수집, 불변 SourceVersion/Chunk (11 테이블 중 4)
│   ├── wiki/         # Compile·출처 4단 검증·Dreaming·Compaction·Proposal·불변 버전 이력 (6)
│   ├── search_rag/   # contracts.py 경계 · SQLite FTS5+numpy / ES(Nori + dense_vector) + RRF · RAG 챗봇 · eval_search (1)
│   ├── seeds/        # 시드 원문 5건 · 위키 5건 · 프리셋 스키마 3종
│   └── config/       # Django 설정 · 인증 · 공통 에러 형식
├── frontend/         # Vue 3 + Vite + Pinia (워크스페이스·원문 등록·제안 검수·버전 Diff·챗봇)
├── infra/            # docker-compose.yml (비교·개발용 PostgreSQL 16 + ES 8.15 Nori)
└── docs/             # SPEC.md · DB_SPEC.md · CONVENTIONS.md · PLAN.md · VERIFICATION_REPORT.md · adr/
```

| 문서 | 용도 |
| --- | --- |
| [docs/SPEC.md](docs/SPEC.md) | 활성 API 엔드포인트, ES 색인 매핑, Compile·Dreaming/Compaction·RAG 계약 |
| [docs/DB_SPEC.md](docs/DB_SPEC.md) | 11개 테이블 스키마(SQLite 기본 · PostgreSQL) 및 불변 규칙 |
| [docs/PLAN.md](docs/PLAN.md) | 현재 완료 상태, 실키 검증 및 Phase 2 토픽 자동 수집 계획 |
| [docs/VERIFICATION_REPORT.md](docs/VERIFICATION_REPORT.md) | 백엔드 테스트 · ES 10문항 검색 평가 · 실시간 RAG 챗봇 검증 결과 |
| [docs/CONVENTIONS.md](docs/CONVENTIONS.md) | Git 브랜치·커밋 규칙, 코드 스타일, API 응답/에러 형식 |
| [docs/adr/](docs/adr/) | 검색 설계(0001), 로컬 실행(0004), Dreaming·Compaction 분리(0005), SQLite 단독 실행(0006) |
