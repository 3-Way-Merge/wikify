# 실행 계획 (`docs/PLAN.md`)

> 로컬 단독 실행(PostgreSQL 16 + Elasticsearch 8.15 Nori + Django + Vue 3) 기반 AI·데이터 파이프라인 및 **방식 A(데스크톱 앱 + 로컬 Docker PG/ES 자동 오케스트레이션)** 로드맵입니다.

---

## 1. 현재 완료 상태 (2026-12-15 기준)

- **백엔드 코어 ([`backend/wiki/`](../backend/wiki/), [`backend/collector/`](../backend/collector/))**:
  - 불변 원문(`SourceVersion`)·위키(`WikiVersion`, `WikiCitation`) 이중 수정 차단, 동시 편집 `409` 낙관적 잠금, `ThreadPoolExecutor` + advisory lock 기반 `Job` 엔진 구현 완료.
  - LLM Compile(4단 코드 출처 검증 + 1회 수리), Dreaming(문장 단위 증분 패치 + `add`/Proposal 분기 + 토큰 스코핑), Compaction(연결 청크 기반 재구성 + Diff 승인), `Proposal.candidate_json` Pydantic discriminated union([`proposals.py`](../backend/wiki/proposals.py)), 인증된 `POST /api/wiki/dreaming/run/` 적용 완료.
- **검색·RAG ([`backend/search_rag/`](../backend/search_rag/))**:
  - ES `wiki_sections`(Nori + 768차원 cosine `dense_vector` + Python RRF `k=60`) 및 2단계 RAG 보류 관문 구현 완료.
  - `eval_search` 10문항 실측(`keyword 6/8`, `vector 8/8`, `hybrid 8/8`, 전 모드 보류 `2/2`, `RAG_SCORE_THRESHOLD_KEYWORD=3.5` · `RAG_SCORE_THRESHOLD_VECTOR=0.77`) 및 `POST /api/chat/` (`gpt-6-sol` + ES Hybrid) 6건 실호출 검증 완료 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md)).
- **프론트엔드·인프라 단순화**:
  - Vue 3 3단 워크스페이스, CodeMirror 6, `diff2html` 검수, **"Dreaming 실행"** 1클릭 버튼 및 Vite 빌드(`1,867`모듈) 검증 완료.
  - Airflow(`dags/`), 미사용 DB BYOK/`FERNET_KEY`, `/api/schemas/chat/`, `WikiRelation`, 운영 Compose를 제거해 PostgreSQL + Elasticsearch 2컨테이너 구성으로 단순화하고, Ruff(`119 files`) · 백엔드 테스트 **`442 passed`**를 통과했습니다.

---

## 2. 확정 아키텍처 전략 (방식 A)

- **MVP 1 (~12/18): 검증된 PG + ES 스택 유지 + 로컬 임베딩 + 크로스플랫폼 데스크톱 데모**
  - 기존 **PostgreSQL 16 + Elasticsearch 8.15.3(Nori)** Docker 2컨테이너를 유지하되, **Tauri v2 데스크톱 앱**이 기동 시 로컬 Docker(`postgres` + `es-nori`)를 자동 기동·헬스체크하고 **Django Sidecar + `Qwen3-Embedding-0.6B` 로컬 임베딩 + Vue 3 WebView**를 실행합니다.
- **MVP 2 (12/18 이후): SQLite3 경량화(Docker 제거) + Azure VM 공용·신뢰 경계 분리**
  - `search_rag/contracts.py` 경계를 유지한 채 SoT를 **SQLite3(WAL)**로, 검색을 **FTS5 + 벡터(BLOB/`sqlite-vec`)**로 전환해 Docker 의존성을 완전히 제거합니다.
  - **Azure VM 1대**에는 개인 원문/RAG를 올리지 않고 **OAuth Secret Broker(Google·Notion 비밀키 중계)**와 **24/7 공용 토픽 수집 피드(arXiv/RSS)** 같은 가벼운 공용 역할만 둡니다.

---

## 3. MVP 1 남은 구현 계획 (~12/18, M1~M5)

