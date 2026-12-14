# 2. 기능과 화면 (F1202)
> 서비스 기획서의 한 절이다. 전체 목차와 표기 범례는 저장소 최상위 README.md에 있다.

표기는 README 범례를 따른다. MoSCoW 분류 기준과 단계별 요약은 1절(1.4), 과제 요소 이름은 1절(1.7), 컬럼 상세는 3절, 처리 흐름과 AI 호출 수는 4절, 요청·응답 예시는 5절에 있습니다. `DRn`은 6절(6.8) 결정 기록의 번호입니다. 현황은 2026-12-10 기준입니다.

## 2.1 기능 목록과 우선순위 (MoSCoW)

각 행은 화면 → API → 저장 데이터 → 만드는 작업 순서로 이어집니다. FR별 화면·API·데이터의 기준은 이 절입니다.

**Must: 반드시 만듦 (P0, 13건)**

| FR | 기능 | 화면 | API (`docs/SPEC.md` §7) | 저장 데이터 | 만드는 작업 | 현황 (12/10) |
| --- | --- | --- | --- | --- | --- | --- |
| FR-02 | Notion 수집 (+`last_edited` 증분, T19) | S02 | `POST /api/sources/notion/` → `GET /api/jobs/{job_id}/` → `GET /api/sources/` | `source_document`·`source_version`·`source_chunk`·`job` | 수집 Job(`collect`) | 미병합. `backend/collector/`에는 모델만 있고 수집 로직·뷰는 없음 [확인] |
| FR-03 | URL·PDF·텍스트 단건 입력과 중복 방지 | S02 | `POST /api/sources/upload/` | 위와 같음. `UNIQUE(document_id, content_hash)` | 수집 Job(`collect`) | 미병합 [확인] |
| FR-05 | 프리셋 스키마 3종 선택 | S02 | `GET /api/schemas/` | `wiki_schema`(`mode=preset`, `revision=1`) | `loaddata demo` fixture 적재(데이터 마이그레이션 없음) [확인: `backend/seeds/README.md`] | main 병합 (T08, PR #8) [확인] |
| FR-07 | 비동기 컴파일과 출처 코드 검증 | S02 → S03 | `POST /api/wiki/compile/` → `GET /api/jobs/{job_id}/` | `wiki_page`·`wiki_version`·`wiki_citation`·`wiki_relation`·`job` | 컴파일 Job(`compile`) → 재색인 | PR #9·#10 병합 [확인] |
| FR-09 | 3단 위키 워크스페이스 | S03 | `GET /api/wiki/pages/`, `GET /api/wiki/pages/{page_id}/` | `wiki_page`·`wiki_version`·`proposal`(건수) | 없음 (조회) | API는 PR #10. 화면은 `frontend/src/views/WikiWorkspace.vue` 골격만 있음 [확인] |
| FR-11 | 마크다운 에디터와 수정 보호 | S03 | `PUT /api/wiki/pages/{page_id}/` | `wiki_version`(`author_type=user`)·`wiki_page.user_edited` | 저장 요청 → 재색인 | API는 PR #10, 화면 미착수 [확인] |
| FR-12 | 야간 Dreaming | S03 배지·S04·S05·S06 | `POST /api/internal/dreaming/run/` (Airflow 전용) | `wiki_version`(`llm`)·`proposal`·`job` | Dreaming DAG(`wiki_dreaming`) → Dreaming Job(`dreaming`) → 재색인 | PR #12. `search_wiki`가 아직 `NotImplementedError`라 실제 실행에서는 원문마다 실패함. 김혜현의 DB Mock 병합이 선행 조건 [확인: `backend/search_rag/contracts.py`] |
| FR-14 | 변경 제안 수락·거절 | S05 | `GET /api/proposals/`, `POST /api/proposals/{proposal_id}/decision/` | `proposal.status`·`wiki_version`(`proposal_accept`) | 결정 요청 → 재색인 | 제안 생성은 PR #12, 결정 API는 PR #13, 화면 미착수 [확인] |
| FR-15 | 버전 Diff와 롤백 | S06 | `GET /api/wiki/pages/{page_id}/versions/`, `POST /api/wiki/pages/{page_id}/rollback/` | `wiki_version`(`rollback`) | 롤백 요청 → 재색인 | API는 PR #11, 화면 미착수 [확인] |
| FR-17 | ES 섹션 단위 재색인 | S03 챗봇에서 확인 | 내부 함수 `reindex_wiki_page(wiki_page_id)` | ES `wiki_sections` | 재색인 | 계약 스텁만 있음(`NotImplementedError`). 호출부는 PR #9에 있고 지금은 경고 로그만 남김 [확인] |
| FR-18 | 하이브리드 검색 | S03 챗봇 | 내부 함수 `search_wiki(query, top_k, mode)` | ES `wiki_sections` | RAG 질의, Dreaming 후보 찾기 | 계약 스텁만 있음 [확인] |
| FR-19 | 출처 기반 RAG 챗봇 | S03 우측 | `POST /api/chat/`, `GET /api/chat/logs/` | `chat_log` | RAG 질의 | 미착수. `backend/search_rag/chatbot.py`에는 주석만 있음 [확인] |
| FR-20 | 10문항 검색 평가와 HTTPS 배포 | 발표 비교표, 운영 URL | `POST /api/chat/` (`retrieval_mode`) | `chat_log.latency_ms` | 평가 실행 | MVP 3이라 미착수 [확인] |

**Should: 1차 완성 뒤 (P1)**

| FR | 기능 | 화면 | API | 저장 데이터 | 만드는 작업 | 현황 (12/10) |
| --- | --- | --- | --- | --- | --- | --- |
| FR-01 | Google OAuth 로그인 | S01 | `POST /api/auth/google/` | Django 사용자 (13개 테이블 밖) | 없음 | MVP 2 미착수. 12/13에 늦어지면 데모 계정으로 대체(Plan B) [확인] |
| FR-04 | 관심 토픽 자동 수집 | S08 | `GET/POST /api/topics/`, `DELETE /api/topics/{topic_id}/`, `POST /api/internal/topics/collect/` | `topic`·`source_document`(`topic_auto`) | 토픽 수집 DAG(`topic_collect`) → 토픽 Job(`topic`) → 다음 Dreaming | DAG는 PR #14. 수집·필터 로직(T22)은 미착수. `news` 채널을 둘지는 DR19 [확인] |
| FR-06 | 대화형 스키마 설정 | S07 | `POST /api/schemas/chat/`, `POST /api/schemas/` | `wiki_schema`(`mode=chat`, `revision`) | 요청 시 LLM 호출 (턴당 1~2회) | API는 PR #11·#13 [확인] |
| FR-10 | 출처 인라인 스니펫 미리보기 | S03 우측 팝오버 | `GET /api/chunks/{chunk_id}/` | `source_chunk`·`source_document` | 없음 | API 미병합 (T07) [확인] |
| FR-13 | 모닝 브리핑 카드 | S04 | `GET /api/briefing/latest/` | `job.result_summary`(`dreaming`) | Dreaming Job 집계 | API는 PR #13 [확인] |
| FR-16 | 이슈 변천사 타임라인 | S09 | `GET /api/wiki/pages/{page_id}/versions/`의 `sources` | `wiki_version`·`wiki_citation`·`source_version` | 없음 (조회 시 계산) | API는 PR #14 [확인] |

FR-10(출처 팝오버)과 FR-13(모닝 브리핑)은 P1이지만 1절(1.5)의 3분 시연과 12/11·12/16 통합 시나리오에 들어 있습니다. 등급은 P1로 두고 일정·컷라인에서만 Must처럼 다루자는 안(DR22)이 있으며 등급을 올릴지는 팀이 정합니다 [미확인].

**Could: 여유가 있을 때**

| ID | 기능 | 화면 | 데이터·API | 현황 |
| --- | --- | --- | --- | --- |
| FR-08 | 내부 링크 자동 연결 `[[slug\|표시제목]]` | S03 본문 | `wiki_version.body_md`. 컴파일 Job이 저장 직전에 제목을 매칭 | P2지만 백엔드는 PR #9에 구현됨. 링크 이동 UI는 미구현 [확인]. 12/11에 시간이 모자라면 가장 먼저 미룸 [가정] (→ 6절(6.3)) |
| O01 | 수집 인박스와 제외 사유 피드백 | S08 확장 | 미정 | 보류 [확인] |
| O02 | 읽기 전용 공유 링크(`is_public`) | 새 공유 페이지 | 지금 테이블에 해당 컬럼이 없어 DB 변경이 필요함 [확인] | 보류 |
| O03 | 문단 단위 `user_edited` 보호 | S03 | `sentences_json[].user_edited` 활용 | 보류 |
| O04 | 백링크와 연결 추천 | S03 우측 | `wiki_relation`은 컴파일 때 저장하지만 이를 조회하는 API가 없음 [확인] | 보류 |
| O05 | `pgvector` 폴백 (Plan B) | 화면 변화 없음 | `search_wiki`·`reindex_wiki_page` 시그니처는 그대로 둠 | OOM이 반복될 때만 적용 [확인] |

**Won't: 이번에는 만들지 않고 발표에서 향후 계획으로 소개**

- 회원가입과 다중 사용자 권한. DB에 `user_id`가 없는 단일 사용자 구조입니다 [확인].
- 지식 그래프 시각화 UI, PDF 내보내기, 경력기술서 생성 (`docs/PLAN.md` §4) [확인].
- HDFS 장기 보관. 불변 이력, DB 백업, `LOCAL_MEDIA_ROOT`로 대신합니다 (DR2, → 1절(1.7), 3절(3.9)).
- `docs/PLAN.md` §5.2의 Post-MVP 기능: 가상 페이지 통합 탐색, 문서 상단 보호·제안 배너, 409 충돌 Diff 병합 UI, 구조화 메타데이터(`tags`·`open_questions`), Markdown 폴더 내보내기, 섹션 Transclusion, 동적 쿼리 블록. 역링크는 O04에서 다룹니다.
- `docs/PLAN.md` §5.3: 파일시스템을 원본(SoT)으로 바꾸는 것, 범용 스크립팅·자유 플러그인·Federation.
- Plan B 컷라인은 팀이 결정했을 때만 적용합니다. FR-01은 데모 계정으로(12/13 기준), FR-04는 "뉴스 API 또는 RSS 1종"으로(12/16 기준), ES OOM이 반복되면 O05로 바꿉니다 [확인: `docs/PLAN.md` §4]. FR-04를 `rss`·`arxiv` 2채널로 운영하는 안은 Plan B가 아니라 별도 범위 변경이며, DR19에서 팀이 정합니다.

## 2.2 Must 기능: 사용자 스토리와 수용 조건

수용 조건은 화면에서 확인할 수 있는 결과로 씁니다. **반영**에는 데이터가 화면에 나타나는 시점을 적습니다. `#n`은 `docs/SPEC.md` §3 체크포인트, `IT0n`은 §4 종합테스트 번호입니다.

**M1 · FR-02 Notion 수집** (S02, 수집 Job)
- **As a** 사용자 **I want** Notion 공부 노트 페이지 주소를 넣어 노트를 가져오기를 **so that** 다시 옮겨 적지 않고 위키 재료로 쓸 수 있다.
- 등록하면 바로 `202`와 `job_id`를 받고 S02 진행 표시가 2~3초마다 대기 중 → 처리 중 → 완료/실패로 바뀝니다.
- 제목·문단·리스트·코드·토글·이미지는 마크다운으로, 표·콜아웃·동기화 블록은 평문으로 남습니다. 이미지는 `LOCAL_MEDIA_ROOT`의 영구 경로로 보입니다. 시연 Notion 5건에서 이미지·링크 누락이 0건이어야 합니다 (#2).
- 토큰이 틀리거나 페이지 권한이 없으면 `NOTION_AUTH_ERROR` 문구가 보입니다. 등록 요청에서 바로 걸리면 `400` 응답으로, 수집 도중에 걸리면 Job `failed`의 `error_message`로 옵니다 [확인: `docs/contracts/api_examples.json`, `docs/SPEC.md` §5]. 어느 경로든 토큰 값은 화면·응답·로그에 나오지 않습니다 (`AGENTS.md` §5).
- (MVP 2, T19) Notion에서 고친 페이지만 다시 수집합니다. `latest_version_no`가 1 늘고 v1 스냅샷은 그대로입니다 (#4).
- **반영**: 수집 Job이 `succeeded`가 된 직후 원문 목록(`GET /api/sources/`)에 `title`·`collected_at`(KST 표시)·`latest_version_no`가 보입니다.

**M2 · FR-03 단건 입력과 중복 방지** (S02, 수집 Job)
- **As a** 사용자 **I want** 읽은 기사 URL, 논문 PDF, 메모 텍스트를 바로 등록하기를 **so that** Notion에 없는 자료도 같은 위키로 묶을 수 있다.
- URL·텍스트는 JSON으로, PDF는 `multipart/form-data`(`source_type="pdf"`, `title`, `file`)로 보내고 `202`를 받습니다.
- 같은 원문을 다시 넣으면 `409 DUPLICATE_SOURCE` 문구가 보이고(`detail.document_id`로 기존 행을 가리킴), 원문 목록의 `count`는 그대로입니다 (#3).
- 내용이 바뀐 원문은 같은 문서의 새 버전(`latest_version_no`+1)으로 보이고, 이전 버전 본문은 바뀌지 않습니다.
- **반영**: 수집 Job이 `succeeded`가 된 직후 원문 목록에 보입니다.

**M3 · FR-05 프리셋 스키마 선택** (S02)
- **As a** 사용자 **I want** 정리 방식을 `개념 위키`·`논문 리서치`·`이슈 브리핑` 중에서 고르기를 **so that** 공부 목적에 맞는 목차로 위키를 받을 수 있다.
- S02 스키마 선택에 `GET /api/schemas/`의 프리셋 3종 `name`과 목차(`rules_json.sections`)가 보입니다 [확인: 시드 3종 병합].
- 컴파일 결과 문서의 `version.schema_id`가 고른 스키마의 `id`와 같고, 소제목이 그 스키마의 `sections`를 따릅니다.
- **반영**: 스키마 목록은 `loaddata demo`로 fixture를 적재하면 바로 보입니다. 목차는 컴파일 Job이 `succeeded`가 되면 S03에 보입니다.

**M4 · FR-07 비동기 컴파일과 출처 검증** (S02 → S03, 컴파일 Job)
- **As a** 사용자 **I want** 고른 원문을 위키로 컴파일하되 원문에 없는 내용은 반영되지 않기를 **so that** 위키의 모든 출처 문장을 원문으로 확인할 수 있다.
- 시작하면 바로 `202`와 `job_id`를 받습니다. 진행 표시는 `queued → running → succeeded | failed` 순서로 바뀝니다 (#12).
- `succeeded`면 `pages_created`·`pages_updated`가 보이고 `wiki_page_ids`의 첫 문서로 S03이 자동으로 열립니다.
- 다음 문서는 위키에 반영하지 않습니다 (#6~#8). 없는 `source_chunk_id`를 쓴 문서, 원문과 다른 `quote_text`를 쓴 문서(정규화 후 부분 문자열이 아니거나 10자 미만), 출처 마커가 하나도 없거나 소제목·빈 줄·코드·표 구분선이 아닌데 마커로 끝나지 않는 줄(출처 없는 서술)이 있는 문서입니다. 링크를 넣은 최종 본문의 마커가 검증한 문장과 달라진 문서도 반영하지 않습니다.
- 실패한 문서만 오류 목록과 함께 한 번 고쳐 쓰게 합니다. 그래도 실패한 문서는 `failed_pages`(`slug`, `error_code`)로 보입니다. `error_code`는 `CITATION_VERIFICATION_FAILED`(출처), `LLM_OUTPUT_INVALID`(그 문서만 키 누락·자료형 오류), `VERSION_CONFLICT`(LLM을 기다리는 동안 그 문서가 편집됨) 중 하나입니다. 고쳐 쓰기가 실패해도 이미 통과한 문서는 저장됩니다 (DR5).
- 통과한 문서가 0건이면 Job이 `failed`가 되고 `CITATION_VERIFICATION_FAILED` 문구가 보이며 S03의 기존 문서 버전 번호는 그대로입니다. LLM 응답 전체를 두 번 연속 해석하지 못하면(응답 거부·출력 잘림 포함) `LLM_OUTPUT_INVALID`로 실패합니다.
- 같은 입력(스키마·원문 최신 버전·모델)으로 연타하면, 앞 Job이 대기·실행 중인 동안 같은 `job_id`가 돌아옵니다. 동시에 눌러도 Job은 하나만 생깁니다. 버려진 Job의 처리는 2.3을 따릅니다.
- LLM 호출은 문서 묶음당 최대 3회입니다(첫 호출, 해석 실패 시 재호출, 고쳐 쓰기 1회) [확인: `backend/wiki/compiler/service.py`]. 하루 호출 수는 4절(4.5)이 기준입니다.
- **반영**: Job이 `succeeded`로 바뀐 폴링 응답을 받은 직후 S03에 보입니다. ES 재색인은 문서별 DB 커밋 직후에 실행합니다.

**M5 · FR-09 3단 위키 워크스페이스** (S03)
- **As a** 사용자 **I want** 문서 목록, 본문, 출처·챗봇을 한 화면에서 보기를 **so that** 화면을 오가지 않고 개념을 확인하고 질문할 수 있다.
- 좌측 목록은 `title` 오름차순입니다. `pending_proposal_count > 0`이면 승인 대기 배지가, `user_edited=true`이면 보호 표시가 붙습니다.
- 문서를 고르면 중앙에 `version.body_md`가 렌더링됩니다. 문서를 바꾸거나 우측 패널을 열고 닫아도 오류가 나지 않습니다 (IT01).
- **반영**: 서버 푸시는 없습니다. 화면에 들어올 때와 새로고침할 때 목록·배지를 다시 읽습니다 [확인: 푸시 API 없음].

**M6 · FR-11 마크다운 에디터와 수정 보호** (S03, 저장 요청 → 재색인)
- **As a** 사용자 **I want** AI가 만든 문장을 직접 고치고, 고친 문서가 밤사이 자동으로 덮어쓰이지 않기를 **so that** 내가 이해한 내용을 위키에 남길 수 있다.
- 편집기는 마크다운 원문을 보여 주고 원문 그대로 저장합니다. 저장한 뒤에도 `[n]` 마커와 `[[slug|표시제목]]`이 그대로 남습니다(`[`를 `\[`로 바꾸지 않음, DR3).
- 저장하면 `current_version_no`가 1 늘고 `user_edited=true` 표시가 붙습니다. 바뀐 문장의 `sentences[].user_edited`는 `true`가 됩니다. 본문이 직전 버전과 같으면 새 버전을 만들지 않습니다.
- 그사이 다른 버전이 생겼으면 `409 VERSION_CONFLICT` 문구가 보이고 `detail.latest_body_md`로 최신 본문을 볼 수 있습니다. 내 편집본은 편집기에 남습니다 [가정: 프론트 처리] (#9).
- 그 뒤의 Dreaming은 이 문서를 바꾸지 않고 S05 제안(`reason=user_edited`)만 만듭니다. 단, 사용자가 직접 요청한 재컴파일은 이 문서도 새 버전으로 갱신합니다. 이전 버전은 롤백으로 되살립니다 (DR6).
- **반영**: 저장 응답을 받으면 바로 보입니다. ES 재색인은 같은 요청 안에서 커밋 직후에 실행합니다 [확인: `backend/wiki/versions.py`].

**M7 · FR-12 야간 Dreaming** (S03·S04·S05·S06, Dreaming DAG → Dreaming Job)
- **As a** 사용자 **I want** 밤사이 새로 들어온 원문이 기존 위키에 알아서 보강되기를 **so that** 아침에 따로 정리하지 않아도 최신 내용을 볼 수 있다.
- 매일 KST 03:00에 `wiki_dreaming` DAG가 Dreaming Job을 1회 실행합니다(DR18). 대기·실행 중인 Dreaming Job이 있으면 그 Job을 다시 씁니다. 버려진 Job은 정리한 뒤 새로 시작합니다(→ 2.3) [확인].
- 기존 설명과 모순되지 않는 보강(`add`)은 S06에 `author_type=llm` 새 버전과 `change_summary`로 보입니다. 해당 소제목 끝에 새 문장과 `[n]` 출처가 붙습니다. 소제목의 마지막 줄이 출처 문장이면 그 줄에 이어 쓰고, 아니면 새 단락으로 씁니다.
- 충돌(`replace`)·삭제(`delete`)와 `user_edited` 문서의 모든 변경은 위키를 바꾸지 않고 S03 배지와 S05 목록에 제안으로만 보입니다 (#10, DR12).
- Dreaming이 새 문서를 만들 때는 최근 성공한 컴파일의 스키마를 쓰고, 컴파일 이력이 없으면 프리셋 `개념 위키`의 가장 낮은 revision(fixture 시드)을 씁니다 (DR13).
- 시연 기준: 보강 원문 03은 `hybrid-search` 자동 보강으로, 충돌 원문 04는 `chunking` 제안으로 이어지고, 노이즈 원문 05는 어떤 문서도 바꾸지 않습니다. 이 분기 코드는 미리 정한 LLM 응답으로 시험했습니다 [확인: `backend/wiki/tests/test_dreaming.py`]. 실제 LLM 녹화(PR #23)에서는 03이 `hybrid-search` 보강·`rrf` 새 문서·제안 1건, 04가 `chunking` 보강·제안 2건, 05가 무시로 갈렸습니다 [확인]. 실제 실행은 `search_wiki` Mock이 병합된 뒤에 가능합니다(→ 2.1 FR-12).
- **반영**: Dreaming Job이 성공한 뒤 처음 접속할 때 보입니다.

**M8 · FR-14 변경 제안 수락·거절** (S05, 결정 요청 → 재색인)
- **As a** 사용자 **I want** 바뀔 문장을 기존 문장·변경안·근거 원문과 나란히 보고 수락하거나 거절하기를 **so that** 충돌하는 정보를 근거를 보고 직접 결정할 수 있다.
- S05에는 `pending` 제안만 기준 버전이 최근인 순서로 보입니다. 제안마다 `wiki_page_title`, `reason`, `before_text`·`after_text`·`citations[].quote_text`가 3단으로 나옵니다.
- 수락하면 응답의 `new_version_no`가 문서의 현재 버전이 됩니다. 기준 버전 뒤에 다른 제안이 수락됐더라도 대상 문장이 같으면 수락됩니다 (#11, DR11).
- 수락은 `candidate_json.op`대로 문장을 바꾸거나(`replace`), 지우거나(`delete`), 소제목 끝에 붙입니다(`add`). `delete`를 수락한 뒤에는 같은 번호의 중복 마커가 남아 있어도 그 문장이 되살아나지 않습니다 [확인: `backend/wiki/review/services.py`].
- 거절하면 `new_version_no`가 `null`이고 위키는 그대로이며 그 제안은 목록에서 빠집니다.
- 대상 문장이 바뀌었으면 `409 VERSION_CONFLICT`, 이미 처리된 제안이면 `409 PROPOSAL_NOT_PENDING` 문구가 보입니다.
- **반영**: 수락 응답 직후 S03·S06에 새 버전이 보입니다. 재색인 뒤 같은 내용을 질문하면 챗봇이 새 문장을 근거로 답합니다 (IT04).

**M9 · FR-15 버전 Diff와 롤백** (S06, 롤백 요청 → 재색인)
- **As a** 사용자 **I want** 어제와 오늘 버전의 차이를 보고 잘못 바뀐 내용을 되돌리기를 **so that** 자동 갱신을 믿고 맡길 수 있다.
- 버전 목록은 `version_no` 내림차순이며 `created_at`(KST)·`author_type`·`change_summary`가 함께 보입니다.
- 두 버전을 고르면 두 `body_md`로 `diff2html`이 추가·삭제 줄을 강조합니다. 서버는 Diff를 계산하지 않습니다 [확인].
- 롤백하면 과거 버전은 그대로 두고 새 버전(`author_type=rollback`, `버전 N으로 되돌리기`)이 맨 위에 생깁니다. 대상 내용이 현재와 같아도 이 버전을 남기고 재색인합니다. 되돌린 버전이 사용자 작성이거나 사용자 수정 문장이 있으면 보호 표시가 유지되고 아니면 풀립니다. 없는 버전이면 `404`입니다 [확인: `docs/SPEC.md` §7.2].
- **반영**: 롤백 응답 직후 S03 본문이 바뀌고 재색인을 실행합니다 (IT03).

**M10 · FR-17 ES 섹션 단위 재색인** (S03 챗봇에서 확인, 재색인)
- **As a** 사용자 **I want** 위키를 고치거나 제안을 수락한 직후 챗봇이 바뀐 내용으로 답하기를 **so that** 지난 내용으로 답을 받지 않는다.
- 컴파일(재컴파일 포함), Dreaming 자동 반영, 제안 수락, 직접 편집, 롤백 직후 그 문서의 H2/H3 섹션을 다시 색인하고 이전 버전 섹션은 지웁니다 (#13). `AGENTS.md` §6.1의 재색인 시점 목록에는 롤백·재컴파일이 없어 추가 합의가 필요합니다 [미확인].
- 저장 응답 직후 같은 내용을 질문하면 챗봇 `citations[].version_id`가 새 버전의 `id`입니다.
- 재색인에 실패해도 저장은 `200`으로 성공하고 PostgreSQL 본문이 기준이 됩니다 (DR9) [확인: `backend/wiki/versions.py`]. 실패를 복구하는 방법은 정하지 않았습니다 [미확인].
- **반영**: DB 커밋 직후 같은 요청 안에서 실행합니다.

**M11 · FR-18 하이브리드 검색** (S03 챗봇·평가 비교표, RAG 질의)
- **As a** 사용자 **I want** 용어가 정확히 맞지 않는 질문도 관련 위키 섹션을 찾기를 **so that** 정확한 용어를 몰라도 개념을 찾을 수 있다.
- `keyword`·`vector`·`hybrid` 세 모드 모두 점수 내림차순 섹션과 `citations` 메타데이터를 돌려줍니다 (#14). 챗봇 출처 목록에 `section_title`이 보입니다.
- Dreaming의 후보 문서 찾기와 챗봇이 같은 `search_wiki`를 씁니다. ES 연동 전에는 DB `icontains` Mock이 같은 형식으로 돌려줍니다.
- **반영**: 재색인(M10)이 끝난 내용이 다음 검색부터 나옵니다.

**M12 · FR-19 출처 기반 RAG 챗봇** (S03 우측, RAG 질의)
- **As a** 사용자 **I want** 면접 전에 개념을 물으면 내 위키를 근거로 답하고, 근거가 없으면 모른다고 답하기를 **so that** 틀린 지식을 외우지 않는다.
- 답변 아래에 `citations`(`section_title`·`quote_text`·`original_url`)가 보입니다. 출처를 누르면 중앙이 그 `wiki_page_id` 문서의 해당 섹션으로 이동합니다 (#16).
- 최고 점수가 임계값보다 낮으면 정확히 "현재 위키에서 근거를 찾지 못했습니다."와 빈 `citations`가 보입니다 (#15). 임계값 수치는 정하지 않았습니다 [미확인].
- 모든 질문은 `chat_log`에 `retrieval_mode`·`latency_ms`와 함께 저장되고 `GET /api/chat/logs/`로 다시 볼 수 있습니다.
- **반영**: 질문을 보낼 때마다 그 자리에서 검색·생성합니다.

**M13 · FR-20 10문항 검색 평가와 HTTPS 배포** (발표 비교표·운영 URL)
- **As a** 사용자 **I want** 키워드·벡터·하이브리드 검색을 같은 질문 10개로 비교한 결과와 어디서나 열리는 HTTPS 주소를 **so that** 어떤 검색 방식이 왜 나은지 수치로 설명하고 매일 실제로 쓸 수 있다.
- 같은 스냅샷·모델로 측정합니다. Q01~Q08은 `Hit@3`, Q09~Q10은 보류 안내 여부, 모드별 `latency_ms`를 비교표로 남깁니다 [확인: 기준]. 실측은 아직 없습니다 [미확인].
- 8GB 서버의 HTTPS 주소에서 MVP 1~3 시연 시나리오가 오류 없이 돌아야 합니다. ES 힙은 1~2GB이고 OOM이 없어야 합니다 (IT08).
- DB 백업으로 시연 5건을 복구할 수 있어야 합니다 (IT09).
- **반영**: 12/18 기능 동결까지 비교표와 운영 URL을 확정합니다 [확인: 일정].

## 2.3 비기능 요구사항

목표 수치는 이 표가 기준이며 모두 실측 전의 [가정]입니다. 처리 방식(실시간·정기)별 최신성 흐름은 4절(4.1), 데이터 양과 AI 호출 수는 4절(4.5)을 따릅니다.

| 구분 | 기준 | 근거·현황 |
| --- | --- | --- |
| 최신성: 편집·제안 수락·롤백 | 응답 직후 새 버전이 보이고 재색인은 같은 요청의 커밋 직후에 실행해 다음 질문부터 챗봇에 반영합니다 | `docs/SPEC.md` §7.2 [확인] |
| 최신성: 사용자가 요청한 수집·컴파일 | 바로 `202`를 받고 2~3초 간격으로 폴링하며 끝나면 S03으로 이동합니다. 원문 2건 컴파일 완료 목표는 2분 이내입니다 | 폴링 규칙 [확인], 실제 LLM을 호출해 보지 않아 소요 시간은 [미확인], 목표치는 [가정] |
| 최신성: 관심 토픽 새 기사 | KST 02:00 수집 → 03:00 Dreaming → 아침 접속 때 S04·S03에 보입니다. 02:00 수집 직후에 공개된 기사는 최대 약 25시간 + 처리 시간이 걸리고, arXiv는 발표 시각 기준 약 17시간입니다 | DAG 스케줄(UTC 17:00·18:00, DR18) [확인], 지연 시간은 계산값이라 [가정] (→ 4절(4.1)) |
| 최신성: Notion 노트 수정 | 증분 수집이 돈 뒤 다음 03:00 Dreaming에서 반영합니다 | 증분 수집을 누가 언제 실행하는지(DAG·엔드포인트) 정해지지 않음 [미확인] |
| 최신성: 모닝 브리핑 | Dreaming Job이 성공한 직후부터 새 요약을 돌려줍니다 (캐시 없음) | PR #13 [확인] |
| 신뢰성: 작업 상태 | Job은 `queued → running → succeeded \| failed`로 바뀝니다. 실패하면 `error_message`에 `<에러 코드>: <고정 문구>`만 남깁니다 | T28 main 병합, `docs/SPEC.md` §5 [확인] |
| 신뢰성: 중복 실행 방지 | 같은 `job_type`·`input_hash`의 조회와 생성을 PostgreSQL advisory lock으로 묶어 동시 요청도 Job 하나만 만들고 대기·실행 중인 Job은 재사용합니다. 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job은 버려진 것으로 보고 `failed`(`INTERNAL_ERROR`)로 정리한 뒤 새 Job을 시작합니다(컴파일·Dreaming 공통). 원문은 `UNIQUE(document_id, content_hash)`로 막습니다 | `docs/SPEC.md` §5, `docs/DB_SPEC.md` §3·§10(`job.created_at`), `backend/wiki/jobs.py` [확인] |
| 신뢰성: 버려진 Job 판단의 한계 | heartbeat 없이 시간으로만 판단합니다. 정리는 같은 입력으로 다시 시작할 때 일어나므로, 그 전까지 폴링 화면에는 `queued`·`running`으로 남습니다. 2시간을 넘는 정상 작업이 생기면 기준을 늘립니다 | `backend/wiki/jobs.py` [확인] |
| 신뢰성: 출처 검증 실패 | 문서 단위로 부분 성공하고, 통과한 문서가 0건일 때만 Job을 실패시키며 위키를 바꾸지 않습니다. 세부 조건은 2.2 M4 | `docs/SPEC.md` §8.1 [확인]. `AGENTS.md` §7.3 문구와 어긋나 팀 합의 대기 (DR5) [미확인] |
| 신뢰성: Dreaming 재실행 | 원문 1건을 트랜잭션 1개로 처리합니다. 처리한 원문 버전(위키에 인용됨, 그 원문으로 만든 제안이 있음, 성공한 Dreaming의 `source_version_ids`에 있음)은 다시 고르지 않으므로, 도중에 워커가 죽어도 제안이 중복되지 않습니다. 원문 v2는 이미 처리한 이전 버전과 같은 문단만 빼고 대조합니다. 실패한 원문(출처 검증 실패, 붙인 문장이 마커로 다시 읽히지 않음 등)은 `failed_source_version_ids`에 남고 다음 밤에 다시 고릅니다. 원문당 LLM 호출은 최대 4회입니다(→ 4절(4.5)). DAG는 1회 재시도하고 Job을 3초 간격으로 폴링하며 1시간이 지나면 타임아웃합니다 | `docs/SPEC.md` §8.2, `backend/wiki/services.py`, `backend/dags/internal_api.py`, DR12 [확인] |
| 신뢰성: 이력·백업 | `source_version`·`wiki_version`은 UPDATE·DELETE하지 않고, 롤백도 대상 내용이 현재와 같든 다르든 새 버전을 만듭니다. DB(와 미디어 폴더)를 매일 백업하고 시연 5건 복구를 재현합니다(IT09). ES는 백업하지 않고 PostgreSQL에서 다시 만듭니다 (→ 3절(3.9)) | 불변 이력 [확인], 백업 주기와 미디어 포함 여부는 [가정], 전체 재색인 경로는 [미확인] |
| 신뢰성: 실패 알림 | 브리핑은 최근 **성공한** Dreaming만 보여 주므로, 실패한 밤은 배치 실패 알림으로 알립니다. DAG task가 재시도까지 실패하면 `ALERT_WEBHOOK_URL`(Slack·Discord 웹훅)로 보냅니다 | `docs/SPEC.md` §5, PR #18 [확인] |
| 보안: 키·비밀번호 | `LLM_API_KEY`, `NOTION_API_TOKEN`, `GOOGLE_OAUTH_CLIENT_SECRET`, `INTERNAL_API_TOKEN`, `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `FERNET_KEY`는 `.env`에만 두고 커밋하지 않습니다(`.env.example`에는 자리표시자만 둠). 배포 전에 `replace-me` 기본값을 바꿨는지 확인합니다 | `.env.example`, `AGENTS.md` §5 [확인] |
| 보안: 자격 정보 노출 | 자격 정보는 `metadata_json`·`job.error_message`·로그·API 응답에 넣지 않습니다. 사용자 Notion 토큰을 DB에 저장한다면 Fernet으로 암호화합니다. Notion 토큰 입력칸은 가리고 브라우저에 저장하지 않습니다 | 규칙 [확인], 토큰 저장 위치(컬럼)는 [미확인], 입력칸 처리는 [가정] |
| 보안: 인증 | 사용자 API는 미인증이면 `401`을 돌려주고, MVP 2부터 Google OAuth + 서명된 Bearer 토큰을 씁니다(허용 이메일 1개). 내부 엔드포인트는 `X-Internal-Token`이 비었거나 다르면 `401`입니다(상수 시간 비교, DR10). 운영 서버는 `DEV_BYPASS_AUTH=false`로 두고 Nginx HTTPS를 씁니다 | 인증 규칙 [확인: `docs/SPEC.md` §5, `backend/config/authentication.py`], 운영 설정·HTTPS는 T20 전이라 [가정] |
| 확장성: 수집원 추가 | 새 수집원은 `source_document.source_type` 값 하나와 `backend/collector/` 수집 함수 하나만 더하면 됩니다. `source_version → source_chunk` 구조와 컴파일·Dreaming·인용 검증·색인은 그대로입니다. 토픽 채널은 `topic.channel` 값만 늘립니다 | `docs/DB_SPEC.md` §1~4 [확인] |
| 확장성: 검색 백엔드 | `search_wiki`·`reindex_wiki_page` 시그니처는 고정입니다. `pgvector`로 바꿔도 호출부는 그대로입니다. 임베딩 모델을 바꾸면 `EMBEDDING_DIM`과 매핑을 다시 만들고 전체를 재색인합니다 | `backend/search_rag/contracts.py`, `docs/SPEC.md` §5 [확인] |
| 확장성: 한계 | 단일 8GB 서버, 단일 사용자(`user_id` 없음)입니다. 목록 API는 50건씩 페이지로 나눕니다. 데이터 규모 추정은 4절(4.5)을 따릅니다 | 구조·페이지 크기 [확인: `backend/config/settings.py`], 데이터 규모 [가정] |
| 성능: 조회 API | 목록·상세·버전·제안·브리핑·청크 조회는 시드 규모에서 p95 1초 이내 | [가정], 실측 없음 [미확인] |
| 성능: 작업 시작 API | 3초 이상 걸릴 수 있는 수집·컴파일·Dreaming은 Job만 만들고 `202`로 1초 안에 응답합니다 | `202` 규칙 [확인], 1초는 [가정] |
| 성능: 저장 계열 | 편집 저장·제안 결정·롤백은 재색인(임베딩 호출)까지 기다려 3초 이내에 응답합니다. 넘으면 재색인을 Job 스레드로 넘기도록 바꿉니다 | 동기 재색인 [확인], 3초는 [가정] |
| 성능: 대화형 스키마 | `POST /api/schemas/chat/`은 계약상 동기 `200`이라 LLM 1~2회를 기다립니다. 실제 LLM에서 3초를 넘으면 `202`로 바꿀지 통합 때 정합니다 | PR #13 [확인], 소요 시간 [미확인] |
| 성능: 챗봇 | `POST /api/chat/`는 p95 10초 이내이며 `chat_log.latency_ms`로 실측합니다 | [가정] |
| 성능: 동시 처리 | gunicorn 2 워커 × 4 스레드로 RAG 응답을 기다리는 동안에도 폴링을 처리합니다. 긴 작업은 `ThreadPoolExecutor`에서 돕니다 | `AGENTS.md` §3 [확인] |

## 2.4 사용자 흐름 (Must 기능을 지나는 순서)

1절(1.2) "서비스를 여는 때"의 세 시점은 이렇게 이어집니다. ① 아침에는 S04 또는 S03 배지에서 S05로 갑니다. ② 정리할 때는 S02에서 S03으로 갑니다. ③ 질문할 때는 S03 챗봇을 씁니다. 점선은 사용자 동작 없이 야간 배치가 만드는 변화입니다.

```mermaid
flowchart TD
    S01["S01 로그인 (Should)<br/>MVP 1은 데모 계정으로 자동 진입"] --> S02A["S02 원문 등록<br/>Notion · URL · PDF · 텍스트"]
    S02A -->|"409 DUPLICATE_SOURCE"| S02A
    S02A -->|"202 job_id"| J1{"수집 Job<br/>2~3초 폴링"}
    J1 -->|"failed"| S02A
    J1 -->|"succeeded"| S02B["S02 원문 선택 + 프리셋 스키마 선택"]
    S02B -->|"202 job_id"| J2{"컴파일 Job<br/>2~3초 폴링"}
    J2 -->|"failed: 기존 위키 유지"| S02B
    J2 -->|"succeeded"| S03["S03 위키 워크스페이스<br/>목록 · 본문 · 출처 · 챗봇"]
    S03 -->|"편집 저장"| E{"base_version_no<br/>= 현재 버전?"}
    E -->|"200 새 버전 + 재색인"| S03
    E -->|"409 VERSION_CONFLICT"| S03
    S03 -->|"챗봇 질문"| Q{"최고 점수<br/>≥ 임계값?"}
    Q -->|"예"| A1["답변 + 출처<br/>출처 클릭 시 해당 섹션으로 이동"]
    Q -->|"아니오"| A2["현재 위키에서 근거를 찾지 못했습니다."]
    A1 --> S03
    D[["야간 Dreaming<br/>매일 KST 03:00"]] -.->|"add: 자동 새 버전"| S03
    D -.->|"replace · delete · user_edited"| B["S03 좌측 승인 대기 배지"]
    D -.-> S04["S04 모닝 브리핑 (Should)"]
    B --> S05["S05 제안 검수"]
    S04 --> S05
    S05 -->|"409: 목록 새로고침"| S05
    S05 -->|"수락: 새 버전 + 재색인"| S06["S06 버전 이력 · Diff"]
    S06 -->|"롤백: 새 버전 + 재색인"| S03
```

## 2.5 화면 목록과 이동

| ID | 화면 | 우선순위 (FR) | 사용자 동작 | 이동할 화면 |
| --- | --- | --- | --- | --- |
| S01 | 로그인 | Should (FR-01) | Google 로그인 또는 데모 계정으로 진입. MVP 1은 `DEV_BYPASS_AUTH`로 이 화면을 건너뜀 | 위키가 있으면 S03, 없으면 S02 |
| S02 | 원문 수집·컴파일 시작 | Must (FR-02·03·05·07) | Notion 주소·토큰 입력, URL·PDF·텍스트 등록, 원문 체크, 스키마 선택, 컴파일 시작, 진행 확인 | S03 (컴파일 성공 시 첫 결과 문서), S07 (커스텀 스키마 만들기) |
| S03 | 위키 워크스페이스 | Must (FR-09·11·17·18·19), Should (FR-10), Could (FR-08) | 문서 고르기, 편집·저장, `[n]` 클릭, 내부 링크 클릭, 챗봇 질문, 챗봇 출처 클릭 | S03 (다른 문서·섹션), S05 (배지), S06 (버전 이력), S09 (타임라인), S02 (원문 추가), 원본 URL (새 탭) |
| S04 | 모닝 브리핑 카드 (S03 상단) | Should (FR-13) | 바뀐 문서 열기, 대기 제안 보러 가기 | S03 (해당 문서), S05 |
| S05 | 제안 검수 | Must (FR-14) | 제안 고르기, 3단 비교, 수락·거절 | S03 (문서 제목), S06 (수락 후 변경 확인) |
| S06 | 버전 이력·Diff·롤백 | Must (FR-15) | 두 버전 고르기, Diff 보기, 되돌리기 | S03 (롤백 후) |
| S07 | 대화형 스키마 설정 | Should (FR-06) | 원하는 정리 방식 입력, 미리보기 확인, 쓸 revision 고르기 | S02 (고른 revision으로 컴파일) |
| S08 | 관심 토픽 관리 | Should (FR-04) | 키워드·채널·제외 조건 등록, 삭제 | S02 (토픽으로 모은 원문 목록) |
| S09 | 이슈 타임라인 | Should (FR-16) | 문서 고르기, 날짜별 변화 보기, 근거 원문 열기 | S06 (해당 버전 Diff), S03, 원본 URL (새 탭) |

## 2.6 화면별 표시 값과 출처

출처 유형은 다섯 가지입니다.
- **원본**: 수집·사용자 입력·작업 기록을 PostgreSQL에서 그대로 읽은 값입니다.
- **AI**: LLM이 만든 값입니다. 저장 전에 출처를 검증합니다.
- **집계**: 여러 행이나 `job.result_summary`를 세거나 모은 값입니다.
- **검색**: ES `wiki_sections` 검색 결과입니다.
- **추천**: 내부 링크입니다.

시각은 UTC로 받아 화면에서만 KST로 바꿉니다. 이 표가 화면 값 → API → 저장 데이터 → 작업 연결의 기준이며, 저장 데이터 쪽에서 본 역인덱스는 3절(3.7)에 있습니다.

| 화면 | 표시 값 | 출처 | API 필드 | 저장 데이터 | 만드는 작업 |
| --- | --- | --- | --- | --- | --- |
| S01 | 로그인한 사용자 이름 | 원본 | `POST /api/auth/google/` → `user.name` | Django 사용자 (13개 테이블 밖) | Google OAuth 코드 검증 |
| S02 | 원문 제목·유형·첫 수집 시각 | 원본 | `GET /api/sources/` → `title`, `source_type`, `collected_at` | `source_document` | 수집 Job |
| S02 | 원문 최신 버전 번호 | 집계 | `latest_version_no` | `source_version.version_no` 최댓값 | 수집 Job |
| S02 | 원본 링크 | 원본 | `original_url` | `source_document.original_url` | 수집 Job |
| S02 | 스키마 이름·방식·개정·목차 | 원본 | `GET /api/schemas/` → `name`, `mode`, `revision`, `rules_json.sections` | `wiki_schema` | 프리셋 fixture 적재(`loaddata demo`), S07 대화, `POST /api/schemas/` |
| S02 | Job 상태·시작/종료 시각 | 원본 | `GET /api/jobs/{job_id}/` → `status`, `started_at`, `finished_at` (`created_at`은 응답에 없음) | `job` | 수집·컴파일 Job |
| S02 | 수집 결과 (문서 수·새 버전 수) | 집계 | `result_summary.documents_collected`, `versions_created` | `job.result_summary` | 수집 Job |
| S02 | 컴파일 결과 (읽은 원문 수·만든/갱신 문서 수·실패 문서) | 집계 | `result_summary.sources_read`, `pages_created`, `pages_updated`, `failed_pages[]` | `job.result_summary` | 컴파일 Job |
| S02 | 실패 사유 | 원본 | `error_message` | `job.error_message` | 수집·컴파일 Job |
| S03 좌 | 문서 제목·최근 갱신 시각 | 원본 | `GET /api/wiki/pages/` → `title`, `updated_at` | `wiki_page` | 컴파일·Dreaming Job, 저장 요청 |
| S03 좌 | 보호 표시 | 원본 | `user_edited` | `wiki_page.user_edited` | 저장 요청, 롤백 |
| S03 좌 | 승인 대기 배지 | 집계 | `pending_proposal_count` | `proposal`(`status=pending`) 건수 | Dreaming Job |
| S03 중 | 본문 | AI | `GET /api/wiki/pages/{page_id}/` → `version.body_md` | `wiki_version.body_md` (사용자 편집분은 `author_type=user`) | 컴파일·Dreaming Job, 저장 요청 |
| S03 중 | 내부 링크 | 추천 | `body_md` 안의 `[[slug\|표시제목]]` | `wiki_version.body_md` | 컴파일 Job (제목 사전 매칭) |
| S03 중 | 분류 | AI | `version.metadata_json.category` | `wiki_version.metadata_json` | 컴파일 Job |
| S03 중 | 버전 번호·작성 주체·변경 요약 | 원본 | `version.version_no`, `author_type`, `change_summary` | `wiki_version` | 버전을 만드는 모든 작업 |
| S03 중 | 문장별 직접 편집 표시 | 원본 | `version.sentences[].user_edited` | `wiki_version.sentences_json` | 저장 요청 |
| S03 우 | 출처 팝오버: 인용문·원본 링크 | 원본 | `version.sentences[].citations[].quote_text`, `original_url` | `wiki_citation`, `source_document.original_url` | 컴파일 Job (검증을 통과한 인용) |
| S03 우 | 출처 팝오버: 원문 2~3줄·문서 제목·수집일(인용한 원문 버전) | 원본 | `GET /api/chunks/{chunk_id}/` → `body_text`, `document.title`, `version_collected_at`(다시 수집한 원문이면 `document.collected_at`도) | `source_chunk`, `source_document` | 수집 Job |
| S03 우 | 챗봇 답변 | AI | `POST /api/chat/` → `answer` | `chat_log.answer` | RAG 질의 |
| S03 우 | 챗봇 출처 (섹션 제목·인용문·원본 링크) | 검색 | `citations[].section_title`, `quote_text`, `original_url`, `wiki_page_id`, `version_id` | ES `wiki_sections` → `chat_log.citations_json` | RAG 질의 (`search_wiki`) |
| S03 우 | 검색 방식·응답 시간 | 원본 | `retrieval_mode`, `latency_ms` | `chat_log` | RAG 질의 |
| S03 우 | 이전 질문·답변 | 원본 | `GET /api/chat/logs/` → `question`, `answer`, `created_at` | `chat_log` | RAG 질의 |
| S04 | 브리핑 기준 시각 | 원본 | `GET /api/briefing/latest/` → `finished_at` | `job.finished_at` (가장 최근에 성공한 `dreaming`) | Dreaming Job |
| S04 | 읽은 원문 수·자동 보강 문서 수·새 제안 수 | 집계 | `result_summary.sources_read`, `pages_updated`, `proposals_created` (3키만 노출, 새로 만든 문서 수 `pages_created`는 없음) | `job.result_summary` | Dreaming Job |
| S04 | 바뀐 문서 제목·변경 요약 | 집계 | `updated_pages[].wiki_page_id`, `title`, `change_summary` | `job.result_summary.wiki_version_ids` → `wiki_version`, `wiki_page` | Dreaming Job |
| S04 | 현재 승인 대기 수 | 집계 | `pending_proposal_count` | `proposal`(`pending`) 전체 건수 | Dreaming Job |
| S05 | 문서 제목·제안 사유 | 원본 | `GET /api/proposals/` → `wiki_page_title`, `reason` | `wiki_page.title`, `proposal.reason` | Dreaming Job |
| S05 | 기존 문장 | 원본 | `candidate_json.before_text` | `proposal.candidate_json` | Dreaming Job (기준 버전 문장 복사) |
| S05 | 변경안·변경 요약·변경 종류 | AI | `candidate_json.after_text`, `change_summary`, `op` | `proposal.candidate_json` | Dreaming Job |
| S05 | 근거 원문 인용 (+제목·링크·수집일) | 원본 | `candidate_json.citations[].quote_text` (+`GET /api/chunks/{chunk_id}/`의 `document.title`·`document.original_url`, 수집일은 `version_collected_at`) | `proposal.candidate_json`, `source_chunk`, `source_document` | Dreaming Job (검증을 통과한 인용) |
| S05 | 결정 결과·새 버전 번호 | 원본 | `POST /api/proposals/{proposal_id}/decision/` → `status`, `new_version_no` | `proposal.status`, `wiki_version` | 결정 요청 → 재색인 |
| S06 | 버전 번호·날짜·작성 주체·변경 요약 | 원본 | `GET /api/wiki/pages/{page_id}/versions/` → `version_no`, `created_at`, `author_type`, `change_summary` | `wiki_version` | 버전을 만드는 모든 작업 |
| S06 | 두 버전 Diff | 원본 | 두 버전의 `body_md` (화면에서 `diff2html`로 계산) | `wiki_version.body_md` | 없음 |
| S06 | 롤백 결과 | 원본 | `POST /api/wiki/pages/{page_id}/rollback/` → `current_version_no`, `version` | `wiki_version`(`rollback`) | 롤백 요청 → 재색인 |
| S07 | AI 답변 문장 | AI | `POST /api/schemas/chat/` → `reply` | 저장하지 않음 (해당 컬럼 없음) [확인] | 요청 시 LLM 호출 |
| S07 | 규칙 미리보기 (이름·개정·분류 기준·카테고리·목차·질문 보존·관계 유형) | AI | `schema.name`, `revision`, `rules_json.*` | `wiki_schema`(`mode=chat`) | 요청 시 LLM 호출 |
| S07 | 개정 목록 | 원본 | `GET /api/schemas/` (같은 `name`의 `revision`들) | `wiki_schema` | S07 대화 |
| S08 | 키워드·채널·제외 조건·활성 여부·등록 시각 | 원본 | `GET /api/topics/` → `keyword`, `channel`, `exclude_rules`, `is_active`, `created_at` | `topic` | 등록 요청 |
| S08 | 토픽으로 모은 원문 | 원본 | `GET /api/sources/` 중 `topic_id`가 같은 행 (필터 파라미터가 없어 화면에서 거름 [가정]) | `source_document`(`source_type=topic_auto`) | 토픽 Job |
| S08 | 다음 수집 시각 ("매일 02:00 KST") | 원본 | 없음 (화면 고정 문구) | DAG 스케줄 `backend/dags/topic_collect_dag.py` | 토픽 수집 DAG |
| S09 | 문서 선택 목록 | 원본 | `GET /api/wiki/pages/` → `title` | `wiki_page` | 없음 |
| S09 | 날짜별 변화 (버전·날짜·변경 요약·작성 주체) | 원본 | `GET /api/wiki/pages/{page_id}/versions/` → `version_no`, `created_at`, `change_summary`, `author_type` | `wiki_version` | 버전을 만드는 모든 작업 |
| S09 | 그 버전에서 새로 인용한 근거 원문 (제목·원문 버전 수집 시각·링크) | 집계 | `results[].sources[]` → `title`, `collected_at`, `original_url` | `wiki_citation` → `source_chunk` → `source_version.created_at`, `source_document` (직전 버전과의 차이, DR16) | 조회 시 계산 |

- **수집일**: S03 팝오버·S05 근거·S09 타임라인의 "수집일"은 모두 인용한 원문 버전의 수집 시각입니다(5번 `version_collected_at`, 18번 `sources[].collected_at`). 문서 최초 수집 시각(`document.collected_at`)은 원문을 다시 수집한 경우에만 함께 보입니다(→ 3절(3.3), 5절(5.2)).

## 2.7 로딩·결과 없음·오류 안내

원칙: 오류 응답의 `message`가 한국어 도메인 문구면 그대로 보여 줍니다(`docs/CONVENTIONS.md` §3). DRF 기본 오류(`400 INVALID`, `404 NOT_FOUND`)의 `message`는 `LANGUAGE_CODE`가 설정되지 않아 영어로 오므로 [확인: `backend/config/settings.py`] 아래 화면 문구로 대신합니다 [가정]. 아래 문구 가운데 계약·코드에 없는 것은 [가정]입니다.

| 화면 | 로딩 | 결과 없음 | 오류 |
| --- | --- | --- | --- |
| 공통 | 영역별 스켈레톤과 "불러오는 중…" [가정] | 화면별로 아래와 같음 | `401` → S01로 이동하고 "로그인이 필요합니다." [가정] (MVP 1에서는 생기지 않음). `500 INTERNAL_ERROR` → "서버 오류가 발생했습니다." [확인]. 네트워크 실패 → "서버에 연결할 수 없습니다. 잠시 후 다시 시도하세요." [가정] |
| S01 | "Google 계정을 확인하는 중…" | 없음 | `401 UNAUTHORIZED` → "Google OAuth 인증 코드가 유효하지 않습니다." [확인] |
| S02 | `queued`면 "대기 중…", `running`이면 "처리 중… 창을 닫아도 작업은 계속됩니다." (서버 스레드에서 실행 [확인]). 요청한 지 10분이 지나도 `queued`면 "작업이 시작되지 않았습니다. 다시 요청하면 새 작업으로 시작합니다." [가정: 문구]. 서버는 같은 입력의 다음 요청 때 그 Job을 `failed`로 정리하고 새 Job을 시작합니다 [확인] (→ 2.3) | 원문 0건이면 "아직 수집한 원문이 없습니다. Notion 페이지나 URL을 등록해 시작하세요." 수집 결과가 `versions_created=0`이면 "바뀐 내용이 없어 새 버전을 만들지 않았습니다." 컴파일 결과가 `pages_created+pages_updated=0`이면 "바뀐 문서가 없습니다." | `NOTION_AUTH_ERROR`(등록 요청의 `400` 또는 Job `error_message`) → "Notion 토큰 인증에 실패했거나 페이지 접근 권한이 없습니다." [확인]. `409 DUPLICATE_SOURCE` → "이미 동일한 내용의 원문이 수집되어 있습니다."와 `detail.document_id` 행 강조 [확인]. 컴파일 `400 INVALID`(없는 스키마, 청크 없는 원문) → `detail`의 사유를 선택 영역 옆에 표시 [가정: 문구]. Job이 `failed`면 `error_message`의 콜론 뒤 문구와 "기존 위키는 바뀌지 않았습니다."를 함께 보여 줌 (예: "인용문이 원문 구간과 일치하지 않아 위키 반영을 중단했습니다.", "LLM 응답을 해석하지 못했습니다." [확인]). `INTERNAL_ERROR`면 "같은 요청을 다시 보내면 새 작업으로 시작합니다."를 덧붙임 [가정]. `failed_pages`가 있으면 "N개 문서는 반영하지 않았습니다: {slug}"와 `error_code`별 사유(출처 검증 실패·응답 형식 오류·그사이 편집됨) [가정: 문구] |
| S03 | 목록·본문은 스켈레톤, 챗봇은 "위키에서 근거를 찾는 중…" | 문서 0건이면 "아직 위키 문서가 없습니다. 원문을 모아 컴파일하세요."와 S02 버튼. 챗봇 첫 화면은 "위키 내용을 질문해 보세요." 근거가 부족하면 "현재 위키에서 근거를 찾지 못했습니다." [확인]. 컴파일 때 없는 문서를 가리키는 링크는 서버가 표시제목만 남김 [확인]. 직접 편집한 본문의 링크는 검증하지 않으므로 없는 문서로 가면 아래 문서 `404` 문구 [확인: PR #10] | 저장 `409 VERSION_CONFLICT` → "기준 버전이 최신이 아닙니다. 새로고침 후 다시 시도하세요." [확인]와 [최신 본문 보기] 버튼(편집본은 유지). 문서 `404` → "문서를 찾을 수 없습니다." [가정] 청크 `404` → "원문 구간을 찾을 수 없습니다." [가정] 챗봇 `503 SERVICE_UNAVAILABLE` → 응답 `message`("검색 서버나 외부 AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.") (→ 5절(5.2)) [가정: 24번 적용은 김혜현], 그 밖의 챗봇 실패 → "답변을 만들지 못했습니다. 잠시 후 다시 질문하세요." [가정] |
| S04 | 카드 자리 스켈레톤 | `job_id=null`이면 "아직 야간 정리 기록이 없습니다. 매일 오전 3시(KST)에 새 원문을 위키에 반영합니다." (빈 상태도 `200`, DR15). `sources_read=0`이면 "어젯밤에는 새로 반영할 원문이 없었습니다." | 카드만 "브리핑을 불러오지 못했습니다."로 바꾸고 워크스페이스는 계속 쓸 수 있게 둠 |
| S05 | 목록 스켈레톤, 결정 중에는 버튼 비활성화 | "검토할 제안이 없습니다." | `409 VERSION_CONFLICT` → "제안의 기준 버전이 최신 위키 버전과 달라 수락할 수 없습니다." [확인]를 보여 주고 목록을 새로고침. `409 PROPOSAL_NOT_PENDING` → "이미 처리된 제안입니다." [확인: `backend/wiki/errors.py`] |
| S06 | 목록 스켈레톤, 롤백 중에는 "되돌리는 중…" | 버전이 1개면 "아직 비교할 이전 버전이 없습니다."라고 쓰고 Diff 버튼 비활성화 | 롤백 `404` → "해당 버전이 없습니다." [가정] |
| S07 | "정리 규칙을 만드는 중…" | "원하는 정리 방식을 문장으로 적어 보세요. 예: 개념 정의, 실무 팁, 열린 질문으로 나눠 줘" | `502 LLM_OUTPUT_INVALID`(응답 해석 실패·응답 거부·출력 잘림·규칙 위반이 두 번 연속) → `message` "LLM 응답을 해석하지 못했습니다." [확인: `backend/wiki/errors.py`]와 "표현을 바꿔 다시 요청하세요." [가정]. 기준 스키마는 바뀌지 않고 새 revision도 생기지 않음 [확인] |
| S08 | 목록 스켈레톤 | 토픽 0건이면 "등록한 관심 토픽이 없습니다. 키워드와 채널(RSS·arXiv)을 추가하세요." `news` 선택지는 DR19가 정해지기 전까지 "미지원"으로 비활성화 [가정] (계약의 `channel`에는 `news`가 남아 있음 [확인], → 1절(1.6.1)). 수집된 원문이 0건이면 "아직 이 토픽으로 수집된 원문이 없습니다. 매일 오전 2시(KST)에 수집합니다." | 같은 키워드·채널을 다시 등록하면 "이미 등록된 토픽입니다." (오류 코드 미정 [미확인]) |
| S09 | 타임라인 스켈레톤 | 버전이 1개면 "아직 변화 이력이 없습니다." 버전의 `sources`가 `[]`이면 "이 버전에서 새로 인용한 원문 없음 (직접 편집·되돌리기 등)" | 문서 `404` → "문서를 찾을 수 없습니다." [가정] |
