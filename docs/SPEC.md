# 기술 명세서 (`docs/SPEC.md`)

현재 코드베이스 기준의 활성 아키텍처, API 엔드포인트, 검색 색인(SQLite FTS5 · ES) 스키마, 핵심 3축 계약을 정의합니다.

---

## 1. 실행 구조 및 환경변수

- **로컬 단독 실행**: 기본값(`DB=sqlite`, `SEARCH_BACKEND=sqlite`)은 Docker 없이 SQLite 파일(`SQLITE_PATH`)과 같은 폴더의 검색 색인 `search.sqlite3`만 쓰고, Django(`runserver`)와 Vue 3(`npm run dev`)를 호스트 `localhost`에서 실행합니다. 비교·개발용 `DB=postgres` · `SEARCH_BACKEND=elasticsearch`는 Docker Compose(`infra/docker-compose.yml`)로 PostgreSQL 16 + Elasticsearch 8.15.3(Nori)를 띄웁니다([ADR 0006](adr/0006-sqlite-standalone-migration.md)).
- **데스크톱 실행 (`src-tauri/`)**: Tauri v2 셸이 Docker 없이 PyInstaller `--onedir` Django sidecar(`backend/wikify-backend.spec`, 진입점 `manage.py`)를 `migrate` → `runserver --noreload 127.0.0.1:<임의 포트>`로 실행하고 `/api/health/` 통과 후 Vue 화면을 올립니다. 종료 시 sidecar 프로세스 그룹을 끝내고, 셸이 비정상 종료되면 sidecar가 stdin EOF를 보고 스스로 끝납니다.
  - **로컬 토큰**: 셸이 실행 회차마다 랜덤 `WIKIFY_LOCAL_TOKEN`을 sidecar env로 주입합니다. 값이 있으면 모든 요청에 `X-Wikify-Local-Token` 헤더가 필요하고(`401 UNAUTHORIZED`), 이때에 한해 `DJANGO_DEBUG=false`에서도 `DEV_BYPASS_AUTH=true`를 허용합니다. WebView의 JS는 토큰·포트를 모르고 `wikify://localhost/api/…`(Rust 프록시)로 요청합니다. `window.__TAURI_INTERNALS__`가 없는 웹 개발 모드는 `/api` 상대 경로 그대로입니다.
  - **설정·경로**: `LLM_API_KEY`만 OS Keychain(`Wikify`/`settings`)에 보관합니다. 기존 혼합 항목은 일반 설정 저장 및 재읽기 성공 후 키만 남깁니다. 앱 데이터 폴더 `settings.json`은 llm_model(자동), embedding_backend(api), local_folder(미지정), theme(system/light/dark 중 system), shortcuts(search=Mod+K, settings=Mod+쉼표, edit=Mod+E)의 기본값 차이만 저장합니다. Mod는 macOS Command, 그 외 Ctrl이고 영문·숫자·쉼표 한 키를 조합합니다. 중복 조합은 저장하지 않습니다. 모델·키·임베딩·폴더를 sidecar env에 주입합니다(나머지 기본값은 번들된 `.env.example`). 저장·검색 설정 `DB=sqlite`, `SEARCH_BACKEND=sqlite`, `RAG_SCORE_THRESHOLD_KEYWORD=0.73`은 셸 상수(`DESKTOP_SEARCH_ENV`)로 고정해 주입하고 `.env.example` 기본값과 같은지 `cargo test`(CI에서는 돌지 않아 수동 실행)로 확인하며, `SQLITE_PATH`는 OS 앱 데이터 폴더의 `Wikify/wikify.sqlite3`입니다. `EMBEDDING_BACKEND=local`이면 `RAG_SCORE_THRESHOLD_VECTOR=0.735`를 함께 주입하고 기동 때 `download_embedding_model`을 실행합니다. `LOCAL_MEDIA_ROOT`는 로컬 임베딩 모델과 같은 OS 앱 데이터 폴더(`Wikify/media`)이고, 네이티브 폴더 선택기로 고른 폴더는 `LOCAL_SOURCE_ROOTS=desktop=<경로>`로 주입합니다.
  - **IPC 커맨드 7개** — `start_backend`(실패 코드 `SIDECAR_FAILED`), `get_settings`(일반 설정·defaults·has_llm_api_key), `save_settings`(일반 설정·llm_api_key·clear_key·reset_data, 빈 키는 유지), `pick_local_folder`, `export_wiki`(pageId가 UUID면 현재 승인 버전 .md, null이면 Vault .zip), `get_logs`(`{current, previous}`: `sidecar.log`·`sidecar.prev.log` 끝에서 각각 최대 256KB·500줄을 다시 가려 반환, 없는 파일은 빈 문자열), `open_log_dir`(앱 데이터 폴더를 OS 파일 관리자로 열기, 실패 코드 `OPEN_FAILED`). 내보내기는 데스크톱 저장 대화상자에서 경로를 고르고 비동기로 실행합니다. 출처에는 제목·버전·위치·안전한 HTTP(S) 원문 링크와 재검증한 quote_text를 포함하며 전체 원문과 로컬 절대 경로는 제외합니다.
  - **문제 해결 로그 (`src-tauri/src/logs.rs`)**: 셸이 sidecar의 stdout·stderr를 줄 단위로 읽어 시크릿을 `[REDACTED]`로 바꾼 뒤에만 앱 데이터 폴더 `sidecar.log`에 씁니다. 가리는 값은 접두사 포함 16자 이상인 `S16`·`sk-`·`AIza`·`ntn_`·`secret_` 키, `Bearer`와 `wikify-local-token`(`-`·`_`·대소문자 무관) 뒤 줄 끝까지, 외부 URL의 `?` 뒤입니다. `start_backend`마다 직전 로그의 끝(256KB·500줄)을 다시 가려 `sidecar.prev.log`로 남깁니다(1세대). 셸만 아는 기동 실패 원인은 `[wikify] …` 한 줄로 같은 파일에 남깁니다. 기동 실패 화면의 `로그 보기`, 설정 창의 `문제 해결 로그`, 작업 실패 안내의 `문제 해결 로그 보기`가 같은 패널을 엽니다. 패널은 로그를 Django 없이 `get_logs`로 읽습니다.
  - **전체 초기화**: 설정 창에서 "전체 초기화"를 누르면 삭제 안내가 보이고 저장 단추가 "모두 삭제하고 저장"으로 바뀝니다. 그 단추를 누르면 `save_settings`를 `reset_data=true`로 부릅니다. 셸은 일반 설정을 기본값으로 저장한 뒤 sidecar를 멈추고 앱 데이터 폴더의 `wikify.sqlite3`·`search.sqlite3`(`-wal`·`-shm` 포함)와 `media/`를 지웁니다(실패 코드 `SETTINGS_FAILED`). 화면은 첫 화면(`/`)을 새로 읽고 `start_backend`가 마이그레이션부터 다시 돌려 빈 DB로 시작하며, 첫 실행 안내 표시(`wikify-onboarded`)도 지워 안내가 다시 뜹니다. 사용자가 고른 로컬 폴더의 파일, `models/`, `settings.json`은 지우지 않습니다. "저장된 키 유지"를 끄면 `clear_key=true`로 Keychain의 키도 함께 지웁니다. 진행 중인 작업이 있으면 저장하지 않습니다.
  - **워밍업** — 데스크톱 runserver에서 첫 health 응답을 마치면 준비된 local 모델만 고정 질의로 한 번 워밍업합니다. Mock과 API 모드에는 추론이 없습니다.
