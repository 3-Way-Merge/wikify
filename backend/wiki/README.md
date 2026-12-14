# `wiki/`·`dags/`·`seeds/`·`config/` 인계 노트 (홍석진, 팀원 2)

핵심 백엔드(컴파일·출처 검증·위키 API·Dreaming·검수·타임라인)를 이어받거나 통합·시연할 때 보는 문서입니다. 필드명·상태 코드·정책의 기준은 `docs/SPEC.md`, `docs/DB_SPEC.md`, `docs/contracts/`이고, 이 문서는 그 구현이 어디에 있고 어떻게 돌리는지를 안내합니다. 기준일: 2026-12-11.

## 1. 기능 지도

| FR | 기능 | 코드 | API · 작업 | 테스트 |
| --- | --- | --- | --- | --- |
| FR-05·07·08 | 컴파일: LLM(또는 Mock) → 문서별 구조 검증 → 출처 검증 → 실패 문서만 1회 수리 → 내부 링크 → 버전 저장 | `wiki/compiler/service.py`, `wiki/validator/citations.py`, `wiki/compiler/links.py`, `wiki/sentences.py` | `POST /api/wiki/compile/` → 컴파일 Job | `test_compile.py`, `test_citations.py`, `test_links.py`, `test_sentences.py` |
| FR-07 | 비동기 Job, 같은 입력 Job 하나만(advisory lock), 버려진 Job 정리, 도메인 실패 사유 기록 | `wiki/jobs.py`, `wiki/locks.py` | `GET /api/jobs/{job_id}/` | `test_jobs.py` |
| FR-09·10·11 | 위키 목록·상세(출처 포함)·직접 편집 저장(마커 승계, `user_edited`, `409`) | `wiki/views.py`, `wiki/services.py: save_user_edit` | `GET /api/wiki/pages/`, `GET·PUT /api/wiki/pages/{page_id}/` | `test_wiki_api.py` |
| FR-15·16 | 버전 목록·롤백(항상 새 버전)·타임라인 `sources` | `wiki/review/views.py`, `wiki/review/services.py` | `GET …/versions/`, `POST …/rollback/` | `test_versions_api.py` |
| FR-05·06 | 스키마 생성(`RulesJson` 검증)·대화형 스키마(턴마다 새 revision) | `wiki/schema/` | `GET·POST /api/schemas/`, `POST /api/schemas/chat/` | `test_schema_api.py` |
| FR-12·14 | Dreaming: 처리 대상 선택 → 후보 검색 → LLM op → add 자동 반영 / replace·delete·보호 문서는 Proposal | `wiki/services.py: run_dreaming` | `POST /api/internal/dreaming/run/`(내부 토큰) ← `dags/dreaming_dag.py` | `test_dreaming.py`, `test_dag_helper.py` |
| FR-13·14 | 제안 목록·결정(문장 단위 락)·모닝 브리핑 | `wiki/review/services.py` | `GET /api/proposals/`, `POST /api/proposals/{id}/decision/`, `GET /api/briefing/latest/` | `test_review_api.py` |
| FR-04 연결 | 토픽 수집 DAG(KST 02:00) → Dreaming(KST 03:00) | `dags/topic_collect_dag.py`, `dags/internal_api.py` | `POST /api/internal/topics/collect/`(T22, 최수빈) | `test_dreaming.py`(topic 원문) |
| 공용 | 버전 쓰기 단일 경로(불변 이력, 인용·관계 저장, no-op, 커밋 뒤 재색인) | `wiki/versions.py: create_version` | 모든 버전 생성 경로 | 위 테스트 전체 |
| 공용 | 내부 토큰 permission, 개발용 인증 우회, 에러 형식 | `config/authentication.py`, `config/exceptions.py` | `/api/internal/...`, 모든 API | `test_auth_and_errors.py` |

## 2. 실행·운영 명령 (`backend/`에서)