| 마일스톤 | 작업 범위 | 완료 기준 / 검증 항목 |
| --- | --- | --- |
| **M1. 백엔드 코어 실키 E2E 완결** | • `USE_MOCK_LLM=false` 기준 원문 업로드(텍스트·URL·PDF·로컬 `.md`) → Compile(4단 출처 검증) → Dreaming(`add`/Proposal) → Compaction Diff 승인 실전 검증 ✅ 완료<br>• 원문·위키·제안 목록 50건 초과 페이지네이션 연결 ✅ 완료<br>• `es_client.py` `embed_documents()` / `embed_query()` 인터페이스 분리 ✅ 완료 | • 실키 기반 Compile 출처 검증 통과율·1회 수리율, Dreaming·Compaction Diff 승인을 [`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md)에 실측 기록 |
| **M2. Notion API 실연동 검증 및 증분 보강** | • 기존 [`notion.py`](../backend/collector/ingest/notion.py)(`POST /api/sources/notion/`) 대상 실제 Notion Integration 토큰 실호출 검증(재귀 블록 Markdown 변환·로컬 이미지 저장)<br>• `last_edited_time` 기반 증분 수집·중복 판정 보강 | • 실제 Notion 페이지 수집 → `SourceVersion` 1건 적재 → 수정 후 재수집 시 `version_no` 증가 및 `content_hash` 동일 시 중복 차단 확인 |
| **M3. 로컬 임베딩(`Qwen3-Embedding-0.6B`) 내장** | • `EMBEDDING_BACKEND=api \| local` 설정 추가(기본 `api`) ✅ 완료<br>• Apache 2.0 `Qwen3-Embedding-0.6B`(MRL 1024→768차원)을 PyTorch 없이 **ONNX Runtime CPU + `INT8`(613MB) 단일 런타임**으로 연동 ✅ 완료<br>• 질의 전용 instruction prefix + last-token pooling, 색인 `(embedding_model, embedding_dim)` 불일치 감지, `download_embedding_model` 커맨드로 앱 데이터 폴더 다운로드 + SHA-256 검증(미완료 시 키워드 폴백) ✅ 완료 | • `eval_search` 10문항 **`ES+GMS` vs `ES+Qwen3-0.6B`** 실측: 두 조합 모두 `vector`·`hybrid` Hit@3 `8/8`·Refusal `2/2`, `hybrid` 평균 지연 `~610ms → ~64ms`, `RAG_SCORE_THRESHOLD_VECTOR` `0.77 → 0.735`(local) 재보정 ✅ 완료 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §3.3) |
| **M4. Tauri v2 데스크톱 셸 & Sidecar 패키징 (방식 A)** | • Vue 3 빌드(`dist/`)를 Tauri v2 WebView에 탑재하고 Django 백엔드를 `PyInstaller(--onedir)`(또는 독립 Python 런타임) sidecar로 패키징<br>• 기동 시 로컬 Docker(`postgres` + `es-nori`) 자동 기동/헬스체크(미설치·미기동 시 안내 UI) → `127.0.0.1:<ephemeral_port>` + 실행 회차별 랜덤 로컬 토큰으로 sidecar 시작 → `/api/health/` 확인 후 화면 마운트 → 종료 시 sidecar 정상 종료<br>• `.env` 수동 편집 대신 OS Keychain API 키 설정 UI, OS 표준 앱 데이터 폴더 통일, 네이티브 폴더 선택기 적용 | • 앱 더블클릭 1회로 Docker PG+ES 연결 → Sidecar 기동 → 위키 UI 진입 및 종료 후 고아 프로세스 0건 확인<br>• 구현 완료(`src-tauri/`, `backend/wikify-backend.spec`). macOS 실측 ✅: 기동·`127.0.0.1` 바인드·토큰 `401`·ES 자동 기동·Keychain 키 저장·폴더 선택·Docker 중지 안내·종료 후 고아 0건 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §7) |
| **M5. 3-OS 빌드 & 데모 패키징** ✅ 완료 | GitHub Actions 매트릭스에서 macOS `.dmg`, Windows `.msi`·`.exe`, Linux `.AppImage`·`.deb`와 SHA-256 목록 생성. [미서명 데모 실행 안내](../README.md#미서명-데스크톱-데모-실행-m5) 추가. | 설치 파일 5개 체크섬 일치. macOS 설치본에서 기동 → 키 입력 → Qwen3 다운로드 → Notion 포함 5종 수집 → 컴파일 → Dreaming → 오프라인 검색 → RAG → 종료 검증 완료. 전용 Keychain과 로컬 API 사용, 화면 조작 미확인([실측·범위](VERIFICATION_REPORT.md#8-m5-데스크톱-패키징과-클린-스모크-2026-12-16-kst)). |

---

## 4. MVP 2 로드맵 (12/18 이후)

1. **SQLite3(WAL) + 내장 검색 전환 & Docker 제거**
   - **SoT 전환 (`DB=sqlite`)**: `PRAGMA journal_mode=WAL`, `BEGIN IMMEDIATE` + 프로세스 락으로 기존 `pg_advisory_xact_lock`·`select_for_update()` 추상화.
   - **검색 전환 (`SEARCH_BACKEND=sqlite`)**: [`contracts.py`](../backend/search_rag/contracts.py) 내부에 SQLite FTS5 BM25 + `sqlite-vec`(또는 float32 BLOB 코사인) + Python RRF(`k=60`) 구현을 추가하고 `ES+GMS` vs `ES+Qwen3` vs `SQLite+Qwen3` 3조합을 정량 비교.
2. **Azure VM 1대 경량 공용 서버 구축**
   - **OAuth Secret Broker**: Google·Notion Public OAuth `client_secret`을 서버에만 두고 데스크톱 앱과 PKCE/토큰 교환만 중계.
   - **24/7 공용 토픽 수집 피드**: arXiv/RSS 수집·중복 제거·신규성 필터 결과를 가벼운 피드 API로 제공하고, 로컬 앱은 복귀 시 내장 경량 스케줄러로 놓친 Dreaming을 1회 병합 실행.
   - **배포·백업 보조**: Tauri v2 자동 업데이트 매니페스트, `Qwen3-Embedding-0.6B` 체크섬 안내, 선택적 스냅샷 백업/복원.
3. **RAG 고도화 & 비교 검증**
   - 위키 요약으로 부족할 때 `wiki_citation` FK를 따라 `source_chunk`로 드릴다운하는 2단 RAG 확장, Gold 위키 색인 vs Bronze 원문 청크 RAG 정량 비교.

---

## 5. 비목표 (현재 범위 제외)

- 다중 사용자 중앙 호스팅 SaaS(개인 원문·LLM 호출을 중앙 서버에서 처리), 실시간 양방향 다중 기기 동기화·동시 협업 편집, 지식 그래프 시각화 UI.