- **LLM·임베딩 해석 (`backend/wiki/credentials.py`)**: `.env`의 `LLM_API_KEY` 접두사로 공급자와 주소를 결정합니다.
  - `S16`: SSAFY GMS (`https://gms.ssafy.io/gmsapi/{api.openai.com/v1 | api.anthropic.com | generativelanguage.googleapis.com}`)
  - `sk-ant-`: Anthropic (임베딩 없음 → 키워드 폴백)
  - `AIza`: Google Gemini (`gemini-embedding-2`, 768차원)
  - `sk-proj-` / `sk-svcacct-`: OpenAI (`text-embedding-3-small`, 768차원)
- **주요 스위치 (`.env.example`)**:
  - `USE_MOCK_LLM`: `true`면 테스트용 모의 LLM 사용, `false`면 실제 LLM·임베딩 호출.
  - `DB`: `sqlite`(기본, WAL · `BEGIN IMMEDIATE`) 또는 `postgres`(비교·개발용). `SQLITE_PATH`는 SoT 파일 경로(상대 경로는 저장소 루트 기준, 기본 `./backend/wikify.sqlite3`).
  - `SEARCH_BACKEND`: `sqlite`(기본, §3.2 FTS5 + numpy), `elasticsearch`(비교·개발용, §3.1) 또는 `db`(단위 테스트용 메모리 BM25). `wiki/`는 `contracts.py`만 부릅니다.
  - `EMBEDDING_BACKEND`: `api`(기본, 위 `LLM_API_KEY` 공급자 임베딩) 또는 `local`(내장 `Qwen3-Embedding-0.6B` ONNX INT8, `onnxruntime` CPU). `local`은 `python manage.py download_embedding_model`로 모델(613MB)과 토크나이저를 OS 앱 데이터 폴더(`Wikify/models/qwen3-embedding-0.6b-onnx-int8`)에 받아 SHA-256을 검증한 뒤에 동작합니다. 질의에만 instruction prefix를 붙이고, last-token pooling → 1024→`EMBEDDING_DIM` 슬라이스 → L2 정규화를 거칩니다. 색인 `_meta.embedding_model`에는 모델을 받은 뒤(Mock이 아닐 때) `qwen3-embedding-0.6b-onnx-int8`이 기록되므로 `api ↔ local`을 바꾸면 `reindex_wiki` 전까지 검색이 `503`입니다.
  - `RAG_SCORE_THRESHOLD_KEYWORD` (`0.73` 기본, SQLite FTS5 `-bm25` 척도. ES Nori BM25는 `3.5`), `RAG_SCORE_THRESHOLD_VECTOR` (`0.77` 기본, 두 검색 백엔드 모두 cosine `(1+cos)/2` 척도): RAG 1차 보류 관문 임계값. 키워드 척도는 검색 백엔드마다 달라 `SEARCH_BACKEND`를 바꾸면 함께 바꿉니다([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §9.2). 기본값 `0.77`은 `gemini-embedding-2` 기준입니다. 임계값은 `EMBEDDING_BACKEND`에 따라 자동으로 바뀌지 않으므로, `local`로 쓸 때는 `.env`에서 실측 보정값 `0.735`로 직접 바꿉니다([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §3.3).
  - `DEV_BYPASS_AUTH`: `true`면 로컬 개발용 `demo@local` 자동 인증.

---

## 2. 활성 REST API (`/api/`)

| 영역 | 메서드 · 경로 | 설명 | 비동기 |
| --- | --- | --- | --- |
| 상태 | `GET /api/health/` | 데스크톱 sidecar 기동 확인 (`{"status": "ok"}`, 인증·DB 조회 없음) | 동기 |
| 인증 | `POST /api/auth/google/` | Google OAuth 로그인 → Bearer JWT 발급 | 동기 |
| 수집 | `GET /api/sources/` | 원문 목록 (수집 시각 오름차순). 삭제해 숨긴 원문(`archived_at`)은 싣지 않음 | 동기 |
| 수집 | `DELETE /api/sources/{source_document_id}/?orphans=hide\|purge` | 원문 삭제(§4.4). 미인용 원문은 행 삭제(`result: "deleted"`), 인용된 원문은 숨김(`result: "archived"`). 이 원문 말고는 인용한 원문이 없는 문서(고아)는 `orphans`(기본 `hide`)대로 숨기거나 이력째 지우고 그 수를 `orphan_pages`로 반환. 남은 원문이 있는 문서가 있으면 재구성 제안 Job의 `job_id`·`job_type`·`status`를 함께 반환. 위키 작업(`compile`·`dreaming`·`compact` Job) 중에는 `409 JOB_IN_PROGRESS`, 모르는 `orphans`는 `400 INVALID` | 동기 / `202` |
| 수집 | `POST /api/sources/notion/preview/` | page_url(페이지 또는 풀페이지 DB), notion_token, 선택 필드 cursor(직전 응답의 next_cursor) → 200 pages(page_id, parent_id(루트는 null), title, depth, path, last_edited_time, already_collected), limit_reached, next_cursor, stop_reason, retry_after. 첫 요청은 루트와 깊이 1까지, 이어 요청은 20초 안에서 찾은 만큼 돌려주고 남은 탐색은 서명된 next_cursor로 넘김(서버 저장 없음, 변조하거나 다른 루트에 쓰면 `400 INVALID_SOURCE_INPUT`). next_cursor가 있으면 limit_reached=true. 응답 사이 같은 페이지가 다시 올 수 있어 page_id로 합침. stop_reason은 요청 한도 대기가 예산을 넘으면 `rate_limited`(retry_after초 뒤 이어 요청), 응답이 늦어 하나도 진전하지 못하면 `timeout`, 그 밖에는 null(바로 이어 요청). 읽을 수 없는 하위 페이지·블록(400·403·404)은 건너뜀. 루트를 읽지 못하거나 인증 오류·5xx·연결 오류면 오류 응답. 숨긴 원문은 탐색 후 목록에서 제외. 깊이 0~3(개수 상한 없음), `child_page`·`child_database` 행 포함(링크된 DB 뷰·미공유 DB 제외), DB 쓰기·Job·이미지 다운로드 없음 | 동기 |
| 수집 | `POST /api/sources/notion/` | page_url(페이지 또는 풀페이지 DB), notion_token과 선택 필드 selected_page_ids(UUID 1개 이상, 빈 배열·null은 400). 지정하면 중복 제거 후 해당 페이지만 수집. 생략하면 루트와 `child_page`·`child_database` 행(속성 표는 부모 페이지 본문·청크로 포함하고 본문·하위 페이지가 있는 행은 별도 원문으로 수집, 속성만 있는 단순 행·링크된 DB 뷰·외부 링크 제외)을 수집 (루트 깊이 0부터 3까지, 개수 상한 없음). 풀페이지 DB 루트는 속성 표가 DB 원문이 됨. 읽지 못한 페이지(제한 시간·요청 한도·5xx·이미지 오류 등)는 result_summary.failed_page_ids에 담고 나머지는 저장. 인증 오류, 재귀 수집의 루트 실패, 전부 실패는 Job 실패. 요청 속도 제한은 §4.5 | `202` |
| 수집 | `POST /api/sources/upload/` | URL / PDF / 텍스트 원문 수집 | 동기(`text`) / `202` |
| 수집 | `GET /api/sources/local-folders/`, `POST /api/sources/local/` | 허용 폴더(`LOCAL_SOURCE_ROOTS`) 목록 및 `.md` 수집 | 동기 / `202` |
| 수집 | `GET /api/chunks/{chunk_id}/` | 인용 스니펫용 원문 청크·버전·URL 조회 | 동기 |
| 토픽 | `GET·POST /api/topics/`, `DELETE /api/topics/{topic_id}/` | 관심 토픽 등록·목록·삭제. 응답에 `feed_url`과 읽기 전용 `last_collected_at`(마지막 성공 수집, §4.6-3) 포함. `rss`는 `feed_url`(http/https, 2048자 이하) 필수이고 다른 채널에 `feed_url`을 주면 `400 INVALID` | 동기 |
| 토픽 | `POST /api/topics/collect/` | 활성 토픽 피드를 수집하는 `topic` Job 시작(§4.6). 이미 대기·실행 중이면 그 Job을 반환하고, 활성 토픽이 없으면 `400 INVALID_SOURCE_INPUT` | `202` |
| 작업 | `GET /api/jobs/active/` | sidecar 재시작 전 대기·실행 작업 존재 여부 active | 동기 |
| 작업 | `GET /api/jobs/{job_id}/` | 비동기 Job 상태·요약·오류 조회 | 동기 |
| 작업 | `GET /api/jobs/` | 문제 해결 로그의 최근 Job 20건(`created_at` 내림차순, 페이지네이션 없는 배열). 항목 필드는 `GET /api/jobs/{job_id}/`와 같음 | 동기 |
| 스키마 | `POST /api/schemas/recommend/` | collection_job_id와 documents(source_document_id, path)로 선택 수집 성공 집합을 검증하고 삭제·숨김 문서가 있으면 400으로 거부. 검증 후 제목·첫 일반 문단 500자·경로만 한 번 전송. compile Job 결과 stage=recommend, rules_json 초안. 경로 구분은 공백 / 공백 | `202` |
| 스키마 | `GET·POST /api/schemas/` | 정리 규칙(`RulesJson`) 목록 및 새 revision 생성. 목록은 이름별 최신 revision만 반환(`count` 포함) | 동기 |
| 스키마 | `PUT /api/schemas/{schema_id}/` | rules_json만 받아 대상 행과 같은 name·mode로 revision+1 새 행 생성(본문의 name·mode는 무시). 기존 행과 `WikiVersion.schema_id`는 바뀌지 않음. 200 새 행, 잘못된 rules_json 400, 없는 id 404 | 동기 |
| 재색인 | `POST /api/wiki/reindex/` | reindex Job, 결과 reindexed와 failed. failed가 비어야 완료 | `202` |
| 컴파일 | `POST /api/wiki/compile/` | 선택한 원문들과 스키마로 위키 컴파일. 선택 필드 source_version_ids가 있으면 실행 시 최신 버전 집합 불일치로 Job 실패 | `202` |
| Dreaming | `POST /api/wiki/dreaming/run/` | 미처리 원문 증분 갱신·제안 생성 (+ `/api/internal/dreaming/run/` 내부 토큰 호환) | `202` |
| Compaction | `POST /api/wiki/pages/{page_id}/compact/` | 연결된 원문 청크 기반 문서 전체 재구성 제안 생성 | `202` |
| 위키 | `GET /api/wiki/pages/`, `GET·PUT /api/wiki/pages/{page_id}/` | 위키 목록·상세(출처 포함)·직접 편집(`base_version_no` 불일치 시 `409`). 목록은 현재 본문이 빈 문서(원문 삭제로 비운 문서, §4.4-4)를 싣지 않음 | 동기 |
| 이력 | `GET /api/wiki/pages/{page_id}/versions/`, `POST .../rollback/` | 버전별 변천사·신규 인용 원문 타임라인, 롤백(새 버전 생성). 삭제해 숨긴 원문을 인용한 버전으로의 롤백은 `409 SOURCE_ARCHIVED` | 동기 |
| 검수 | `GET /api/proposals/`, `POST /api/proposals/{id}/decision/` | 대기 제안 목록, 수락(`accept`)/거절(`reject`) | 동기 |
| 브리핑 | `GET /api/briefing/latest/` | 최근 성공 Dreaming 요약 및 대기 제안 수 | 동기 |
| 고아 정리 | `GET /api/wiki/orphans/`, `POST /api/wiki/orphans/decision/` | Dreaming이 근거를 잃어 숨긴 문서(§4.2-6, 복원 제안이 대기 중인 문서 제외) 목록 `{"count", "results"}`(wiki_page_id, slug, title, source_title, version_no, hidden_at, before_version_no, before_body_md, 페이지네이션 없음)과 결정. 요청 `{"wiki_page_ids": [UUID 1개 이상], "action": "purge" \| "keep_hidden"}` → `200 {"action", "wiki_page_ids"}`(실제로 처리한 id). 현재 버전이 Dreaming 숨김 버전이 아닌 문서(되살렸거나 확인한 문서)는 처리하지 않고 뺍니다. `purge`는 위키 작업(`compile`·`dreaming`·`compact` Job) 중 `409 JOB_IN_PROGRESS`, 잘못된 요청은 `400 INVALID` | 동기 |
| RAG | `POST /api/chat/`, `GET /api/chat/logs/` | 위키 기반 하이브리드 RAG 질문(보류 관문) 및 기록 조회. 질문 요청의 선택 필드: `session_id`(UUID 또는 `null`, 대화 세션 표시로 `chat_log.session_id`에 저장만 하고 응답·기록 조회에는 싣지 않음) | 동기 |

---

## 3. 검색 색인 & 검색 계약 (`search_rag/`)

두 백엔드는 같은 섹션 단위·hit 필드(`wiki_page_id`, `version_id`, `section_title`, `content`, `score`, `citations`, `keyword_score`, `vector_score`, `effective_mode`)·임베딩 입력·`_meta` 503 규칙·RRF를 공유합니다. 아래 §3.1은 ES, §3.2는 SQLite 고유 부분입니다.

### 3.1 Elasticsearch `wiki_sections` (`SEARCH_BACKEND=elasticsearch`)


- **문서 단위**: 최신 `WikiVersion` 본문을 H2/H3 소제목 단위로 분할한 섹션 1개 = ES 문서 1건 (`_id = "{wiki_page_id}::{idx}"`). 본문의 `[^n]` 마커는 제거하고 `[[slug|표시제목]]`은 표시제목만 남겨 색인합니다.
- **분석기 (`es_client.py`)**: `wiki_nori_tokenizer` (`type: nori_tokenizer`, `decompound_mode: mixed`) + 필터 `["nori_part_of_speech", "nori_readingform", "lowercase"]`.
- **주요 매핑 필드**:
  - `wiki_page_id` (`keyword`), `version_id` (`keyword`)
  - `page_title`, `section_title`, `content` (`text`, `analyzer: "wiki_nori"`)
  - `embedding` (`dense_vector`, `dims: 768`, `index: true`, `similarity: "cosine"`) — 입력 형식 `"title: {page_title} > {section_title} | text: {content}"`
  - `citations` (`object`, `enabled: false`)
  - `_meta`: `{"embedding_model", "embedding_dim"}` — 색인을 만들 때의 임베딩 설정. 색인에 `_meta`가 없거나 현재 설정과 다르면 검색·색인이 `503 SERVICE_UNAVAILABLE`("`python manage.py reindex_wiki` 를 실행하세요")로 끝납니다.
- **재색인**: `reindex_wiki`는 `contracts.reset_index()`로 색인을 지우고 현재 설정의 `_meta`로 새로 만든 뒤 모든 문서를 다시 넣습니다. 문서 색인은 임베딩을 먼저 만들고 성공한 뒤에 기존 섹션을 교체하므로, 임베딩 호출이 실패하거나 차원이 `EMBEDDING_DIM`과 다르면 오류로 끝나고 기존 섹션은 남습니다.
- **검색 3모드 (`search_wiki(query, top_k=5, mode="hybrid")`)**:
  - `keyword`: `multi_match` (`page_title^2`, `section_title^2`, `content`).
  - `vector`: kNN cosine 검색 (임베딩 키가 없으면 `503 SERVICE_UNAVAILABLE`).
  - `hybrid`: BM25 상위 풀 + kNN 상위 풀을 Python **RRF(`k=60`)**로 결합 (ES 8.15 Basic 라이선스 호환). 임베딩 설정이 없으면(Mock·Anthropic 키·`local` 모델 미다운로드) `keyword`로 폴백하며(색인 `_meta`가 현재 설정과 같을 때만. 다르면 폴백보다 위의 `503`이 먼저입니다), 결과에 `keyword_score`, `vector_score`, `effective_mode`를 함께 실어 `chatbot.py`가 원시 점수로 보류 관문을 판정합니다.

### 3.2 SQLite FTS5 + numpy (`SEARCH_BACKEND=sqlite`, `sqlite_index.py`)

- **파일**: SoT와 같은 폴더의 `search.sqlite3`(WAL). SoT에서 언제든 다시 만드는 파생 색인이라 SoT 파일과 나눕니다. 표준 `sqlite3`만 쓰고 C 확장과 `elasticsearch` 패키지를 불러오지 않습니다.
- **테이블**: FTS5 가상 테이블 `sections` 1개. `wiki_page_id`, `version_id`, `citations`(JSON), `embedding`(L2 정규화한 float32 BLOB)은 `UNINDEXED`, 검색 열은 `page_title`, `section_title`, `content`(`tokenize='unicode61'`). `meta` 테이블에 ES `_meta`와 같은 `{"embedding_dim", "embedding_model"}`을 저장해 현재 설정과 다르면 `503`입니다.
- **점수**: `keyword_score = -bm25(sections, …, 2, 2, 1)`(FTS5 BM25는 낮을수록 좋아 부호를 뒤집고, 열 가중치는 ES `^2`와 같음). 질의는 `\w+` 낱말을 따옴표로 감싸 `OR`로 잇습니다. `vector_score = (1 + cos) / 2`(numpy 전수 내적, ES cosine `_score`와 같은 척도). `hybrid`는 §3.1과 같은 RRF(`k=60`)와 임베딩 불가 시 `keyword` 폴백입니다.
- **한계**: FTS5 IDF는 섹션 절반 이상에 나오는 단어를 `1e-6`으로 둬 키워드 점수가 0에 가깝고, `unicode61`은 조사를 떼지 않습니다([ADR 0006](adr/0006-sqlite-standalone-migration.md) §9).

---

## 4. 핵심 3축 세부 규칙 (`wiki/` · `search_rag/`)

### 4.1 LLM Compile (`wiki/compiler/` · `wiki/validator/citations.py`)
1. 서술 줄(제목·빈 줄·코드블록·표 헤더·표 구분선 제외)은 모두 `[^n]` 마커(각주 표기, 예: `...이다.[^1]`)로 끝나야 하며, `sentences_json`의 `s{n}`과 1:1 일치해야 합니다. `[^1][^2]`처럼 붙은 마커는 검증 전에 `[^1]`로 합치고 흡수된 문장의 출처를 첫 문장에 모읍니다(`[t][^1]`·`[[slug]][^1]` 제외). `^` 없는 `[1]`은 마커가 아니라 글자입니다. 그래서 사용자가 본문에 적은 `[1]`은 문장·출처에 영향을 주지 않고, LLM이 `[1]`로 쓴 출력은 마커 누락으로 검증에 실패합니다. 프롬프트·검증·저장·화면이 모두 `[^n]` 하나만 쓰며(`wiki/sentences.py` `MARKER`, `frontend/src/lib/markdown.js`), 화면은 이를 `[n]` 버튼으로 그립니다. 챗봇 답변의 `[n]`(§4.3)은 별개입니다.
2. 프롬프트는 청크 UUID 대신 짧은 별칭(`c1`, `c2`, ...)을 보내고 코드에서 실제 UUID로 되돌립니다. `source_chunk_id`는 이번 입력 원문 청크에 실존해야 하고, `quote_text`는 공백·마크다운 링크(`[표시](URL)`)·강조(`**`, `__`, 단독 `*`, `~~`, `` ` ``)·따옴표·Unicode NFC 정규화 후 청크 본문의 10자 이상 부분문자열(청크가 10자 미만이면 영숫자를 포함한 청크 전체 일치)이어야 합니다. 통과 시 실제 원문 슬라이스로 치환하며, 링크 경계 한쪽만 걸리면 링크 전체로 넓혀 재검증 가능하게 저장합니다.
3. 검증 실패한 문서만 오류 사유를 담아 **1회 수리 재프롬프트**하고, 최종 실패 시 원문·인용문 없는 고정 규칙 코드 집계만 서버 로그에 남깁니다(`Job.error_message`와 `failed_pages` 형식 유지). 통과한 문서만 행 잠금(PG `select_for_update()`, SQLite는 `BEGIN IMMEDIATE` DB 쓰기 잠금) + 호출 전 버전 스냅샷 대조 후 저장하며, 통과 문서가 0건이면 `422 CITATION_VERIFICATION_FAILED`로 반영을 막습니다.
4. **스키마 조정 필드**: `RulesJson`(`wiki/schema/rules.py`)은 필수 키 외에 선택 필드 3개를 받습니다. `summary_depth`(`concise`·`balanced`·`detailed`, 기본 `balanced`), `section_mode`(`fixed`·`auto_keywords`, 기본 `fixed`), `focus_keywords`(문자열 목록, 기본 `[]`, 앞뒤 공백 제거·빈 값 제거·순서 유지 중복 제거 후 20개를 넘으면 400). 키가 없는 기존 행은 기본값으로 통과하고, 컴파일·Compaction 프롬프트에는 빠진 키를 기본값으로 채워 보냅니다. `fixed`는 `sections`를 순서대로 H2 소제목으로 쓰고, `auto_keywords`는 원문과 `focus_keywords`의 핵심 키워드로 H2 목차를 만들며 `sections`는 참고만 합니다. `focus_keywords`는 우선 개념·소제목으로 다룹니다. `summary_depth`는 분량만 바꿉니다(`concise` 핵심 사실만, `balanced` 핵심과 주요 근거 균형, `detailed` 세부 수치·조건·예시 보존). 어떤 요약 강도에서도 1~3의 출처 검증은 완화하지 않습니다.

### 4.2 Dreaming & Compaction (`wiki/services.py` · `wiki/compaction.py` · `wiki/proposals.py`)
1. **증분 원문 선택 & 원문 변경 감지**: `run_dreaming()` 시작 시 등록된 로컬 `.md` 폴더(`LOCAL_SOURCE_ROOTS`)에서 위키가 인용한 문서(사용자가 컴파일한 문서)의 파일만 다시 읽어 `content_hash`로 비교하고, 실제 LLM 모드에서는 활성 `url` 원문도 해시 비교 재수집합니다(`refresh_tracked_sources`). 이미 위키에 인용되었거나 Proposal을 만들었거나 성공한 Dreaming 요약에 포함된 `SourceVersion`은 건너뛰며, `local_file` 원문은 위키가 인용한 문서만 포함합니다. 가져오기만 했거나 가져온 적 없는 로컬 파일은 읽지도 외부 LLM으로 보내지도 않으며, 삭제해 숨긴 `archived_at` 원문도 제외합니다. v2 원문이 들어오면 이전 버전에 있던 동일 문단 청크는 대조에서 제외합니다.
2. **후보 문맥 제한**: 후보 위키는 이 원문의 이전 버전을 인용 중인 문서(미변경 문서 우선)와 검색 상위 3건을 합쳐 최대 `MAX_DREAMING_CANDIDATES`(8건)까지 담습니다. 후보는 중복 없는 `s{n}: 문장` 형식으로 전달하고, `WIKI_DREAMING_MAX_CANDIDATE_CHARS`(기본 2,000자)를 넘으면 목차와 매칭된 섹션만 전송합니다.
3. **결정론적 분기(문장 단위)**: `op == "add"`는 기존 문장을 건드리지 않으므로 문서의 `user_edited`와 관계없이 새 `WikiVersion`으로 자동 반영합니다(기존 문장의 `user_edited` 표시와 인용은 그대로 이어받음). `op == "replace"`·`"delete"`는 모두 `Proposal(status="pending")`이며, 대상 문장이 `sentences_json`에서 `user_edited=true`이면 `reason="user_edited"`, 아니면 `conflict`(`replace`)·`delete`입니다. 문장 표시는 문서 행 잠금 뒤의 현재 버전에서 읽습니다.
4. **Compaction**: 누적 패치(`>= WIKI_COMPACTION_VERSION_THRESHOLD`, 기본 5회) 또는 길이(`>= WIKI_COMPACTION_CHAR_THRESHOLD`, 기본 4,000자) 도달 시 연결된 `WikiCitation` 청크만으로 문서 전체를 재구성해 `Proposal(reason="compaction", op="compact")`로 생성합니다. 연결 청크는 Dreaming이 처리한 가장 새 원문 버전 기준이며(`linked_source_chunks`, `local_file` 포함), 처리 전 버전으로 옮기지 않아 수락한 인용이 그 버전을 처리됨으로 만들지 않게 합니다. 이전 버전 청크는 그 버전의 같은 본문 청크로 바꾸고, 그 버전에 없는 인용 문단은 새로 생긴 문단 중 단어 단위로 가장 비슷한 문단(`difflib` 비율 `>= 0.5`)을 고친 판으로 넣습니다. 문단이 합쳐지거나 나뉘어 본문이 달라져도 인용 구간(`quote_text`)이 §4.1-2 정규화로 그대로 있는 청크는 근거가 남은 것으로 넣고, 어느 쪽도 아니면 지운 문단으로 보고 뺍니다. 사용자가 고친 문장(`user_edited=true`) 중 인용 구간(`quote_text`)이 같은 원문의 입력 청크에 그대로 있는 문장은 그 청크를 출처로 프롬프트에 넘기고, 결과 본문에 글자 그대로(공백과 `[[slug|제목]]` 링크 표기 차이는 무시) 없으면 출처 오류와 같이 1회 수리 후 재실패 시 제안을 만들지 않습니다. 인용 구간이 바뀌었거나 지워졌거나 숨긴 원문이라 출처를 다시 검증할 수 없는 사용자 문장은 보존 대상에서 빠지며(§4.1 출처 무결성 우선) Diff 검토로 넘깁니다. 인용 마커 없는 사용자 추가 메모·커스텀 소제목·추가 코드 블록은 출처 검증 뒤 원래 소제목(없으면 문서 끝)에 결정론적으로 재부착하며 `sentences`·`citations`에는 섞지 않습니다. 제안의 `sentences`는 보존한 문장에 `user_edited=true`를 싣고, 수락하면 그대로 새 버전 `sentences_json`이 됩니다. 자동 덮어쓰기는 금지되며 수락 시 `base_version_id != current.id`이면 `409`를 반환합니다. **제목 변경**: 제목(`WikiPage.title`)은 Compaction 제안으로만 바뀌고 `slug`는 바뀌지 않습니다(`[[slug|표시제목]]`·버전 이력·제안·챗 기록 참조 유지, 마이그레이션·새 `reason` 없음). 프롬프트는 재구성한 본문의 중심 주제가 넓어졌거나 바뀐 경우에만 새 제목을 쓰게 하고, 제안에 `before_title`·`after_title`을 싣습니다(본문·출처가 같아도 제목이 다르면 제안을 만듦). 수락하면 제목을 바꾸고 항상 새 버전을 만듭니다. 모든 새 버전은 `metadata_json["title"]`에 당시 제목을 남기고 롤백은 대상 버전의 제목으로 되돌리며, 제목을 남기기 전 버전은 그 뒤 처음 수락한 Compaction 제안의 `before_title`(없으면 현재 제목)을 씁니다. 제목 필드가 없는 예전 제안은 수락해도 제목을 바꾸지 않습니다. `schema_id`를 주지 않으면(수동 실행·자동 실행·원문 삭제 재구성 모두) 현재 버전 스키마와 같은 이름의 최신 revision을 씁니다. 그래서 온보딩은 가져오기마다 `날짜형 · 12/21 15:40`처럼 KST 시각을 붙인 새 이름으로 스키마를 만들어, 같은 이름의 revision이 같은 스키마의 편집본만 뜻하게 합니다.
5. **타입 안전 스키마**: `Proposal.candidate_json`은 `wiki/proposals.py`의 `SentencePatchCandidate | CompactionCandidate` Pydantic discriminated union으로 검증·역직렬화합니다.
6. **원문 변경 추적 · 부분 실패 복구 · 중복 정리**: 이번 실행에서 처리한 v2 이상 원문의 이전 버전 문단을 현재 위키가 인용하는데, 그 문단 본문(공백 정규화)이 새 버전에 없으면(문단 수정·삭제) 그 문서마다 실행 끝(모든 `add` 반영 뒤)에 4의 재구성 제안을 1건 만듭니다. 새 문단이 없고 문단만 지운 v2도 같습니다. 이전 실행에서 재구성이 실패했거나 선행 컴파일로 처리됨 표시만 남아 여전히 구버전 원문을 인용 중인 문서도 다음 실행에서 자동 재시도합니다. 단, 대기 `compaction` 제안이 있거나 문서의 현재 버전에서 이미 만든 `compaction` 제안이 있으면(거절 포함) 다시 만들지 않습니다. 재구성 제안이 만들어지면 같은 문서·같은 `source_version_id`에서 나온 대기 `conflict`·`delete`·`user_edited` 제안은 `rejected`로 닫아 중복을 없앱니다. 이 재구성을 누적 임계값 재구성보다 먼저 하므로 같은 문서에 두 번 만들지 않습니다.
   - **근거가 사라진 문서 바로 숨김 (`hide_dreaming_orphan`)**: 대상 문서의 연결 청크(4)가 하나도 남지 않으면(유일 근거 원문의 인용 문단이 모두 지워짐) 재구성 제안 대신 원문 삭제의 `hide`(§4.4-4)와 같이 바로 숨깁니다. 대기 제안을 `rejected`로 닫고 본문이 빈 새 버전(`author_type: "llm"`, `metadata_json`: `category`·`title`·`dreaming_orphan: true`·`source_title`)을 만들며 과거 버전은 남습니다. 같은 slug의 새 문서를 Dreaming이 만들면 컴파일과 같이 새 버전이 붙어 다시 보입니다.
   - **숨기지 않고 검토로**: ① 인용한 원문의 가장 새 처리 버전이 인용한 버전과 같은 문단을 하나도 갖지 않으면(로그인·오류 화면을 `200`으로 받은 수집이나 전면 개정과 실제 삭제를 구별할 수 없음), 또는 ② 이력에 사용자가 만든 버전(`user`·`rollback`)이 있으면 기존 빈 본문 재구성 제안(§4.4-3)으로 넘깁니다. ③ 같은 원문 버전에서 이 문서의 문장을 고치는 `replace` 제안이 대기 중이면 근거가 바뀐 것이라 숨기지도 빈 본문 제안을 만들지도 않고 그 제안의 결정을 기다립니다.
   - **사용자 결정**: 화면은 앱을 열 때와 수동 Dreaming이 끝났을 때만 `GET /api/wiki/orphans/`를 부르고(폴링 없음), 숨기기 전 본문 → 빈 문서 Diff와 버전 기록 링크(`/wiki/:slug/history?page_id=…`, 숨긴 문서도 롤백 가능)를 보여 줍니다. `purge`는 §4.4-4 `purge`와 같이 문서·이력·제안과 그 문서를 인용한 `chat_log`를 지우고, 그 이력만 인용하던 숨긴 원문(`archived_at`)의 행도 지운 뒤 같은 DB 정리를 합니다(숨기지 않은 원문은 건드리지 않음). `keep_hidden`은 `dreaming_orphan`이 없는 빈 확인 버전(`author_type: "user"`)을 더해 다시 묻지 않습니다. 고르지 않으면 다음에 다시 묻고, 숨긴 문서에 사용자가 다시 저장하거나 숨김 버전으로 롤백하면 `dreaming_orphan`을 떼어 결정한 것으로 봅니다.
   - **근거가 돌아오면 복원 제안**: 결정 대기인 숨긴 문서의 숨기기 전 인용이 Dreaming이 처리한 원문에 다시 이어지면(연결 청크(4)가 있음) 그 청크만으로 다시 구성한 compaction 제안을 만듭니다. 근거가 일부만 돌아왔을 때 근거 없는 문장이 다시 보이지 않도록 자동으로 되살리지 않습니다. 제안이 대기 중인 동안 고아 정리 목록에서 빠지고, 거절하면 다시 나오며 같은 제안을 다시 만들지 않습니다. 원문이 예전 내용과 똑같이 되돌아가면 수집이 새 버전을 만들지 않아(`(document, content_hash)` 유일) 이 경로가 시작되지 않습니다.

### 4.3 RAG 챗봇 보류 관문 (`search_rag/chatbot.py`)
1. **1차 관문(`_passes_score_gate`)**: `keyword` 또는 폴백 시 `keyword_score >= RAG_SCORE_THRESHOLD_KEYWORD`; `vector`/`hybrid` 시 상위 3건의 최대 `vector_score >= RAG_SCORE_THRESHOLD_VECTOR`(또는 `hybrid`에서 `keyword_score >= 1.5 * RAG_SCORE_THRESHOLD_KEYWORD`).
2. **2차 관문**: 답변 LLM(`LlmChatAnswer`)이 본문에 유효한 `[n]` 인용 번호를 하나도 달지 않으면 보류 문구(`"현재 위키에서 근거를 찾지 못했습니다."`)와 빈 `citations`를 저장·반환합니다. `insufficient=true`이면 아래 원문 드릴다운을 한 번 거치고, 드릴다운도 통과하지 못하면 같은 보류입니다.
3. **원문 드릴다운(`_drilldown`)**: 1차 관문을 통과하고 답변 LLM이 `insufficient=true`를 냈을 때 한 번만 실행합니다. 근거 섹션 중 현재 버전(`version_no == current_version_no`)인 hit의 `WikiCitation`에 연결된 원문 청크를 `id` 순서로 중복 없이 모아, 본문 합계가 4,000자를 넘는 청크에서 멈춥니다. 첫 청크가 4,000자를 넘거나 청크가 없으면 보류합니다. LLM(`LlmDrilldownAnswer`)은 청크 id와 인용 구간(`source_chunk_id`, `quote_text`)을 내고, 답에 쓰인 `[n]`마다 그 인용의 청크가 이번에 보낸 청크인지와 `quote_text`가 §4.1-2와 같은 정규화로 청크 본문에 있는지(`match_quote`)를 다시 검증해 원문 슬라이스로 바꿔 싣습니다. `insufficient=true`, 유효한 `[n]` 없음, 모르는 청크 id, 인용 불일치 중 하나라도 있으면 보류합니다. 드릴다운은 위키가 인용한 원문 청크 본문을 질문 시점에 LLM 공급자로 보냅니다(위키 섹션만 보내는 일반 답변과 다름). 삭제해 숨긴 원문(`archived_at`)의 청크는 재구성 제안을 수락하기 전이라도 읽지 않습니다(§4.4).

### 4.4 원문 삭제 (`collector/services.py` `delete_source` · `wiki/compaction.py`)
과거 `SourceVersion`·`SourceChunk`·`WikiVersion`·`WikiCitation`은 고치거나 지우지 않고, `WikiCitation.source_chunk`의 `NOT NULL` + `PROTECT`도 그대로 둡니다. 그래서 위키가 한 번이라도 인용한 원문은 행을 지우지 않고 `source_document.archived_at`으로 숨깁니다. 원문 삭제에서 이력을 지우는 경우는 사용자가 고른 완전 삭제(4번 `purge`)뿐입니다. 대기·실행 중인 `compile`·`dreaming`·`compact` Job이 있으면 인용 여부와 관계없이 `409 JOB_IN_PROGRESS`입니다(버려진 Job은 `wiki/jobs.py`의 기준 시간으로 걸러 세지 않음). 실행 중인 작업은 시작할 때 읽은 청크로 인용을 쓰므로, 그 사이에 지우면 저장이 실패하고 숨기면 숨긴 원문이 새 현재 버전에 다시 인용됩니다.
1. **미인용 원문(어떤 `WikiCitation`도 가리키지 않음)**: 이 원문의 청크를 인용하거나 이 원문 버전에서 나온 `pending` 제안(`SentencePatchCandidate`·`CompactionCandidate`)을 `rejected`로 닫고 `SourceChunk` → `SourceVersion` → `SourceDocument`를 지운 뒤 `200 {"result": "deleted", "orphan_pages": 0}`를 반환합니다.
2. **인용된 원문**: 같은 `pending` 제안을 `rejected`로 닫고 `archived_at`을 찍습니다. 현재 버전(`current_version_no`)이 이 원문을 인용하는 문서는 숨긴 원문을 뺀 연결 청크(`linked_source_chunks`)가 남은 문서(재구성 대상)와 남지 않은 문서(고아)로 나눕니다. 고아는 같은 트랜잭션에서 요청의 `orphans`(`hide` 기본 | `purge`)대로 처리하고(4번) 그 수를 `orphan_pages`로 돌려줍니다. 재구성 대상이 없으면 `200 {"result": "archived", "orphan_pages": n}`로 끝납니다(LLM 호출 없음).
3. **재구성 대상이 있음**: `202 {"result": "archived", "orphan_pages", "job_id", "job_type": "compact", "status"}`를 반환하고, Job이 재구성 대상 문서마다 §4.2-4의 Compaction을 그대로 거쳐(출처 검증 포함) `Proposal(reason="compaction", op="compact")` 1건을 만듭니다. `result_summary`는 `{"wiki_page_ids", "proposals_created", "failed_pages": [{"slug", "error_code"}]}`이고, 실패한 문서는 `failed_pages`에 남긴 채 나머지를 계속합니다. 실패했거나 제안이 거절·기준 버전 불일치로 쓸 수 없게 된 문서는 해당 문서에서 Compaction(`POST /api/wiki/pages/{page_id}/compact/`)을 다시 실행하면 같은 규칙으로 제안을 다시 만듭니다. 현재 버전의 인용이 모두 숨긴 원문인 문서(이 규칙 이전에 남은 문서)는 Compaction이 본문이 빈(`after_body_md: ""`, `sentences: []`, `citations: []`) 제안을 만들고, 수락하면 4번 `hide`와 같이 목록에서 빠집니다.
4. **고아 문서 처리**: LLM 결과가 아니라 사용자 요청의 직접 결과라 제안을 거치지 않고 바로 반영합니다(AGENTS.md §6.4 예외). `user_edited` 문서도 같습니다.
   - `hide`(기본): 그 문서의 대기 제안을 모두 `rejected`로 닫고, 본문이 빈 새 버전(`author_type: "user"`, 문장·인용 없음, `metadata_json`은 `category`와 당시 `title`만 유지)을 만듭니다. 과거 버전과 인용(직접 쓴 메모 포함)은 그대로 남습니다. 커밋 뒤 재색인으로 검색 색인에서 빠져 검색·RAG 1차 답변·원문 드릴다운에 쓰이지 않고, 목록은 현재 본문이 빈 문서를 싣지 않습니다(상세 API는 `200`). 직접 편집은 빈 본문을 받지 않으므로(`400`) 이 경로로만 숨겨집니다. 같은 slug로 새 원문을 컴파일하면 새 버전이 붙어 다시 보입니다.
   - `purge`: 문서의 제안(상태 무관) → 모든 버전의 인용 → 버전 → 문서 순으로 지우고, 그 문서를 인용한 `chat_log`도 지웁니다. 그 뒤 이 원문과, 지운 문서의 이력이 인용하던 앞서 숨긴 원문 중 `WikiCitation`이 다른 문서의 과거 버전까지 포함해 하나도 남지 않은 원문은 그 원문을 인용하거나 그 원문 버전에서 나온 제안(상태 무관)과 원문 행(청크 → 버전 → 문서)을 지웁니다. 이 원문이 지워지면 `result: "deleted"`, 남아 있으면 숨김(`archived`)입니다. 미인용 원문을 `purge`로 지울 때도(1번) 제안은 거절하지 않고 지웁니다. SQLite는 커밋 뒤 `VACUUM`으로 빈 페이지(이 기능 전에 지운 행 포함)를 버리고 `wal_checkpoint(TRUNCATE)`로 WAL을 비웁니다(읽는 연결이 있으면 busy라 0.1초 간격 10회 다시 하고, 계속 busy거나 실패하면 경고 로그만 남김). 검색 색인은 문서 섹션이 지워지고 새 섹션이 없을 때 FTS5 `optimize`(삭제 표시 세그먼트의 토큰 병합) → `VACUUM` → 같은 체크포인트를 합니다.
   - 숨긴 문서는 목록과 함께 컴파일·Compaction의 자동 링크 대상(`visible_pages`)과 Vault 내보내기에서도 빠집니다. 원문은 한 번 숨기면 다시 삭제할 수 없으므로(`404`) `hide`로 처리한 문서를 나중에 `purge`로 바꿀 수 없습니다.
   - 완전 삭제가 지우지 못하는 것: 원문 행이 남는 경우 그 원문의 청크와 그것을 인용한 다른 문서의 과거 버전, 숨김 버전과 재구성 제안의 `change_summary`에 적힌 삭제한 원문 제목, `job.result_summary`의 slug·제목, 업로드 미디어 파일, 이미 LLM·임베딩 공급자로 보낸 사본, 내보내기 파일·OS 백업, PostgreSQL·Elasticsearch에서 지운 행(각각 `VACUUM`·세그먼트 병합 전까지). 행을 지운 원문은 다시 수집하면 새 원문으로 들어옵니다(7번).
5. **제안 수락 후 최종 반영**: 재구성 제안은 자동 반영하지 않습니다(§4.2-4, `user_edited` 보호 포함). 재구성 대상 문서의 본문과 검색 색인은 사용자가 제안을 수락해 새 `WikiVersion`이 생길 때 함께 바뀌며, 그 전까지 현재 위키와 검색 결과에는 숨긴 원문에서 나온 문장이 남습니다.
6. **숨김 원문 가드**: 원문 목록, 컴파일 입력(`load_sources`, 요청 검증은 `400 INVALID`), Dreaming 대상 선정, Compaction 입력(`linked_source_chunks`), 원문 드릴다운에서 뺍니다. 숨긴 원문을 인용한 버전으로의 롤백은 `409 SOURCE_ARCHIVED`입니다.
7. **재수집**: 숨긴 원문은 되살리지 않습니다(복원 기능 없음). Notion은 그 페이지를 저장하지 않되 하위 페이지 탐색은 계속하고, 선택 수집에서는 `skipped_page_ids`에 포함합니다. 재귀 수집에서 하위가 없는 루트면 Job이 `SOURCE_ARCHIVED`로 실패합니다. 로컬 폴더는 `excluded`(`reason: "archived"`)로 세고, 단건 업로드는 `409 SOURCE_ARCHIVED`입니다. 행을 지운 원문(미인용 삭제·완전 삭제)은 기록이 남지 않아 다시 수집하면 새 원문으로 들어옵니다.

### 4.5 Notion 요청 속도 제한 (`collector/`)
Notion API 요청(GET·POST 모두)은 프로세스 공용 리미터로 최소 0.38초 간격(약 초당 2.6회)으로 보냅니다. `429`는 `Retry-After`(최대 60초로 제한, +0.5초, 헤더가 없거나 해석할 수 없으면 2→4→8초)만큼 기다려 최대 3회 다시 시도하고, 기다릴 시간이 남은 데드라인을 넘으면 기다리지 않고 바로 `NotionUpstreamError`로 끝냅니다. 한도는 프로세스 전체가 함께 쓰므로, 받은 대기 시간만큼 다른 Notion 요청도 함께 미룹니다(포기한 요청 포함). 데드라인은 미리보기 요청당 20초, 페이지 블록 수집 90초, 수집 Job 안 하위 페이지 preflight 90초입니다.

### 4.6 관심 토픽 자동 수집 (`collector/topic/services.py`)
DB가 기준이고 토픽 폴더의 `.md` 파일은 DB에서 언제든 다시 만들 수 있는 사본입니다. `collect_active_topics(*, topic_ids=None) -> dict`는 활성 토픽마다 1~3을 하고 마지막에 4를 한 번 합니다(한 프로세스 안에서 한 번에 하나). LLM·임베딩을 부르지 않으며, 새 버전은 다음 Dreaming(`select_sources`)이 처리합니다.
1. **피드**: `safe_fetch_bytes`(SSRF 검증, 2MiB, 30초)로 받아 표준 `xml.etree.ElementTree`로 읽습니다. `arxiv`는 `export.arxiv.org/api/query`(`all:"키워드"`, 최근 갱신순 50건, Atom), `news`는 Google News RSS 검색(`hl=ko`), `rss`는 토픽의 `feed_url`(RSS 2.0 또는 Atom)입니다. 표준 파서가 읽지 못하는 EUC-KR·CP949 피드는 지원하지 않습니다.
2. **글 정체성과 본문**: `external_id`는 arXiv면 버전을 뗀 `arxiv:<id>`(개정판은 같은 문서의 새 버전), 그 밖은 정규화한 링크(스킴·호스트 소문자, 프래그먼트와 `utm_*` 제거, 255자를 넘으면 `sha256:<해시>`)입니다. http(s) 링크(arXiv는 id)가 없는 항목은 건너뜁니다. 본문(`body_md`)은 제목·원문 링크·발행일·arXiv 저자·요약이고, 토픽·채널을 넣지 않아 여러 토픽이 찾은 같은 글이 문서 하나가 됩니다(처음 저장한 토픽이 `topic_id`). 인용 근거인 청크는 요약(없으면 제목)만으로 만듭니다. HTML로 오는 요약만 태그를 벗기고 그 밖의 `<`는 글자로 둡니다(arXiv 초록의 `$p<q$`).
3. **항목 저장과 워터마크(`last_collected_at`)**: `exclude_rules`는 쉼표·줄바꿈으로 나눈 단어이고, 제목이나 요약에 들어 있으면(대소문자 무시) 받지 않습니다. 이미 아는 글은 날짜와 관계없이 해시를 비교해 달라졌을 때만 새 `version_no`를 만듭니다. 처음 보는 글은 `last_collected_at` 7일 전 이후 글(날짜 없음 포함)을 최신순으로 토픽당 20건까지 받습니다. 7일을 겹쳐 읽는 이유는 arXiv가 제출 뒤 공개까지 사흘 넘게 걸려(실측 83시간) 매일 수집해도 새 논문이 워터마크보다 이르기 때문입니다. 숨긴 원문은 되살리지 않습니다(§4.4-7). 모든 항목을 저장했을 때만 워터마크를 피드 조회 시작 시각으로 옮기며, 실패한 토픽은 다음 실행이 같은 구간을 다시 읽습니다.
4. **`.md` 사본 동기화**: 숨기지 않은 `topic_auto` 원문 전부를 대조하므로, 저장과 파일 쓰기 사이에 종료돼도 다음 수집이 고칩니다. 폴더는 `TOPIC_MARKDOWN_ROOT`이고 비어 있으면 `SQLITE_PATH` 옆 `topics/`(데스크톱은 앱 데이터 `Wikify/topics/`)입니다. 파일 이름은 첫 버전의 제목(경로 구분자·예약·제어 문자 제거, 50자)과 `external_id` SHA-256 앞 12자리로 정해 실행마다 같습니다. 파일이 그 원문의 최신 버전이면 `unchanged`, 없으면 `created`, 예전 버전이면 `updated`로 임시 파일에 쓰고 `os.replace`로 바꿉니다. 어떤 버전과도 다르면 사용자가 고친 파일로 보고 덮어쓰지 않고(`modified`), 읽기·쓰기 오류와 폴더 밖을 가리키는 링크는 `failed`입니다. 파일 오류는 워터마크를 막지 않습니다.
5. **결과 요약(`result_summary`)**: `versions_created`, `topics`(토픽마다 `topic_id`, `status`: `succeeded`|`failed`, `error_code`, `created`, `updated`, `unchanged`, 상한을 넘어 받지 않은 새 글 수 `capped`, `possible_gap`), `topics_failed`(실패한 토픽 ID), `files`(4의 다섯 가지 수). `possible_gap: {"from": 워터마크, "to"}`는 피드의 가장 오래된 글이 워터마크보다 새로워 그 사이 글이 빠졌을 수 있다는 뜻입니다. 토픽 하나의 실패는 요약에 남기고 다음 토픽을 계속합니다.
6. **한계**: 위키가 인용하지 않은 글을 지우거나 완전 삭제하면 행이 남지 않아(§4.4-7), 7일 안의 글과 날짜 없는 글은 다음 수집에서 다시 들어옵니다. 예전 본문으로 되돌아간 글(A→B→A)은 새 버전을 만들지 않아 최신은 B로 남습니다. 상한에 걸린 글은 7일 안에 있는 동안만 다음 실행이 이어 받습니다. 뉴스 링크는 Google 리다이렉트 주소라 RSS로 받은 같은 기사와 합쳐지지 않습니다. 원문을 지워도 `.md` 파일은 지우지 않습니다.
