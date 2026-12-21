# 실행 계획 (`docs/PLAN.md`)

> 로컬 단독 실행(SQLite WAL + FTS5·numpy 검색 + Django + Vue 3, 비교용 PostgreSQL 16 + Elasticsearch 8.15 Nori) 기반 AI·데이터 파이프라인과 **MVP 1(`v0.1.0` 완료)** 현황 및 **MVP 2(`M6~M8`: 오버엔지니어링 배제 · 비교 실험 근거화)** 로드맵입니다.

---

## 1. 현재 완료 상태 (2026-12-17 기준, `v0.1.0` Pre-release)

- **백엔드 코어 ([`backend/wiki/`](../backend/wiki/), [`backend/collector/`](../backend/collector/))**:
  - 불변 원문(`SourceVersion`)·위키(`WikiVersion`, `WikiCitation`) 이중 수정 차단, 동시 편집 `409` 낙관적 잠금, `ThreadPoolExecutor` + advisory lock 기반 `Job` 엔진 구현 완료.
  - LLM Compile(4단 코드 출처 검증 + 1회 수리), Dreaming(문장 단위 증분 패치 + `add`/Proposal 분기 + 토큰 스코핑), Compaction(연결 청크 기반 재구성 + Diff 승인), `Proposal.candidate_json` Pydantic discriminated union([`proposals.py`](../backend/wiki/proposals.py)) 구현 및 `gpt-6-sol`·`gpt-6-luna` 실키 E2E 검증 완료.
  - Notion·URL·PDF·텍스트·로컬 `.md` 수집 완료(Notion `last_edited_time` 증분 스킵, Markdown 표, `child_page` 재귀 개별 문서 수집 포함).
- **검색·로컬 임베딩·RAG ([`backend/search_rag/`](../backend/search_rag/))**:
  - ES `wiki_sections`(Nori + 768차원 cosine `dense_vector` + Python RRF `k=60`), 색인 `_meta` 불일치 503 감지, 2단계 RAG 보류 관문 구현 완료.
  - PyTorch 없는 **`Qwen3-Embedding-0.6B`(ONNX Runtime CPU INT8)** 로컬 임베딩 내장 완료: `eval_search` 10문항에서 `ES+GMS`와 동일하게 `hybrid` Hit@3 **`8/8`** · 보류 **`2/2`** 유지, 평균 지연 **`~610ms → ~64ms`** 단축 및 오프라인 검색 실측 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §3.3).
- **데스크톱 앱·UI·배포 (`src-tauri/`, `frontend/`, `.github/workflows/`)**:
  - Vue 3 문서 중심 데스크톱 UI 리디자인, 첫 실행 온보딩, 앱 아이콘, 50건 초과 페이지네이션(`apiAll`) 적용.
  - Tauri v2 + Django Sidecar(`PyInstaller`) 패키징, 로컬 Docker PG/ES 자동 기동, OS Keychain 키 저장, 네이티브 폴더 선택기, 종료 후 고아 프로세스 0건을 **macOS arm64** 및 **Windows 11 x64**에서 실측 검증 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §7~§8).
  - GitHub Actions CI(4잡) 및 3-OS CD 구성 완료, GitHub Pre-release **`v0.1.0`**(`Wikify_0.1.0_aarch64.dmg`, `Wikify_0.1.0_x64-setup.exe`, `Wikify_0.1.0_amd64.deb` + `SHA256SUMS-*.txt`) 발행 완료.

---

## 2. 아키텍처 전환 전략 (MVP 1 → MVP 2)

