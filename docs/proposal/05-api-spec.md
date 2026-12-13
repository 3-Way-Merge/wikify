# 5. API 명세 (F1205)
> 서비스 기획서의 한 절이다. 전체 목차와 표기 범례는 저장소 최상위 README.md에 있다.

표기는 README 범례를 따른다.

**기준 문서**: 경로·메서드는 `docs/SPEC.md` §7, 요청·응답 키는 `docs/contracts/api_examples.json`, 에러 형식은 `docs/CONVENTIONS.md` §3, 테이블·컬럼은 `docs/DB_SPEC.md`(→ 3절(3.5))를 따른다. 이 절은 그 계약을 화면(S01~S09) 기준으로 다시 묶었을 뿐 새 이름을 짓지 않는다. 계약이 바뀌면 위 문서를 먼저 고치고 이 절을 맞춘다.

**읽는 법**
- 표의 `#`은 이 절에서 붙인 API 번호(1~25)이고 본문에서는 "13번"처럼 쓴다. 풀 리퀘스트는 항상 "PR #10"처럼 쓴다.
- 표의 경로·필드·상태 코드는 따로 표시하지 않았으면 [확인]이다. 문서와 코드를 읽어 확인했고 API를 실행해 보지는 않았다.
- 화면 값의 출처는 2절(2.6), 화면 문구는 2절(2.7), 응답 시간 목표는 2절(2.3), AI 호출 수는 4절(4.5), 결정의 근거는 6절의 DR 번호가 기준이다.

**최신 예시를 보는 곳**
- `docs/contracts/api_examples.json`: 엔드포인트 25개의 요청·응답 예시. 최상위 키는 `"<METHOD> <경로>"`이고 형식은 `docs/contracts/README.md`에 있다. `backend/wiki/tests/test_api_examples.py`가 키가 정확히 25개인지, 모든 키가 snake_case인지, 토큰처럼 보이는 문자열이 없는지 검사한다.
- 실행 중인 백엔드의 `/api/docs/`(Swagger UI)와 `/api/schema/`(OpenAPI JSON)는 인증 없이 열린다(`backend/config/settings.py`의 `SPECTACULAR_SETTINGS`). 연결된 엔드포인트만 나오는데 지금 `backend/config/urls.py`에는 `wiki.urls`만 연결돼 있다. `/api/schema/`(API 문서)와 `/api/schemas/`(위키 스키마)는 서로 다른 경로다.
- 프론트 Mock 폴더 `frontend/src/mocks/`는 아직 비어 있다. `api_examples.json`을 그대로 옮겨 쓴다 [가정].

**구현 현황 (2026-12-10)**
- main 병합 14개: 10번 `GET /api/schemas/`(T08), 14번 `GET /api/jobs/{job_id}/`(T28), 그리고 홍석진의 PR #10~#14로 병합된 12개. PR #14는 18번 응답에 `sources`를 더했다.
- 계약만 있음 11개: `collector/` 9개(1~9번, 최수빈), `search_rag/` 2개(24·25번, 김혜현). 두 앱에는 아직 `urls.py`가 없다. 만들면 `config/urls.py`에 연결할 한 줄을 홍석진에게 요청한다(`AGENTS.md` §4).

## 5.1 공통 규칙

| 항목 | 규칙 |
| --- | --- |
| 경로 | `/api/` 아래에 소문자 복수형 명사를 쓰고 끝에 `/`를 붙인다. 동작은 메서드로 나눈다(`GET` 조회, `POST` 생성·실행, `PUT` 저장, `DELETE` 삭제). 이미 잠긴 동작형 경로(`compile`, `rollback`, `decision`, `chat`, `upload`, `internal/.../run`·`collect`)는 `docs/SPEC.md` §7 그대로 둔다. 경로의 ID는 `<uuid:...>` 변환기로 받으므로 UUID 형식이 아니면 아래 에러 형식이 아니라 Django 기본 404 페이지가 나온다 |
| 필드 | 요청·응답 모두 snake_case이고 프론트도 camelCase로 바꾸지 않는다 |
| 시간 · ID | 시간은 UTC ISO 8601에 `Z`를 붙인다(예 `2026-12-07T09:00:00Z`). KST 변환은 화면에서만 한다. ID는 UUID 문자열이다 |
| 사용자 인증 | MVP 1은 `DEV_BYPASS_AUTH=true`이면 모든 요청을 `demo@local`로 인증한다. MVP 2는 1번이 준 `access_token`을 `Authorization: Bearer`로 보낸다 [가정: T14 미구현. 미인증 응답의 `WWW-Authenticate`는 이미 `Bearer`다]. 인증 없이 사용자 API를 부르면 `401 UNAUTHORIZED`다 |
| 내부 인증 | `/api/internal/...`은 사용자 인증과 상관없이(`DEV_BYPASS_AUTH=true`여도) `X-Internal-Token`이 `INTERNAL_API_TOKEN`과 같아야 한다. 설정값이 비어 있으면 항상 거부한다. 14번만 사용자 인증과 내부 토큰 중 하나면 된다. DAG가 Job 결과를 폴링하기 때문이다(→ 6절(DR10)) |
| 목록 | 응답은 `{count, next, previous, results}`이고 `?page=N`으로 넘기며 페이지당 50건이다 [확인: `backend/config/settings.py` `PAGE_SIZE`]. 목록별 정렬은 5.4에 적었다 |
| 비동기 | `202 {job_id, job_type, status: "queued"}`를 돌려준 뒤 14번을 2~3초마다 폴링한다(`queued → running → succeeded \| failed`). 컴파일(13번)과 Dreaming(23번)은 같은 입력의 Job이 대기·실행 중이면 새로 만들지 않고 그 `job_id`를 돌려준다. 조회와 생성을 입력별 PostgreSQL advisory lock으로 묶어 동시에 요청해도 Job은 하나만 만든다. 이때 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job은 버려진 것으로 보고 `failed`(`INTERNAL_ERROR`)로 정리한 뒤 새 Job을 시작한다 [확인: `backend/wiki/jobs.py` `start_job_once`] |
| 에러 | `{error_code, message, detail}`. 정해진 `detail`이 없으면 `{}`다(→ 5.2) |
| 쓰기 뒤 색인 | 위키 버전을 만드는 쓰기(13·17·19·21·23번)는 DB 커밋 직후 같은 요청(Job이면 Job 스레드) 안에서 `reindex_wiki_page`를 부른다. 그래서 동기 API의 응답은 재색인이 끝난 뒤에 나간다. 색인이 실패해도 응답은 성공이고 로그만 남으므로 ES가 PostgreSQL보다 늦을 수 있다(→ 6절(DR9)) [확인: `backend/wiki/versions.py`]. 지금은 `reindex_wiki_page`가 `NotImplementedError`라 경고 로그만 남는다 |