| 목적 | 명령 |
| --- | --- |
| 테스트·린트 | `POSTGRES_HOST=localhost .venv/bin/pytest -q` · `.venv/bin/ruff check . && .venv/bin/ruff format --check .` |
| 시드 적재 | `python manage.py migrate && python manage.py loaddata demo` |
| 빈 위키 시드 적재 | `python manage.py migrate && python manage.py loaddata demo_sources` (시연 대본처럼 위키 없이 시작, 녹화 재생용) |
| 시연 원문 03~05 넣기 | `python manage.py loaddata dreaming` (PR #17) |
| 검색 색인 다시 만들기 | `python manage.py reindex_wiki` (PR #17, `search_rag` 구현 병합 후) |
| 실제 LLM 출력 녹화 | `python manage.py record_llm compile|dreaming --name …` (`seeds/llm_recordings/README.md`) |
| Dreaming 수동 실행 | Airflow에서 `wiki_dreaming` 실행, 또는 `curl -X POST …/api/internal/dreaming/run/ -H "X-Internal-Token: …"` |
| DAG 파싱 확인 | `airflow dags list-import-errors` (로컬 DAG는 일시정지 상태로 생성되므로 시연 전 켜기) |

시연 DB를 처음 상태로 돌리는 절차는 `backend/seeds/README.md`의 "시연 리셋 절차"(PR #17)에 있습니다.

**IT01 백엔드 스모크** (12/11 통합용, `jq` 필요). 서버를 `USE_MOCK_LLM=true`·`DEV_BYPASS_AUTH=true`로 띄우고 `loaddata demo_sources`를 적재한 DB에서 돌립니다. 컴파일은 녹화를 재생해 문서 6개를 만듭니다. 본문은 파일로 보냅니다(셸 `echo`가 JSON 안의 `\n`을 줄바꿈으로 바꾸는 일을 피하려고).

```bash
API=http://localhost:8000/api
JOB=$(curl -s -X POST "$API/wiki/compile/" -H 'Content-Type: application/json' \
  -d '{"source_document_ids":["00000002-0000-4000-8000-000000000001","00000002-0000-4000-8000-000000000002"],"schema_id":"00000005-0000-4000-8000-000000000001"}' | jq -r .job_id)
until [[ "$(curl -s "$API/jobs/$JOB/" | jq -r .status)" =~ ^(succeeded|failed)$ ]]; do sleep 2; done
curl -s "$API/jobs/$JOB/" | jq '{status, error_message, result_summary}'          # succeeded, pages_created 6
curl -s "$API/wiki/pages/" | jq '{count, slugs: [.results[].slug]}'                # count 6
PAGE=$(curl -s "$API/wiki/pages/" | jq -r '.results[] | select(.slug=="chunking") | .id')
curl -s "$API/wiki/pages/$PAGE/" | jq '{base_version_no: (.current_version_no - 1), body_md: (.version.body_md + "\n편집 확인 문장.")}' > /tmp/it01_stale.json
curl -s "$API/wiki/pages/$PAGE/" | jq '{base_version_no: .current_version_no, body_md: (.version.body_md + "\n편집 확인 문장.")}' > /tmp/it01_put.json
curl -s -o /dev/null -w '%{http_code}\n' -X PUT "$API/wiki/pages/$PAGE/" -H 'Content-Type: application/json' --data-binary @/tmp/it01_stale.json   # 409
curl -s -o /dev/null -w '%{http_code}\n' -X PUT "$API/wiki/pages/$PAGE/" -H 'Content-Type: application/json' --data-binary @/tmp/it01_put.json     # 200
```

## 3. 환경변수

| 변수 | 뜻 | 기본 |
| --- | --- | --- |
| `USE_MOCK_LLM` | `true`면 LLM 대신 녹화 재생 → 기계적 Mock | 테스트는 항상 `true` |
| `DEV_BYPASS_AUTH` | `true`면 `demo@local`로 인증 | MVP 1 로컬 |
| `INTERNAL_API_TOKEN` | DAG가 내부 엔드포인트·Job 조회에 쓰는 토큰. 비면 내부 엔드포인트는 항상 `401` | 운영은 강한 값으로 |
| `LLM_API_KEY` | 서버 기본 키 하나. 공급자·주소·임베딩 가능 여부는 키 접두사로 정함(`S16` GMS, `sk-ant-` Anthropic, `AIza` Gemini, `sk-proj-` OpenAI). 사용자가 `/api/llm-settings/`에서 공급자를 연결하면 그쪽이 우선(PR #34) | `replace-me` |
| `LLM_MODEL`·`LLM_LIGHT_MODEL`·`EMBEDDING_MODEL`·`EMBEDDING_DIM` | 모델 이름만 고름(비우면 공급자 기본값). 임베딩을 못 만드는 키면 `search_rag`가 키워드 검색으로 내려감(`docs/SPEC.md` §5) | 빈 값·`768` |
| `LLM_SUBSCRIPTION_CLIS` | 구독 CLI(`claude_cli`·`codex_cli`) 연결을 운영자가 켬(PR #35). 배포 서버에서는 비워 둠(ADR 0003) | 빈 값(끔) |
| `DJANGO_BEHIND_HTTPS_PROXY`·`CSRF_TRUSTED_ORIGINS` | Nginx HTTPS 뒤 절대 URL·CSRF (PR #16) | `false`·빈 값 |
| `ALERT_WEBHOOK_URL` | DAG 실패 알림 웹훅 (PR #18) | 빈 값(알림 안 함) |

## 4. PR과 병합 순서

| PR | 내용 | 상태 |
| --- | --- | --- |
| #9 → #10 → #11 → #12 → #13 → #14 | 컴파일·위키 API·버전·Dreaming·검수·타임라인 (스택) | 병합 |
| #15~#23, #25 | 기획서, 운영 settings, 시연 데이터·재색인 명령, 배치 실패 알림, 녹화 Mock, 인계 노트, 503, LLM·임베딩 키 분리, 실제 LLM 녹화 4건, 문서 윤문 | 병합 |
| #24, #26, #36 | Notion·업로드 수집(최수빈), `config/urls.py`에 `include("collector.urls")`, #24 리뷰 수정 | 병합 |
| #27~#33 | 상태·예시 정정, IT01 스모크 키트, 명세 테스트 보강, 검색 ADR, GMS 게이트웨이, 점검 결함 수정, ADR 보완안 | 병합 |
| #34 → #35, #37~#39 | BYOK 다중 연결과 모델 선택, 구독 CLI 래퍼, 자리표시 비밀값 차단, 이력 일괄 수정 차단, 제안 예시 정정 | 병합 |
| `feat/T21-mvp1-demo` | MVP 1 시연본: DB 검색·챗봇(`search_rag`), 원문·청크·토픽 API와 Google 로그인(`collector`), Vue 화면 전체(`frontend`). 각 디렉터리 `README.md`가 인계 노트 | PR 전 |

- 스택 PR은 앞 PR이 병합되면 GitHub이 다음 PR의 base를 바꿉니다. 리뷰 반영은 결함이 생긴 브랜치에서 고친 뒤 위로 merge해 전파했습니다(force-push 없음).
- 다른 세션의 독립 리뷰가 #9~#13에서 BLOCKER 14건을 지적했고 모두 반영했습니다. #14는 승인됐습니다. 각 PR 댓글에 항목별 대응이 있습니다.
- 마이그레이션: `wiki/migrations/0003_job_created_at.py`(PR #10)가 `job.created_at`을 추가합니다.

## 5. 검증 증빙 (2026-12-10~11)

- 12/11 `main`(#23까지): pytest 293개 통과, ruff 통과.
- 12/11 IT01 백엔드 스모크(위 명령, 빈 위키·Mock 녹화 재생): 컴파일 `202` → `succeeded`(문서 6) → 목록 6 → 구버전 PUT `409` → PUT `200`. 같은 서버에서 Dreaming 내부 엔드포인트는 `search_wiki` 미구현으로 `failed`(`INTERNAL_ERROR`).
- 12/10 스택 맨 위(#19)에서 pytest 275개 통과, ruff 통과(PostgreSQL 16 로컬 컨테이너, `USE_MOCK_LLM=true`).
- Airflow 2.10.4 공식 이미지로 `DagBag` 파싱: import 오류 없음, `topic_collect`(`0 17 * * *`)·`wiki_dreaming`(`0 18 * * *`), `catchup=False`, 재시도 1회, 실패 콜백 `notify_failure`.
- 로컬 E2E 스모크(빈 DB): `migrate` → `loaddata demo` → 컴파일 `202` → 폴링 `succeeded` → 목록 → 구버전 PUT `409` → PUT `200`.
- 동시성 테스트(같은 입력 Job, 같은 이름 스키마)는 잠금을 뺐을 때 실패하는 것까지 확인했습니다.

## 6. 알려진 한계와 외부 게이트

| 항목 | 상태 | 풀리는 조건 |
| --- | --- | --- |
| 검색 품질 | `search_wiki`가 DB에서 섹션 BM25를 직접 계산(형태소 분석·임베딩 없음). Dreaming·챗봇은 동작하고 재색인은 할 일이 없음 | ES(T16), `backend/search_rag/README.md` |
| 실제 LLM 품질 | 녹화 4건(컴파일 1·Dreaming 3, 2026-12-10)만 실제 호출로 확인함. 시연 전 실제 LLM으로 대본을 한 번 더 돌려 볼 것 | `seeds/llm_recordings/README.md` |
| 토픽 자동 수집 | `topic_collect` DAG가 부르는 `POST /api/internal/topics/collect/`가 없어 404 | T22(최수빈), `backend/collector/README.md` |
| Google 로그인 | 구현했지만 실제 Google 계정으로 끝까지 로그인해 보지 않음 | `.env`에 클라이언트 ID·보안 비밀·허용 이메일을 넣고 `DEV_BYPASS_AUTH=false`로 확인 |
| 운영 배포 | 운영 compose의 backend·nginx·airflow가 TODO, 엔트리포인트가 `runserver` | T20(최수빈). Nginx는 `Host`·`X-Forwarded-Proto` 전달 필요 |
| 버려진 Job | heartbeat 없이 시간 기준(10분 `queued`, 2시간 `running`)으로만 판단 | 장시간 작업이 생기면 기준 조정 |
| 팀 합의 대기 | `AGENTS.md` §7.3 문서 단위 부분 성공(`feat/T21-mvp1-demo`에서 코드에 맞춰 문구를 고침, 팀 확인 필요), §6.1 재색인 시점, `news` 채널 범위 | README "팀이 정해야 할 결정"(PR #15) |