- **MVP 1 (`v0.1.0` 완료 — 방식 A)**: 검증된 **PostgreSQL 16 + Elasticsearch 8.15.3(Nori)** Docker 2컨테이너를 유지하고, **Tauri v2 데스크톱 앱**이 Docker 자동 기동 + Django Sidecar + `Qwen3-Embedding-0.6B` 로컬 임베딩 + Vue 3 WebView를 실행합니다.
- **MVP 2 (12/18 이후 — Docker 0% 완전 스탠드얼론 & 실측 기반 고도화)**:
  - 데스크톱 배포 기본값을 **SQLite3(WAL)** + **`FTS5 + numpy 코사인`**으로 전환해 Docker 의존성을 100% 제거합니다. 단, [`search_rag/contracts.py`](../backend/search_rag/contracts.py) 뒤의 `SEARCH_BACKEND=sqlite | elasticsearch` 선택 스위치는 유지해 ES 대비 정량 비교와 재현성을 보존합니다.
  - 외부 클라우드 서버(Azure VM)나 상시 백그라운드 데몬을 얹지 않고, **면접에서 전체 구조와 의사결정 근거를 직접 설명할 수 있는 3개 축(`M6 · M7 · M8`)**에만 집중합니다.

---

## 3. MVP 1 구현 완료 내역 (M1~M5, `v0.1.0`)