## 5.2 상태 코드와 에러 코드

- `message`는 아래 문구 그대로 온다. 화면에 어떤 문구를 보일지는 2절(2.7)이 정한다.
- 400·404·사용자 401의 기본 문구가 영어인 것은 `LANGUAGE_CODE`를 설정하지 않았기 때문이다 [확인: `backend/config/settings.py`].
- Job 안에서 난 에러는 HTTP 응답이 아니다. 14번의 `error_message`에 `<error_code>: <고정 문구>` 형식으로 남는다. 예외 문구와 자격 정보는 남기지 않는다 [확인: `backend/wiki/jobs.py`].

| 상태 | `error_code` | 언제 | 현재 `message` |
| --- | --- | --- | --- |
| 200 | — | 성공. 결과가 없어도 200이다(빈 목록, 빈 브리핑, 근거 부족 답변) | — |
| 201 | — | 7번 `POST /api/topics/`, 11번 `POST /api/schemas/` | — |
| 202 | — | 비동기 작업 시작(2·3·9·13·23번) | — |
| 204 | — | 8번 토픽 삭제. 본문 없음 | — |
| 400 | `INVALID` | 요청 값 검증 실패. 필드별 오류는 `detail`에 담긴다 | `Invalid input.`(DRF 기본 문구) |
| 400 | `NOTION_AUTH_ERROR` | Notion 토큰이나 페이지 권한 오류. 요청 때 판정하면 2번이 400으로 응답하고, 수집 Job 안에서 나면 Job이 `failed`가 되고 `error_message`에 남는다 | `Notion 토큰 인증에 실패했거나 페이지 접근 권한이 없습니다.` `docs/CONVENTIONS.md`에는 502/400이 함께 적혀 있고 언제 502인지는 [미확인] |
| 401 | `UNAUTHORIZED` | 사용자 미인증, OAuth 코드 무효, 내부 토큰 누락·불일치 | 각각 `Authentication credentials were not provided.`(DRF 기본), `Google OAuth 인증 코드가 유효하지 않습니다.`, `유효한 내부 인증 토큰이 필요합니다.` |
| 404 | `NOT_FOUND` | 경로의 ID에 해당하는 데이터가 없음 | `No WikiPage matches the given query.` 형식(Django 기본 문구). UUID 형식이 아닌 경로는 5.1 참고 |
| 409 | `VERSION_CONFLICT` | 17번 편집 저장의 `base_version_no`가 현재 버전과 다를 때(`detail` 3키). 21번 수락 때 대상 문장이 제안 당시와 달라졌을 때(`detail`은 `{}`, → 6절(DR11)) | 17번은 `기준 버전이 최신이 아닙니다. 새로고침 후 다시 시도하세요.`, 21번은 `제안의 기준 버전이 최신 위키 버전과 달라 수락할 수 없습니다.` 21번 문구는 버전 단위로 읽히지만 실제 판정은 문장 단위다(→ 5.7) |
| 409 | `PROPOSAL_NOT_PENDING` | 이미 수락·거절한 제안 | `이미 처리된 제안입니다.` |
| 409 | `DUPLICATE_SOURCE` | 같은 원문을 다시 등록. `detail.document_id`에 기존 문서가 담긴다 | `이미 동일한 내용의 원문이 수집되어 있습니다.` |
| 422 | `CITATION_VERIFICATION_FAILED` | HTTP 응답으로는 나오지 않는다. 컴파일에서 검증을 통과한 문서가 0건일 때와 Dreaming에서 원문이 검증에 실패할 때 쓴다. Job `error_message`와 13번 `failed_pages[].error_code`로만 보인다 | `인용문이 원문 구간과 일치하지 않아 위키 반영을 중단했습니다.` |
| 502 | `LLM_OUTPUT_INVALID` | LLM 응답을 쓸 수 없음. 구조 오류, 응답 거부, 출력 잘림이 모두 여기로 온다 [확인: `backend/wiki/llm.py`]. 12번은 502로 응답하고 컴파일·Dreaming에서는 Job 실패 사유나 문서별 실패 코드로 남는다 | `LLM 응답을 해석하지 못했습니다.` |
| 500 | `INTERNAL_ERROR` | 처리하지 못한 예외(예: AI API 인증 오류). 연결 실패·시간 초과·호출 한도·공급자 서버 오류는 503으로 간다(PR #21). 예외 문구는 로그에만 남긴다. Job에서는 `INTERNAL_ERROR: 작업 중 오류가 발생했습니다.`로 기록하고 버려진 Job을 정리할 때도 같은 문구를 쓴다 | `서버 오류가 발생했습니다.` |
| 503 | `SERVICE_UNAVAILABLE` | 검색 서버(ES)나 외부 AI API에 닿지 못하거나(연결 실패·시간 초과) 그쪽이 받지 못할 때(호출 한도·서버 오류·과부하). **동기 API**: 12번(대화형 스키마)은 503으로 응답하고 [확인: PR #21], 24번(챗봇)도 같은 클래스 `config.exceptions.ServiceUnavailable`로 503을 낸다 [가정: 김혜현 구현]. **비동기 Job**: 이미 202를 돌려준 컴파일·Dreaming은 `failed`가 되고 `error_message`에 `SERVICE_UNAVAILABLE: …`을 남긴다(Dreaming은 그 원문만 실패하고 다음 실행에서 다시 고름) [확인: PR #21]. 저장 직후 재색인처럼 응답과 분리된 호출의 장애는 503으로 바꾸지 않고 로그만 남긴다 [확인]. 규칙의 기준은 `docs/CONVENTIONS.md` §3 | `검색 서버나 외부 AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.` |

## 5.3 API 목록 ① 요청과 응답 (25개)

| # | 메서드 · 경로 | 화면 | 요청 값 | 성공 응답 항목 | 구현 (12/10) |
| --- | --- | --- | --- | --- | --- |
| 1 | `POST /api/auth/google/` | S01 | `code`, `redirect_uri` | `access_token`, `token_type`, `expires_in`, `user{email, name}` | 미구현(T14) |
| 2 | `POST /api/sources/notion/` | S02 | `notion_token`, `page_url` | 202, `job_type=collect` | 미구현(T05) |
| 3 | `POST /api/sources/upload/` | S02 | `source_type`(url·text·pdf), `title`, 그리고 `url`·`text`·`file` 중 하나(pdf는 `multipart/form-data`) | 202, `job_type=collect` | 미구현(T05·T06) |
| 4 | `GET /api/sources/` | S02, S08 | `page` | 목록: `id`, `topic_id`, `source_type`, `external_id`, `title`, `original_url`, `collected_at`, `latest_version_no` | 미구현(T07) |
| 5 | `GET /api/chunks/{chunk_id}/` | S03, S05 | 경로 `chunk_id` | `id`, `source_version_id`, `version_collected_at`, `locator`, `body_text`, `ordinal`, `document{id, title, source_type, original_url, collected_at}`. `version_collected_at`은 이 청크가 속한 원문 버전의 수집 시각(`source_version.created_at`, 팝오버의 "수집 당시 날짜"), `document.collected_at`은 문서를 처음 수집한 시각이다 | 미구현(T07). `version_collected_at`은 이 PR에서 계약에 추가 제안 |
| 6 | `GET /api/topics/` | S08 | `page` | 목록: `id`, `keyword`, `channel`, `exclude_rules`, `is_active`, `created_at` | 미구현(T22) |
| 7 | `POST /api/topics/` | S08 | `keyword`, `channel`, `exclude_rules`(선택). `channel`은 계약상 news·rss·arxiv이지만 `news`는 쓸 수 있는 소스가 없어 팀 결정 전까지 미지원이다 [미확인: → 6절(DR19)] | 201, 6번 항목 1건 | 미구현(T22) |
| 8 | `DELETE /api/topics/{topic_id}/` | S08 | 경로 `topic_id` | 204, 본문 없음 | 미구현(T22) |
| 9 | `POST /api/internal/topics/collect/` | 없음(Airflow `topic_collect`) | `{}`, `X-Internal-Token` | 202, `job_type=topic` | 미구현(T22). DAG는 PR #14 |
| 10 | `GET /api/schemas/` | S02, S07 | `page` | 목록: `id`, `name`, `mode`, `revision`, `rules_json`, `created_at` | main(T08) |
| 11 | `POST /api/schemas/` | S07 | `name`, `mode`, `rules_json` | 201, 10번 항목 1건. `revision`은 서버가 정한다 | PR #11 |
| 12 | `POST /api/schemas/chat/` | S07 | `schema_id`(선택, null 가능), `message` | `schema{10번 항목}`, `reply` | PR #13 |
| 13 | `POST /api/wiki/compile/` | S02 | `source_document_ids[]`, `schema_id` | 202, `job_type=compile` | PR #10 |
| 14 | `GET /api/jobs/{job_id}/` | S02, DAG | 경로 `job_id` | `job_id`, `job_type`, `status`, `result_summary`, `error_message`, `started_at`, `finished_at`. DB의 `job.created_at`은 버려진 Job 판단에만 쓰고 응답에 넣지 않는다 | main(T28) |
| 15 | `GET /api/wiki/pages/` | S03 좌, S09 | `page` | 목록: `id`, `slug`, `title`, `current_version_no`, `user_edited`, `updated_at`, `pending_proposal_count` | PR #10 |
| 16 | `GET /api/wiki/pages/{page_id}/` | S03 중·우 | 경로 `page_id` | `id`, `slug`, `title`, `current_version_no`, `user_edited`, `updated_at`, `version{id, version_no, schema_id, body_md, metadata_json, change_summary, author_type, created_at, sentences[{sentence_id, text, user_edited, citations[{source_chunk_id, quote_text, original_url}]}]}` | PR #10 |
| 17 | `PUT /api/wiki/pages/{page_id}/` | S03 에디터 | `base_version_no`, `body_md`, `change_summary`(선택). `slug`·`title`은 받지 않는다 | 16번과 같은 형식(새 버전) | PR #10 |
| 18 | `GET /api/wiki/pages/{page_id}/versions/` | S06, S09 | 경로 `page_id`, `page` | 목록: `id`, `version_no`, `body_md`, `change_summary`, `author_type`, `created_at`, `sources[{document_id, title, original_url, collected_at}]`. `sources`는 그 버전에서 새로 인용한 원문 버전이고 이 `collected_at`은 그 원문 버전을 수집한 시각이다(→ 6절(DR16)) | PR #11, PR #14(`sources`) |
| 19 | `POST /api/wiki/pages/{page_id}/rollback/` | S06 | `version_no` | 16번과 같은 형식(`author_type=rollback`, `change_summary`는 `버전 N으로 되돌리기`) | PR #11 |
| 20 | `GET /api/proposals/` | S05 | `page` | 목록(`pending`만): `id`, `wiki_page_id`, `base_version_id`, `reason`, `candidate_json{before_text, after_text, citations[{source_chunk_id, quote_text}], op, sentence_id, section_title, change_summary, source_version_id}`, `status`, `wiki_page_title`. `source_version_id`는 제안을 만든 원문 버전이다(`docs/DB_SPEC.md` §9) | PR #13 |
| 21 | `POST /api/proposals/{proposal_id}/decision/` | S05 | `decision`(accept·reject) | `id`, `status`, `wiki_page_id`, `new_version_no`(reject이면 null) | PR #13 |
| 22 | `GET /api/briefing/latest/` | S04 | 없음 | `job_id`, `finished_at`, `result_summary{sources_read, pages_updated, proposals_created}`, `updated_pages[{wiki_page_id, title, change_summary}]`, `pending_proposal_count` | PR #13 |
| 23 | `POST /api/internal/dreaming/run/` | 없음(Airflow `wiki_dreaming`) | `{}`, `X-Internal-Token` | 202, `job_type=dreaming` | PR #12 |
| 24 | `POST /api/chat/` | S03 우 챗봇 | `question`, `retrieval_mode`(keyword·vector·hybrid) | `chat_log_id`, `answer`, `citations[{wiki_page_id, version_id, section_title, source_chunk_id, quote_text, original_url}]`, `retrieval_mode`, `latency_ms` | 미구현(T17) |
| 25 | `GET /api/chat/logs/` | S03 우 챗봇 | `page` | 목록: `id`, `question`, `answer`, `citations_json`, `retrieval_mode`, `latency_ms`, `created_at` | 미구현(T17) |

- 날짜 키: 5번의 `document.collected_at`은 문서 최초 수집 시각, 5번의 `version_collected_at`과 18번 `sources[].collected_at`은 인용한 원문 버전의 수집 시각이다. FR-10 "수집 당시 날짜"는 `version_collected_at`으로 확인한다. 날짜 기준은 3절(3.3)에 있다.
- `api_examples.json`의 6번 예시에는 `channel: "news"` 행이 그대로 있다. 7번 예시는 `rss`다.

## 5.4 API 목록 ② 데이터, 최신성, 결과 없음, 오류

모든 사용자 API에 공통인 `401`은 "주요 오류" 칸에서 뺐다. 작업 이름과 스케줄은 4절(4.1), 처리 대상과 재처리 기준은 4절(4.4)에 있다.

| # | 조회(R) · 쓰기(W) 데이터 | 최신성(데이터 갱신 주기) | 결과 없음 | 주요 오류 |
| --- | --- | --- | --- | --- |
| 1 | 외부 Google OAuth. W: Django 기본 사용자(12개 테이블 밖) [가정] | 요청 시 | 해당 없음(단건 처리) | 401 `UNAUTHORIZED`(코드 무효), 400 `INVALID` |
| 2 | W: `job`(collect). 이 Job이 외부 Notion API에서 받아 `source_document`·`source_version`·`source_chunk`에 적재하고, 이미지는 `LOCAL_MEDIA_ROOT`에 저장 | 요청 시 시작, 원문은 Job이 끝나면 반영 | 해당 없음(202) | 400 `NOTION_AUTH_ERROR`, 400 `INVALID`. Job 안의 실패는 14번 `error_message` |
| 3 | 2번과 같음(외부 URL·PDF, 텍스트) | 요청 시 시작 | 해당 없음(202) | 409 `DUPLICATE_SOURCE`, 400 `INVALID` |
| 4 | R: `source_document`, 문서별 최신 `source_version.version_no` | 수동 수집은 Job이 끝나면 바로. 토픽 수집은 매일 KST 02:00(→ 6절(DR18)). Notion 증분 수집(T19)의 실행 주기는 [미확인] | 200 빈 목록 | 없음 |
| 5 | R: `source_chunk` → `source_version` → `source_document` | 불변(수집 당시 스냅샷) | 해당 없음(단건, 없으면 404) | 404 `NOT_FOUND` |
| 6 | R: `topic` | 요청 즉시 | 200 빈 목록 | 없음 |
| 7 | W: `topic` | 즉시 | 해당 없음(쓰기) | 400 `INVALID`. `UNIQUE(keyword, channel)` 위반 때의 응답은 [미확인] |
| 8 | W: `topic` 삭제 | 즉시 | 해당 없음(쓰기) | 404 `NOT_FOUND` |
| 9 | R: `topic`. W: `job`(topic). 이 Job이 활성 토픽마다 외부 소스(arXiv API·GeekNews RSS, → 3절(3.1))에서 받아 `LLM_LIGHT_MODEL`로 거른 뒤 `source_*`에 `source_type=topic_auto`로 적재 [가정: T22 미구현] | 매일 KST 02:00(UTC `0 17 * * *`) | 수집 0건이어도 Job 성공 [가정]. 토픽 Job의 `result_summary` 형식은 [미확인] | 401 `UNAUTHORIZED`(내부 토큰) |
| 10 | R: `wiki_schema`(`created_at`, `id` 오름차순) | 즉시(새 revision 포함) | 200 빈 목록. 프리셋 3종은 마이그레이션이 아니라 `loaddata demo` fixture로만 들어가므로 적재 전에는 비어 있고 적재 뒤에는 3건 이상이다 [확인: `backend/seeds/README.md`] | 없음 |
| 11 | W: `wiki_schema`. `revision`은 같은 `name`의 최대값 + 1이고 이름별 advisory lock 안에서 정하므로 동시에 만들어도 겹치지 않는다 [확인: `backend/wiki/schema/services.py` `create_schema`] | 즉시 | 해당 없음(쓰기) | 400 `INVALID`(`rules_json`이 `docs/SPEC.md` §8.3 위반, `mode` 값 오류, 필수 값 누락) |
| 12 | R: 기준 `wiki_schema`. W: 새 `wiki_schema`(`mode=chat`, 11번과 같은 함수로 revision 결정, 기준 행은 바꾸지 않음, → 6절(DR14)). `LLM_MODEL`을 턴당 1~2회 부른다. 해석 실패나 규칙 위반이면 1회 다시 부른다(호출 수 → 4절(4.5)) | 즉시 | 해당 없음(쓰기) | 400 `INVALID`(없는 `schema_id`, `message` 누락). 502 `LLM_OUTPUT_INVALID`(2회 모두 실패, 행을 만들지 않음). AI API 장애(연결 실패·시간 초과·호출 한도·공급자 서버 오류)는 503 `SERVICE_UNAVAILABLE` [확인: PR #21]. Mock LLM으로 `schema_id` 없이 부르면 프리셋 `개념 위키`(가장 낮은 revision)를 기준으로 쓰므로 fixture가 없으면 500이다 [확인: 코드] |
| 13 | R: `wiki_schema`, 선택한 원문의 최신 `source_version`·`source_chunk`, 기존 `wiki_page`. W: `job`(compile). 이 Job이 `wiki_page`·`wiki_version`(`llm`)·`wiki_citation`·`wiki_relation`을 쓰고 ES `wiki_sections`를 재색인. `LLM_MODEL`은 묶음당 최대 3회(첫 호출, 해석 실패 시 재호출 1회, 실패 문서 수리 1회) | DB는 Job이 성공하면 바로, ES는 커밋 직후. 같은 입력(스키마·원문 최신 버전·모델·Mock 여부)이면 진행 중인 Job을 재사용 | 해당 없음(202). 바뀐 문서가 없으면 Job은 성공이고 `pages_created`·`pages_updated`가 0이다(→ 6절(DR6)) | 400 `INVALID`(빈 목록, 없는 스키마, 청크 없는 원문). Job 실패 사유: `CITATION_VERIFICATION_FAILED`(통과 문서 0건), `LLM_OUTPUT_INVALID`(첫 응답을 두 번 모두 해석 못 함), `INTERNAL_ERROR`. 문서별 실패는 `result_summary.failed_pages[{slug, error_code}]`에 남고 통과한 문서는 저장된다(→ 6절(DR5)). 코드는 `LLM_OUTPUT_INVALID`(그 문서만 키 누락·자료형 오류), `CITATION_VERIFICATION_FAILED`(인용 불일치, 마커 없는 줄, 링크를 푼 뒤 마커가 달라짐), `VERSION_CONFLICT`(LLM을 기다리는 동안 그 문서에 새 버전이 생김)다. 검증 규칙은 4절(4.4)과 6절(DR4) |
| 14 | R: `job` | 실시간(워커 스레드가 상태를 기록) | 해당 없음(단건, 없으면 404) | 404 `NOT_FOUND`. 사용자 인증과 내부 토큰이 모두 없으면 401. 버려진 Job의 정리는 같은 입력으로 다시 시작할 때만 일어나므로 아무도 다시 시작하지 않으면 그 Job은 계속 `queued`·`running`으로 보인다 [확인: `backend/wiki/jobs.py`]. 프론트 폴링에는 상한이 필요하다 [가정] (→ 5.7) |
| 15 | R: `wiki_page`, `proposal`(pending 건수)(`title`, `id` 오름차순) | 요청 시점의 DB. 모든 쓰기가 커밋 즉시 반영 | 200 빈 목록 | 없음 |
| 16 | R: `wiki_page`, 현재 `wiki_version`, `wiki_citation` → `source_chunk` → `source_version` → `source_document`(`original_url`) | 즉시 | 해당 없음(단건, 없으면 404) | 404 `NOT_FOUND` |
| 17 | W: `wiki_version`(`author_type=user`), `wiki_citation`(남은 마커의 출처를 이어받음), `wiki_relation`·`category`(직전 버전에서 이어받음), `wiki_page`(`current_version_no`, `user_edited=true`, `updated_at`). LLM은 부르지 않는다. 재색인 | DB 즉시, ES는 커밋 직후 | 본문이 직전 버전과 같으면 새 버전과 재색인 없이 현재 상태를 200으로 | 409 `VERSION_CONFLICT`(`detail` 3키), 404, 400 |
| 18 | R: `wiki_version`(`version_no` 내림차순), `wiki_citation` → `source_chunk` → `source_version`·`source_document` | 즉시(불변 이력이 쌓임) | 문서가 있으면 버전은 항상 1건 이상. 새로 인용한 원문이 없는 버전(직접 편집 등)은 `sources: []` | 404 `NOT_FOUND` |
| 19 | R: 대상 `wiki_version`. W: 대상의 본문·문장·출처·관계·`category`를 복사한 새 `wiki_version`(`rollback`)·`wiki_citation`·`wiki_relation`, `wiki_page`(`user_edited`는 대상이 사용자 작성이거나 사용자가 고친 문장이 있으면 true). 재색인 | 즉시 | 해당 없음(쓰기). 대상 내용이 현재와 같아도 새 버전과 재색인을 남긴다 [확인: `backend/wiki/review/services.py`] | 404(없는 문서·버전), 400(`version_no` < 1) |
| 20 | R: `proposal`(pending), `wiki_page.title`(기준 버전이 최근인 순) | Dreaming(매일 KST 03:00)이 만들고, 결정하면 바로 목록에서 빠짐 | 200 빈 목록 | 없음 |
| 21 | W: `proposal.status`. accept이면 `wiki_version`(`proposal_accept`), `wiki_citation`, `wiki_page`도 쓰고 재색인. `candidate_json.op`대로 문장을 바꾸거나(`replace`), 지우거나(`delete`), 소제목 끝에 붙인다(`add`). `delete`를 수락해도 같은 번호의 중복 마커가 되살아나지 않는다 | 즉시 | 해당 없음(쓰기) | 409 `VERSION_CONFLICT`(대상 문장이 바뀜, → 6절(DR11)), 409 `PROPOSAL_NOT_PENDING`, 404, 400 |
| 22 | R: 가장 최근에 성공한 `job`(dreaming)의 `result_summary`, 그 `wiki_version_ids`의 `wiki_version`·`wiki_page`(제목순), 현재 pending `proposal` 수 | 집계는 하루 1회(KST 03:00 Dreaming). 실패한 밤에는 그 전 성공 결과가 보인다. `pending_proposal_count`만 요청 시점 값 | 200. `job_id`·`finished_at`·`result_summary`는 null, `updated_pages`는 `[]`(→ 6절(DR15)) | 없음 |
| 23 | R: 아직 처리하지 않은 문서별 최신 `source_version`·`source_chunk`, `search_wiki`(후보 문서). W: `job`(dreaming), `wiki_*`, `proposal`. `LLM_MODEL` 호출(원문당 횟수 → 4절(4.5)). 처리 대상 기준은 4절(4.4)과 6절(DR12) | 매일 KST 03:00(UTC `0 18 * * *`, → 6절(DR18)). 고정 입력 키라 한 번에 하나만 돈다 | 처리할 원문이 0건이면 Job은 성공이고 집계는 0이다 [확인: `backend/wiki/services.py` `run_dreaming`] | 401 `UNAUTHORIZED`(내부 토큰). 처리할 원문이 있었는데 성공이 0건이면 Job이 첫 실패 사유로 `failed`가 된다. 지금은 `search_wiki`가 `NotImplementedError`라 원문이 있으면 `INTERNAL_ERROR`로 실패한다. 김혜현의 DB Mock 병합이 선행 조건이다 [확인: `backend/search_rag/contracts.py`] |
| 24 | R: ES `wiki_sections`(`search_wiki`, vector·hybrid면 `EMBEDDING_MODEL`로 질의 임베딩), `LLM_MODEL` 호출. W: `chat_log` | ES는 위키 커밋 직후 재색인. 색인이 실패하면 늦을 수 있음 | 200. 최고 점수가 임계값 미만이면 `answer`="현재 위키에서 근거를 찾지 못했습니다.", `citations`=[]. 임계값 값은 [미확인] | 400 `INVALID` [가정]. `retrieval_mode`를 생략했을 때의 기본값은 [미확인](`search_wiki` 기본값은 `hybrid`). ES·AI API 장애는 503 `SERVICE_UNAVAILABLE`(5.2 규칙, 12번과 같은 클래스) [가정: 김혜현 구현] |
| 25 | R: `chat_log` | 즉시 | 200 빈 목록 | 없음 |

## 5.5 화면별 호출 순서

화면 값 하나하나가 어느 응답 필드에서 오는지는 2절(2.6)이 기준이다. 이 표는 화면 동작마다 어떤 API를 어떤 순서로 부르는지와, API 쪽에서 알아야 할 점만 적는다.

| 화면 | 사용자 동작 | 호출(번호) | API 쪽 주의점 |
| --- | --- | --- | --- |
| S01 | Google 로그인 | 1번(MVP 2). MVP 1은 호출 없음 | `access_token`은 저장만 하고 화면에 보이지 않는다 |
| S02 | Notion 페이지, URL·PDF·텍스트 등록 | 2·3번 → 14번 폴링 | 중복이면 409 `detail.document_id`로 기존 원문 행을 찾는다. Notion 인증 오류는 요청 때 400이거나 Job `error_message`다 |
| S02 | 원문 목록·스키마 선택 | 4번, 10번 | 10번은 프리셋 fixture를 적재해야 항목이 생긴다 |
| S02 | 컴파일 시작과 진행 | 13번 → 14번 폴링 | 진행률 수치가 없어 `status` 단계로만 보여 준다. 성공하면 `result_summary.wiki_page_ids`의 첫 문서로 S03에 들어간다. `failed_pages`가 있으면 일부 문서만 반영된 것이다 |
| S03 좌 | 문서 목록과 승인 대기 배지 | 15번 | 페이지당 50건이다 |
| S03 중 | 문서 열기, 내부 링크 이동 | 16번 | `[[slug\|표시제목]]`은 15번 목록에서 `slug`로 `id`를 찾아 16번을 부른다 |
| S03 중 | 직접 편집 저장 | 17번 | 본문은 마크다운 원문 그대로 보낸다. `[`가 `\[`로 바뀌면 출처 마커와 링크가 사라진다(→ 6절(DR3)). 409면 `detail.latest_body_md`를 보여 주고 편집본은 지킨다 |
| S03 우 | 출처 `[n]` 클릭 | 16번 → 5번 | `[n]`은 16번 `sentences`의 `s{n}`이다. 그 `citations[].source_chunk_id`로 5번을 부른다 |
| S03 우 | 챗봇 질문, 이전 대화 | 24번, 25번 | 근거가 부족해도 200이다. 출처를 누르면 `citations[].wiki_page_id`·`section_title`로 섹션을 찾는다 |
| S04 | 아침 브리핑 카드 | 22번 | 이력이 없으면 200에 `job_id=null`이다 |
| S05 | 대기 목록, 3단 비교 | 20번 → 인용마다 5번 | 근거 원문 제목·링크는 인용마다 5번을 따로 불러야 한다 |
| S05 | 수락·거절 | 21번 → 20번 다시 조회 | 409 두 종류 모두 목록을 새로 읽어야 한다 |
| S06 | 이력과 Diff, 되돌리기 | 18번, 19번 | Diff는 두 버전의 `body_md`를 프론트가 `diff2html`로 계산한다. 같은 내용으로 되돌려도 새 버전이 생긴다 |
| S07 | 대화로 규칙 수정 | 턴마다 12번 | 응답마다 새 revision이 생긴다. 고른 revision의 `schema.id`를 13번 `schema_id`로 넘긴다(→ 6절(DR14)) |
| S07 | revision 목록과 직접 저장 | 10번, 11번 | 같은 `name`의 행들이 revision 목록이다 |
| S08 | 토픽 목록·등록·삭제 | 6·7·8번 | 채널 선택지는 `rss`·`arxiv`이고 `news`는 "미지원"으로 보인다 [가정: 팀 결정 전, → 6절(DR19)]. 토픽이 모은 원문은 4번의 `topic_id`로 프론트가 거른다 [가정] |
| S09 | 문서 타임라인 | 15번 → 18번 | 날짜는 `sources[].collected_at`(원문 버전 수집 시각)이다 |

**응답에 없는 표시 값과 처리 방법** [확인: 응답 필드와 DB 컬럼 대조]
- **S03·S05 출처 날짜**: 팝오버는 인용한 원문 버전의 수집일(`version_collected_at`)을 "수집일"로 보이고 원문을 다시 수집한 경우에만 문서 최초 수집일(`document.collected_at`)을 함께 보인다. 월요일에 처음 수집한 문서를 수요일에 다시 수집해 v2를 인용했다면 수집일은 수요일이다. `version_collected_at`은 이 PR에서 계약 예시에 추가했다 [가정: T07 구현, 최수빈 검토].
- **S03 좌측 목록**: 15번에 `category`가 없어 분류별로 묶지 못한다. MVP는 제목순 목록으로 둔다.
- **S03 내부 링크**: slug로 문서를 찾는 API가 없다. 문서가 50건을 넘으면 링크 하나를 열려고 15번을 여러 페이지 불러야 한다.
- **문서 간 관계(`wiki_relation`)**: 조회 API가 없다. 화면에 보이지 않으며 O04(Could)에서 다룬다.
- **S04 새 문서 수**: 22번의 `result_summary` 3키에 Dreaming이 만든 새 문서 수(`pages_created`)가 없다. 새 문서는 `updated_pages`에는 들어간다.
- **S05 제안 시각**: `proposal`에 생성 시각 컬럼이 없어 표시하지 못한다. 목록은 기준 버전이 최근인 순서로만 정렬된다.
- **S07 대화 내역**: 저장할 테이블이 없다. 화면 상태로만 두므로 새로고침하면 사라진다(만든 revision 행은 남는다).
- **S08 토픽**: `is_active`를 바꾸는 API가 없어 삭제만 할 수 있다. 토픽별 마지막 수집 시각도 없다.
- **S01 MVP 1**: 현재 사용자를 조회하는 API가 없다. 데모 계정을 고정으로 표시한다 [가정].

## 5.6 핵심 API 예시 (JSON)

블록마다 출처를 적었다. 값의 `…`는 길이를 줄인 것이고 키는 원본 그대로다.

**① `POST /api/wiki/compile/` (S02)**

요청 (api_examples):
```json
{
  "source_document_ids": ["00000002-0000-4000-8000-000000000001", "00000002-0000-4000-8000-000000000002"],
  "schema_id": "00000005-0000-4000-8000-000000000001"
}
```
202 응답 (api_examples). 같은 입력의 Job이 이미 대기·실행 중이면 그 Job의 `job_id`와 현재 `status`가 온다:
```json
{"job_id": "00000010-0000-4000-8000-000000000006", "job_type": "compile", "status": "queued"}
```
400 오류 (코드 기준, api_examples에는 없음):
```json
{"error_code": "INVALID", "message": "Invalid input.", "detail": {"schema_id": ["없는 스키마입니다."]}}
```

**② `GET /api/jobs/{job_id}/` (S02 진행률, DAG)**

200 성공 (api_examples):
```json
{
  "job_id": "00000010-0000-4000-8000-000000000006",
  "job_type": "compile",
  "status": "succeeded",
  "result_summary": {
    "sources_read": 2, "pages_created": 3, "pages_updated": 0,
    "wiki_page_ids": ["00000006-0000-4000-8000-000000000001", "…"],
    "failed_pages": [],
    "schema_id": "00000005-0000-4000-8000-000000000001"
  },
  "error_message": null,
  "started_at": "2026-12-07T09:30:00Z",
  "finished_at": "2026-12-07T09:30:18Z"
}
```
Job 실패도 HTTP 200이고 `status`가 `failed`다 (api_examples). 버려진 Job으로 정리된 경우는 `error_message`가 `INTERNAL_ERROR: 작업 중 오류가 발생했습니다.`다:
```json
{
  "job_id": "00000010-0000-4000-8000-000000000007",
  "job_type": "compile",
  "status": "failed",
  "result_summary": null,
  "error_message": "CITATION_VERIFICATION_FAILED: 인용문이 원문 구간과 일치하지 않아 위키 반영을 중단했습니다.",
  "started_at": "2026-12-07T09:35:00Z",
  "finished_at": "2026-12-07T09:35:12Z"
}
```
404 (코드 기준):
```json
{"error_code": "NOT_FOUND", "message": "No Job matches the given query.", "detail": {}}
```

**③ `GET /api/wiki/pages/{page_id}/` (S03)**

200 (api_examples, 문장 `s2`는 생략):
```json
{
  "id": "00000006-0000-4000-8000-000000000001",
  "slug": "rag",
  "title": "RAG (검색 증강 생성)",
  "current_version_no": 2,
  "user_edited": true,
  "updated_at": "2026-12-07T10:00:00Z",
  "version": {
    "id": "00000007-0000-4000-8000-000000000002",
    "version_no": 2,
    "schema_id": "00000005-0000-4000-8000-000000000001",
    "body_md": "## 개요\nRAG는 외부 지식 저장소에서 … 강화하는 아키텍처다.[1]\n\n## 할루시네이션 방지\n… 실무에서는 [[hybrid-search|하이브리드 검색]]을 함께 적용한다.[2]",
    "metadata_json": {},
    "change_summary": "실무 하이브리드 검색 적용 문구 보강",
    "author_type": "user",
    "created_at": "2026-12-07T10:00:00Z",
    "sentences": [
      {
        "sentence_id": "s1",
        "text": "RAG는 외부 지식 저장소에서 … 강화하는 아키텍처다.",
        "user_edited": false,
        "citations": [
          {
            "source_chunk_id": "00000004-0000-4000-8000-000001000001",
            "quote_text": "RAG는 외부 지식 저장소에서 … 강화하는 아키텍처다.",
            "original_url": "https://example.com/notion/rag-study-notes"
          }
        ]
      }
    ]
  }
}
```
404 (코드 기준):
```json
{"error_code": "NOT_FOUND", "message": "No WikiPage matches the given query.", "detail": {}}
```

**④ `PUT /api/wiki/pages/{page_id}/` (S03 에디터)**

요청 (api_examples):
```json
{
  "base_version_no": 1,
  "body_md": "## 개요\n… 아키텍처다.[1]\n\n## 할루시네이션 방지\n… 함께 적용한다.[2]",
  "change_summary": "실무 하이브리드 검색 적용 문구 보강"
}
```
200 응답은 ③과 같은 형식이다(`version_no` 2, `author_type` `user`, `user_edited` true).

409 충돌 (api_examples):
```json
{
  "error_code": "VERSION_CONFLICT",
  "message": "기준 버전이 최신이 아닙니다. 새로고침 후 다시 시도하세요.",
  "detail": {
    "current_version_no": 2,
    "latest_version_id": "00000007-0000-4000-8000-000000000002",
    "latest_body_md": "## 개요\n…"
  }
}
```

**⑤ `GET /api/briefing/latest/` (S04)**

200 (api_examples):
```json
{
  "job_id": "00000010-0000-4000-8000-000000000008",
  "finished_at": "2026-12-07T18:05:12Z",
  "result_summary": {"sources_read": 2, "pages_updated": 1, "proposals_created": 2},
  "updated_pages": [
    {"wiki_page_id": "00000006-0000-4000-8000-000000000004", "title": "하이브리드 검색", "change_summary": "RRF 순위 결합 원리 보강"}
  ],
  "pending_proposal_count": 2
}
```
예시의 `finished_at` 18:05Z는 KST 03:05로, DAG 시각 KST 03:00(UTC 18:00, → 6절(DR18))에 맞춘 값이다.

Dreaming 이력이 없을 때도 200이다 (api_examples):
```json
{"job_id": null, "finished_at": null, "result_summary": null, "updated_pages": [], "pending_proposal_count": 0}
```

**⑥ `POST /api/proposals/{proposal_id}/decision/` (S05)**

요청 `{"decision": "accept"}`에 대한 200 응답 (api_examples):
```json
{"id": "00000009-0000-4000-8000-000000000001", "status": "accepted", "wiki_page_id": "00000006-0000-4000-8000-000000000005", "new_version_no": 2}
```
요청 `{"decision": "reject"}`에 대한 200 응답 (`docs/SPEC.md` §7.2로 만든 예시, api_examples에는 없음):
```json
{"id": "00000009-0000-4000-8000-000000000002", "status": "rejected", "wiki_page_id": "00000006-0000-4000-8000-000000000001", "new_version_no": null}
```
409, 대상 문장이 제안 당시와 다를 때 (api_examples):
```json
{"error_code": "VERSION_CONFLICT", "message": "제안의 기준 버전이 최신 위키 버전과 달라 수락할 수 없습니다.", "detail": {}}
```
409, 이미 처리한 제안일 때 (코드 기준: `backend/wiki/errors.py`):
```json
{"error_code": "PROPOSAL_NOT_PENDING", "message": "이미 처리된 제안입니다.", "detail": {}}
```

**⑦ `POST /api/chat/` (S03 챗봇, 미구현이라 계약만 있음)**

요청 (api_examples):
```json
{"question": "하이브리드 검색에서 RRF를 쓰는 이유는 무엇인가요?", "retrieval_mode": "hybrid"}
```
200 (api_examples):
```json
{
  "chat_log_id": "00000011-0000-4000-8000-000000000001",
  "answer": "RRF는 점수 스케일이 서로 다른 BM25와 벡터 검색의 순위를 … 사용됩니다.[1]",
  "citations": [
    {
      "wiki_page_id": "00000006-0000-4000-8000-000000000004",
      "version_id": "00000007-0000-4000-8000-000000000006",
      "section_title": "RRF 결합 방식",
      "source_chunk_id": "00000004-0000-4000-8000-000003000001",
      "quote_text": "RRF(Reciprocal Rank Fusion)는 … 안정적으로 결합한다.",
      "original_url": "https://example.com/articles/hybrid-search-rrf"
    }
  ],
  "retrieval_mode": "hybrid",
  "latency_ms": 842
}
```
근거가 없을 때도 오류가 아니라 200이다 (api_examples):
```json
{"chat_log_id": "00000011-0000-4000-8000-000000000002", "answer": "현재 위키에서 근거를 찾지 못했습니다.", "citations": [], "retrieval_mode": "hybrid", "latency_ms": 315}
```
ES나 외부 AI API 장애는 503 `SERVICE_UNAVAILABLE`이고 본문은 ⑧ 끝의 "구성요소 장애(503)" 예시와 같다 [가정: 김혜현 구현].

**⑧ `GET /api/wiki/pages/{page_id}/versions/` (S06, S09)**

200 (api_examples, `body_md`는 줄임):
```json
{
  "count": 2,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": "00000007-0000-4000-8000-000000000002",
      "version_no": 2,
      "body_md": "## 개요\n…",
      "change_summary": "실무 하이브리드 검색 적용 문구 보강",
      "author_type": "user",
      "created_at": "2026-12-07T10:00:00Z",
      "sources": []
    },
    {
      "id": "00000007-0000-4000-8000-000000000001",
      "version_no": 1,
      "body_md": "## 개요\n…",
      "change_summary": "최초 컴파일 생성",
      "author_type": "llm",
      "created_at": "2026-12-07T09:30:18Z",
      "sources": [
        {
          "document_id": "00000002-0000-4000-8000-000000000001",
          "title": "RAG 스터디 노트",
          "original_url": "https://example.com/notion/rag-study-notes",
          "collected_at": "2026-12-07T09:00:00Z"
        }
      ]
    }
  ]
}
```
404는 ③과 같다(`No WikiPage matches the given query.`).

구성요소 장애(503, 12·24번 같은 동기 API) [확인: PR #21]:
```json
{
  "error_code": "SERVICE_UNAVAILABLE",
  "message": "검색 서버나 외부 AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.",
  "detail": {}
}
```
이미 `202`를 돌려준 Job은 14번 조회(`GET /api/jobs/{job_id}/`)에서 `"status": "failed"`, `"error_message": "SERVICE_UNAVAILABLE: 검색 서버나 외부 AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요."`로 보인다.

빈 목록의 공통 형식(4·6·10·15·20·25번):
```json
{"count": 0, "next": null, "previous": null, "results": []}
```

## 5.7 명세 반영이 필요한 항목 (팀 결정 후보)

이 절을 쓰면서 계약·코드에서 비어 있거나 어긋난 곳이다. 결정되면 `docs/` 해당 문서를 먼저 고치고 6절 결정 기록에 DR 번호로 남긴다.

| 항목 | 현재 상태 | 정할 것 | 정할 사람 |
| --- | --- | --- | --- |
| 503 장애 응답 (결정됨) | PR #21과 `docs/CONVENTIONS.md` §3으로 정했다(위 5.2: `SERVICE_UNAVAILABLE`, 12번 동기 응답, Job 실패 사유, 재시도 안내 문구) [확인: PR #21] | 24번 챗봇에 같은 클래스 `config.exceptions.ServiceUnavailable`을 적용하는 것만 남았다 | 김혜현(T17) |
| 기본 오류 문구 | 400·404·사용자 401의 `message`가 DRF·Django 기본 영문이다(`LANGUAGE_CODE` 미설정) [확인] | `config/settings.py`에 `LANGUAGE_CODE='ko-kr'`을 두거나 예외 처리기에서 한국어로 통일할지. 그대로 두면 화면이 문구를 대신한다(→ 2절(2.7)) | 홍석진(`config/` 소유) |
| 출처 팝오버 날짜 (제안 반영) | 이 PR에서 5번에 `version_collected_at`(인용한 원문 버전의 수집 시각)을 계약 예시에 추가했다. 18번 `sources[].collected_at`과 같은 기준이고 FR-10 "수집 당시 날짜"는 이 값으로 본다(위 5.3 날짜 키) [확인: `api_examples.json`] | T07에서 이 필드를 구현할지, `version_no`도 함께 넣을지 | 최수빈(T07)·김혜현(팝오버) |
| RAG 임계값 | 값과 설정 위치가 없다(`.env.example`에 없음) [확인] | 값, 환경변수 이름, 10문항 평가로 조정하는 방법 | 김혜현(T17) |
| 챗봇 입력 검증 | `retrieval_mode`를 생략했을 때의 기본값과 24·25번의 400 조건이 계약에 없다 [확인] | 기본값(`hybrid` [가정])과 검증 규칙 | 김혜현(T17) |
| 원문 중복 판정 시점 | 3번은 202(Job)인데 409를 동기로 돌려주는 조건이 명세에 없다. URL·PDF는 본문을 받아야 해시를 알 수 있다 [확인] | 요청 때 판정할지 Job 안에서 판정할지. Job 안이면 어떻게 보여 줄지 | 최수빈 |
| `NOTION_AUTH_ERROR` 상태 코드 | `docs/CONVENTIONS.md`에 502/400이 함께 적혀 있다 [확인] | 400과 502를 가르는 기준 | 최수빈 |
| 토픽 | 토픽 Job의 `result_summary` 형식, `(keyword, channel)` 중복 때의 응답(400 또는 409), `is_active` 변경 API가 모두 없다. `news` 채널은 쓸 수 있는 소스가 없다 [확인] | `docs/DB_SPEC.md` §10과 `docs/SPEC.md` §7.1에 추가할지. `news`를 계약에서 뺄지(→ 6절(DR19)) | 최수빈, `news`는 공동 |
| Notion 토큰과 증분 수집 | Fernet으로 저장할 컬럼이 12개 테이블에 없다. T19의 실행 트리거(DAG·내부 엔드포인트)도 없다 [확인] | 저장 위치, 증분 수집 DAG나 엔드포인트 | 최수빈 |
| MVP 2 인증 형식 | `Authorization: Bearer` 전달은 T14 구현 전 가정이다 [가정] | JWT 전달 형식과 만료 처리 | 최수빈(T14) |
| 제안 수락 409 문구 | 문구는 "기준 버전이 최신 위키 버전과 달라"인데 실제 판정은 대상 문장 단위다(→ 6절(DR11)) [확인] | 문구를 "대상 문장이 제안 이후 바뀌어"처럼 고칠지. 계약 문구라 `api_examples.json`도 함께 고친다 | 홍석진, 검토 김혜현 |
| 대화형 스키마 응답 방식 | 12번은 계약대로 동기 200이다. `AGENTS.md` §5는 3초 이상 걸릴 수 있는 요청을 202로 하라고 정한다. 실제 LLM에서 3초를 넘기면 202로 바꿀지 통합 때 정하기로 했다 [확인: PR #13 설명] | 12/16 통합 때 실측해 200 유지 또는 202 전환 | 홍석진·김혜현 |
| 버려진 Job과 폴링 | 버려진 Job은 같은 입력으로 다시 시작할 때만 `failed`로 정리된다 [확인]. 다시 시작하지 않으면 14번이 계속 `queued`·`running`을 돌려준다 | 14번을 조회할 때도 정리할지, 프론트 폴링 상한과 안내 문구(→ 2절(2.7))로 둘지 [가정] | 홍석진·김혜현 |
| `api_examples.json` 예시 보정 | 브리핑 `finished_at`과 20번 예시의 `candidate_json.source_version_id`는 PR #27에서 맞췄다. 6번 예시에 `news` 행이 남아 있다 [확인] | `news` 행을 둘지(선택 작업, → 6절(DR19)) | 공동 |
| 응답에 없는 표시 값 | 5.5 목록(분류 없음, slug 조회 없음, 제안 시각 없음, 브리핑의 새 문서 수 없음, 대화 내역 없음, 현재 사용자 조회 없음) | MVP 범위로 받아들일지, API에 더할지 | 공동 |
| 다른 앱 URL 연결 | `collector/`·`search_rag/`에 `urls.py`가 없어 1~9·24·25번이 `/api/docs/`에도 나오지 않는다 [확인] | 각 앱 `urls.py` 작성 후 `config/urls.py` 연결 줄 요청 | 최수빈·김혜현 → 홍석진 |