| 마일스톤 | 작업 범위 | 완료 기준 / 검증 결과 |
| --- | --- | --- |
| **M1. 백엔드 코어 실키 E2E 완결** ✅ 완료 | • `USE_MOCK_LLM=false` 원문 업로드(텍스트·URL·PDF·로컬 `.md`) → Compile → Dreaming → Compaction Diff 승인 실전 검증<br>• 원문·위키·제안 목록 50건 초과 페이지네이션(`apiAll`)<br>• `es_client.py` `embed_documents()` / `embed_query()` 분리 및 `_meta` 503 감지 | • `gpt-6-sol`·`gpt-6-luna` 실키 E2E 및 컴파일 통과율 실측 기록 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §5, PR #57) |
| **M2. Notion API 증분·하위 페이지 수집** ✅ 완료 | • [`notion.py`](../backend/collector/ingest/notion.py) `last_edited_time` 기반 미변경 페이지 스킵, Markdown 표 변환, `401`/`403`·`404` 안내 분리<br>• `child_page`·`child_database` 행 재귀 개별 `SourceDocument` 수집(깊이 0~3 · 개수 상한 없음, 본문·하위 페이지 없는 단순 DB 행 제외) | • 회귀 테스트 및 실토큰 수집 검증 완료 (PR #58 · PR #62) |
| **M3. 로컬 임베딩(`Qwen3-Embedding-0.6B`) 내장** ✅ 완료 | • `EMBEDDING_BACKEND=api \| local` 추가(기본 `api`), ONNX Runtime CPU `INT8`(613MB) 단일 런타임 연동<br>• last-token pooling, MRL 768차원 정규화, 질의 전용 instruction prefix, `download_embedding_model` + SHA-256 검증(미다운로드 시 키워드 폴백) | • `eval_search` 10문항 **`ES+GMS` vs `ES+Qwen3-0.6B`**: 둘 다 `hybrid` Hit@3 `8/8` · 보류 `2/2`, 평균 지연 `~610ms → ~64ms`, `RAG_SCORE_THRESHOLD_VECTOR` `0.735`(local) 재보정 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §3.3, PR #59) |
| **M4 + M4.5. Tauri v2 데스크톱 셸 & UI 리디자인** ✅ 완료 | • Tauri v2 + `PyInstaller(--onedir)` sidecar, Docker PG/ES 자동 기동/안내 UI, `127.0.0.1` 임의 포트 + 로컬 토큰 인증, 종료 시 고아 프로세스 회수<br>• OS Keychain API 키 설정 UI, 앱 데이터 폴더 통일, 네이티브 폴더 선택기, 문서 중심 UI 리디자인 · 앱 아이콘 · 첫 실행 온보딩 | • macOS arm64 실측: 기동·토큰 `401`·ES 자동 기동·Keychain·폴더 선택·Docker 중지 안내·종료 후 고아 0건 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §7, PR #60 · PR #61) |
| **M5. 3-OS 빌드 & 데모 패키징** ✅ 완료 | • GitHub Actions 3-OS 매트릭스(`cd-release.yml`) 및 미서명 실행 안내([`README.md`](../README.md#미서명-데스크톱-데모-실행-m5))<br>• macOS·Windows 11 실구동 이슈 수정(`tokenizers<1`, Windows UTF-8·`CREATE_NO_WINDOW`·부모 핸들 감시·WebView2 multipart) 및 **`v0.1.0` Pre-release**(`.dmg` · `.exe` · `.deb`) 발행 | • 3-OS 설치파일 SHA-256 일치, macOS·Windows 11 클린 스모크(설치 → 키 → Qwen3 → 수집 → 컴파일 → Dreaming → 오프라인 검색 → RAG → 종료 고아 0건) 실측 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §8, PR #63) |

---

## 4. MVP 2 개선 계획 (12/18 이후, `M6~M8`)

> **공통 완료 원칙 (선기준 · 비교 실험 → 근거 문서화)**: 각 실험을 실행하기 전에 해당 ADR(`docs/adr/0006~0008`)에 **채택/기각 통과 기준을 먼저 명시**한 뒤, 대안 간 또는 변경 전·후 비교 실험을 직접 실측해 [`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md)에 수치로 남기고 **제약 → 대안 비교 → 실측 결과 → 채택 이유·트레이드오프**를 [`docs/adr/`](adr/)에 확정해야 마일스톤 완료로 인정합니다.

| 마일스톤 | 작업 범위 (최소 변경 · 설명 가능 범위) | 필수 비교 실험 & 근거 문서 (완료 기준) |
| --- | --- | --- |
| **M6. Docker 완전 제거 & 검색 엔진 3조합 비교** ✅ 채택 (Docker 미설치 PC 미확인) | • **SoT 전환 (`DB=sqlite`)**: [`wiki/services.py`](../backend/wiki/services.py)의 PostgreSQL 전용 `.distinct("document_id")`를 SQLite·PG 공용 표준 상관 서브쿼리로 교체(+ SQLite Dreaming 회귀 테스트). `PRAGMA journal_mode=WAL` + Django 5.2 SQLite `transaction_mode="IMMEDIATE"` 짧은 쓰기 트랜잭션(+ 필요 시 프로세스 락)으로 `pg_advisory_xact_lock`·`select_for_update()` 추상화(불변 이력·`409` 동시편집 보호 유지, 병렬 저장 경합 테스트 추가: 2건 동시 저장 → 1건 성공·1건 `409`, 중복 `Job` 0건)<br>• **검색 전환 (`SEARCH_BACKEND=sqlite`)**: [`contracts.py`](../backend/search_rag/contracts.py) 내부에 Python 표준 `sqlite3` FTS5 BM25 + `float32 BLOB` + `numpy` 코사인 + 기존 Python RRF(`k=60`) 추가(추가 C 확장 없음). 2글자 한·영 토큰 검색 누락 방지(`trigram` 단독 시 `"검색"`·`"AI"` 0건 문제 대응), SQLite FTS5 음수 `bm25()` 점수 부호 반전(`-bm25`), `numpy` 코사인(`[-1, 1]`)→`[0, 1]` 정규화(`(1 + cos) / 2`) 또는 백엔드별 임계값 분리 반영<br>• **데스크톱 번들 경량화**: `tauri.conf.json`·부팅 로직에서 Docker 의존성 제거 및 기본값 `DB=sqlite`·`SEARCH_BACKEND=sqlite` 전환(`SEARCH_BACKEND=elasticsearch`는 비교·개발 옵션으로 유지) | • **비교 실험**: 동일 데모 시드·`eval_search` 10문항 기준 **`PG+ES(GMS)` vs `PG+ES(Qwen3)` vs `SQLite(FTS5+numpy, Qwen3)`** 3조합 실측 (Hit@3 · 보류율 · 평균 검색 지연 · 콜드 부팅 시간 · 유휴 RAM · 설치 의존성) + 보류 임계값 재보정 + 실번들·Windows·병렬 쓰기 경합 검증 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md))<br>• **근거 문서**: `docs/adr/0006-sqlite-standalone-migration.md` 작성 (채택/기각 선기준 명시, Docker/ES → SQLite 전환 근거, FTS5 토크나이저 비교 결과, 트레이드오프)<br>• Docker 미설치 클린 환경 더블클릭 1회 기동 · 오프라인 검색(로컬 임베딩 모델 다운로드 이후) + 온라인 LLM 답변 생성 통과<br>• **결과 (2026-12-18)**: ADR 0006 6개 기준 모두 충족해 채택. `hybrid` Hit@3 `8/8`·Gate `7/8`·Refusal `2/2`(②와 같음), 평균 `48~67 ms`, 콜드 부팅 `14.6 → 3.9 s`, 유휴 RAM `~1,701 → ~701 MiB`, 경합 20/20, Docker 정지 상태 실번들 기동·오프라인 검색·온라인 답변 통과. Windows 11 실기기(Docker 설치·정지 상태)에서도 설치·기동·로컬 검색·온라인 답변·동시 쓰기 통과. Docker 미설치 PC는 미확인 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §9) |
| **M7. 검색·RAG 품질 고도화 & Gold vs Bronze 증명** ✅ 실측 판정 (단계 1·2 기각, 코드 제거 완료) | • **쓰기 시점 별칭(`aliases`) + 적응형 가중치 RRF (`0ms`)**: 컴파일 시 문서별 한영 약어/별칭 3~5개를 함께 색인하고, 숫자·코드 질의는 키워드 가중치↑ / 의역·영문 질의는 벡터 가중치↑<br>• *(기각·코드 제거)* **후속 턴 한정 질의 재작성 (무상태 최근 2~3턴 `history`)**: DB 대화방/세션 모델 없이 [`SPEC.md`](SPEC.md)와 함께 `POST /api/chat/`에 선택 필드 `history`(최근 2~3턴)만 추가. 앱 열 때 자동 로드되는 과거 `ChatLog`와 보류 응답은 `history`에서 제외하고 [`ChatPanel.vue`](../frontend/src/components/ChatPanel.vue)에 `새 대화` 버튼 제공. `history`가 비면 재작성 생략(`0ms`), 이미 완결됐거나 주제가 바뀐 질문은 원문 유지, `history`는 검색 전 질의 재작성에만 사용(최종 답변 생성·출처 검증은 검색된 위키 섹션만 근거로 수행)<br>• **2단 원문 드릴다운 RAG (`Wiki → SourceChunk`)**: 1차 검색 점수 관문을 통과했으나 2차 답변 LLM이 위키 요약만으로 `insufficient=true`를 반환한 경우에만 실행. 현재 승인된 위키 섹션의 `WikiCitation` FK에 실제 연결된 `SourceChunk`만 재조회해 `source_chunk_id` + `quote_text` 코드 재검증을 거치며, 검증 실패 시 `"현재 위키에서 근거를 찾지 못했습니다."`로 보류<br>• *(실증 조건부)* M6·M7 실측에서 보류 마진이 실제로 부족할 때만 경량 Reranker를 별도 검토(사전 도입 금지) | • **비교 실험 ① (기능별 증분 실측)**: 기존 `eval_search` 10문항(`8+2`)은 회귀 점검용으로 두고, **별도 독립 정답 질문 세트**·**동일 입력 토큰 예산**에서 `기준선` → `+aliases/적응형 RRF` → `+무상태 history Rewrite` → `+2단 드릴다운` 순으로 일반·후속·주제전환·세부 수치 질의의 Hit@3 · 오보류율 · 주제 전환 오염률 · 세부 수치 정답률 · 추가 지연 실측<br>• **비교 실험 ② (`Gold` vs `Bronze` vs `Gold+드릴다운`)**: 동일 원문(보강·충돌·노이즈 포함)·동일 독립 질의·동일 입력 토큰 예산 기준 노이즈 혼입률 · 상충 응답률 · Hit@3 · 오보류율 · 입력 토큰 수 실측 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md))<br>• **근거 문서**: `docs/adr/0007-rag-query-optimization-and-drilldown.md` 작성 (채택/기각 선기준 명시, HyDE·Multi-Query·세션 DB 기각 이유, 2단 드릴다운 검증 계약, Gold vs Bronze 실측 결론)<br>• **결과 (2026-12-18 첫 실측 → 2026-12-19 최종 코드 재측정)**: 평가 세트 56문항·`gpt-6-sol`·SQLite+Qwen3. 첫 실측 `eval_rag` 1회(LLM `270`회)에서 단계 1 `+aliases/적응형 RRF`는 B·C·D Hit@3 `12 → 13/18`(+1)로 기준(+2) 미달이라 **기각**(`별칭만`·`가중치만` 각각도 기각, 코드 제거 완료). 단계 1 코드를 지운 최종 코드(`87b45fc`)로 다시 1회(LLM `226`회, Run 누계 `507`회) 재서 판정: 단계 2 `+history Rewrite`는 E Hit@3 `2 → 4/6`(+2)로 기준(+3) 미달이라 **기각**(F 오염 `0/6`, `87b45fc`로 잰 뒤 코드에서 지움. `새 대화` 버튼과 `session_id`는 남김), 단계 3 `+2단 드릴다운`은 G 정답 `0 → 5/6`, H 오답변 `0`, 인용 재검증 실패 `0`으로 **채택**. 실험 ②는 노이즈 혼입 `Gold` `0/44` vs `Bronze` `16/44`, 상충 `0/4` vs `0/4`(같음), I-노이즈 보류 `4/4` vs `0/4`로 §6 네 조건이 참이라 `Gold` 유지. 보류 마진이 겹치고 A~D 오보류 `4`문항이라 Reranker 검토는 남은 일. 회귀 `hybrid` Hit@3 `8/8`·Gate `7/8`·Refusal `2/2`, `pytest` `508 passed` ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md) §10, ADR 0007 §9) |
| **M8. AX 온보딩 · 통합 설정 · 속도 · 테마 · Markdown 내보내기** 구현 완료 · 일부 실측 보류 ([검증 §11](VERIFICATION_REPORT.md#11-m8-선택-수집과-데스크톱-ux)) | • **Notion 선조회 → 선택 수집**: 상위 페이지 URL 기준 `GET /v1/blocks/{id}/children` 트리 탐색으로 하위 페이지(`child_page`·`child_database` 행, 깊이 0~3 · 개수 상한 없음, 본문·하위 페이지 없는 단순 DB 행 제외)의 메타데이터(제목·계층 경로·수정시각·기수집 여부)만 먼저 조회(이미지 다운로드·DB 저장 0건). 기본값 전체 체크 UI에서 불필요한 문서만 체크 해제한 뒤 `[선택한 문서 가져오기]` 시 [`collector/services.py`](../backend/collector/services.py)의 자동 하위 재귀 수집을 끄고 체크된 페이지 ID만 본문 블록·이미지 전체 수집(미변경 페이지는 `last_edited_time` 증분 스킵 유지)<br>• **1-shot LLM 동적 스키마 추천 온보딩**: 날짜형/주제형 프리셋 제공, 주제형(동적 스키마) 선택 시 방금 체크해 가져온 문서의 제목·첫 문단·Notion 계층 경로만 읽는 1회 구조화 호출로 분류 트리 추천 → 확인/수정 후 바로 컴파일(대화형 챗봇 부활 금지)<br>• **통합 설정 UI & 3단계 기본값 복원**: 최소 핵심 설정만 유지 — OS Keychain(시크릿) + 앱 데이터 `settings.json`(일반 설정, 기본값과 diff만 저장)으로 분리. 기본 vs `고급 ▸` 분리, 항목별 `↺` · 섹션 복원 · 전체 초기화(키 유지 옵션), 임베딩 전환 시 `[지금 바로 재색인]` 1클릭 제공(§6 불변식은 잠금 유지)<br>• **체감 속도 & 크로스플랫폼 단축키**: `Mod+K`(macOS `⌘K` · Windows/Linux `Ctrl+K`) 즉시 검색(`~60ms`) + sidecar 기동 시 ONNX 백그라운드 워밍업. 핵심 단축키(`Mod+K`·`Mod+,`·`Mod+E`)는 설정(`settings.json`)에서 변경·기본값 복원 가능하며, 중복 충돌 감지 및 한글 IME·에디터 입력 중 오작동 방지 포함 *(SSE 토큰 스트리밍은 Tauri 응답 버퍼링 및 §6.6 출력 전 출처 검증과 충돌하므로 보류)*<br>• **테마 & 공유 내보내기**: [`wikify.css`](../frontend/src/styles/wikify.css) 토큰 기반 라이트/다크 테마(시스템 연동), 승인 위키와 출처를 단일 `.md` 또는 Markdown Vault `.zip`으로 내보내기(공유) | • **비교 실험 (전·후 실측)**: ① 상위 페이지 전체 즉시 수집 vs 상위 페이지 트리 메타데이터 선조회·체크 해제 후 선택 수집(HTTP 요청 수 · 이미지 다운로드 수 · 수집 시간 · 불필요 원문 유입 건수) ② 전체 본문 vs 제목·첫 문단·Notion 계층 경로 1-shot 스키마 추천(입력 토큰 · 지연) ③ 미워밍업 vs sidecar ONNX 백그라운드 워밍업(첫 질의 지연) + `Mod+K` 즉시 검색 지연 실측 ([`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md))<br>• **근거 문서**: `docs/adr/0008-local-settings-and-ax-ux.md` 작성 (채택/기각 선기준 명시, `POST /v1/search` 대비 루트 `blocks/{id}/children` 트리 탐색 채택 근거, `settings.json`+Keychain 선택 이유, 1-shot 온보딩·선택 수집 비교 근거, SSE 스트리밍 보류 사유)<br>• 라이트/다크 핵심 4화면 가독성 · 설정/단축키 변경·충돌 경고·기본값 복원(macOS/Win/Linux 매핑) · 선택 수집(체크한 페이지만 수집) · 내보낸 `.md`/`.zip` 출처 링크 정합성 실구동 확인 |

---

M8 검증 결과 — 합성 20페이지 중 10개 선택 시 신규 이미지 20 → 10건, 미선택 원문 유입 0건. 첫 health 응답 후 ONNX 워밍업은 유휴 조건에서 첫 검색 중앙값 810.9 → 387.0ms, Chrome Mod+K p95 19.1ms. Apple 온디바이스 추천 입력은 1,101 → 442토큰, 지연 중앙값은 4,089 → 1,823ms였다. 실제 Notion 서비스·외부 LLM 공급자·OS별 네이티브 검증은 남아 있다. [ADR 0008](adr/0008-local-settings-and-ax-ux.md)

## 5. 비목표 및 보류 (오버엔지니어링 방지)

- **인프라/운영 복잡도 차단**: 다중 사용자 중앙 호스팅 SaaS, Azure VM OAuth Secret Broker·24/7 공용 토픽 수집 서버, 로컬 Airflow·Redis·Celery 재도입, Tauri 자동 업데이터(Ed25519 배포 인프라).
- **불필요한 AI/에이전트·UX 복잡도 차단**: 상시 백그라운드 파일 감시·자동 스케줄러(수동 1클릭 Dreaming으로 제어·비용 예측성 유지), HyDE·Multi-Query·출처 검증 없는 웹검색 결과의 RAG 답변 혼합, 실시간 양방향 다중 기기 동기화·지식 그래프 시각화 UI, 챗봇 토큰 스트리밍(SSE — Tauri 응답 버퍼링 및 §6.6 출력 전 출처·보류 검증 규칙과 충돌), DB 기반 다중 대화방(세션) 관리(`chat_log.session_id` 표시만 둠).
