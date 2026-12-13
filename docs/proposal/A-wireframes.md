# 부록 A. 주요 화면 와이어프레임 (F1207, 선택)
> 서비스 기획서의 한 절이다. 전체 목차와 표기 범례는 저장소 최상위 README.md에 있다.
>
> 표기는 README 범례를 따른다. 현황은 2026-12-10 기준이다.

- **그린 화면**: S02 원문 수집·컴파일, S03 위키 워크스페이스(S04 브리핑 카드 포함), S05 제안 검수, S06 버전 Diff, S09 이슈 타임라인을 그렸다. S01 로그인, S07 대화형 스키마, S08 관심 토픽은 그리지 않았다. S08의 `news` 채널 선택지는 → 6절 DR19 결정을 따른다.
- **다른 절과의 관계**: 화면 ID와 이동은 → 2절(2.5)을 따른다. 표시 값의 출처 유형(원본·AI·집계·검색·추천)과 저장 데이터 연결은 → 2절(2.6)이 기준이고 안내 문구는 → 2절(2.7)이 기준이다. 이 부록의 영역 표는 와이어프레임 영역 번호를 필드·API·작업에 잇는 범례다.
- **구현 상태**: 프론트엔드에는 `frontend/src/views/WikiWorkspace.vue`와 `Timeline.vue`의 골격(제목과 안내 한 줄)만 있다 [확인]. 그래서 아래 배치·문구·버튼은 구현 전 설계안이다 [가정].
- **API 구현 현황**: `wiki/` 엔드포인트는 모두 main에 있다(`GET /api/schemas/`·`GET /api/jobs/{job_id}/`는 T08·T28, 나머지는 PR #10~#14로 병합) [확인].
  - `collector/`(원문 등록·목록, `/api/chunks/`, 토픽)와 `search_rag/`(`/api/chat/`)에는 아직 뷰가 없다 [확인].
  - `backend/search_rag/contracts.py`의 `search_wiki`·`reindex_wiki_page`는 아직 `NotImplementedError`다 [확인]. 그래서 김혜현의 DB Mock이 병합되기 전에는 Dreaming 실경로가 원문마다 실패해 S04·S05에 나올 데이터가 생기지 않는다(→ 6절(6.9)).
  - 그 전까지 화면은 `VITE_USE_MOCK_API=true`로 Mock 데이터를 쓴다.
- **이름의 기준**: API 경로와 필드명은 `docs/SPEC.md` §7과 `docs/contracts/api_examples.json`을, 테이블과 컬럼명은 `docs/DB_SPEC.md`를 그대로 따랐다 [확인].
- **예시 값**: 시드 원문 5건과 시드 위키 5건(`rag`, `embedding`, `bm25`, `hybrid-search`, `chunking`)을 썼다. 출처는 `backend/seeds/`다 [확인].
  - 야간 Dreaming 이후의 상태는 `backend/wiki/tests/test_dreaming.py` 시나리오를 따랐다. 원문 3건을 읽어 보강 1건(`hybrid-search` v2)은 자동 반영하고, 충돌 1건(`chunking`)은 제안으로 만들고, 노이즈 1건은 무시한다 [확인]. 이 테스트는 LLM 응답과 `search_wiki`를 가짜로 바꿔 끼운다. 실제 LLM 녹화(PR #23)는 더 많이 고쳐서 컴파일 문서 6개(`vector-search` 추가)와 Dreaming 자동 보강 2·새 문서 1(`rrf`)·제안 3이 나왔다 [확인]. 와이어프레임은 화면 구성을 보이려고 단순한 테스트 시나리오를 그대로 그렸고 시연 수치는 1절(1.5)이 기준이다.
  - 그 안의 문장(RRF 문장, `after_text`)과 추가 위치(`결과 합치기`)는 실제 LLM이 쓴 것이 아니라 예시다 [가정].
  - 화면 순서는 1.5 시연과 같다(→ 1절(1.5)). S05·S06과 S09 상태 B는 6~7단계(`청킹` 제안 수락 → Diff → 되돌리기)를, S09는 10단계(`하이브리드 검색` 타임라인)를 그렸다.
  - 원문 03~05의 `source_type`은 시드 manifest와 `api_examples.json`대로 `url`로 그렸다. 1.5 시연에서는 이 원문들을 텍스트(`text`)로 입력한다.
- **시각**: API는 UTC로 주고 화면에서만 KST로 바꾼다. 예를 들어 `2026-12-07T18:05:12Z`는 `12/08 03:05`로 보인다 [확인: AGENTS.md §5].
  - 원문 수집 시각(`12/07 18:00`~`18:20`), 컴파일 시각(`18:30`), 브리핑 시각(`12/08 03:05`)은 `api_examples.json`의 예시 값이다. 시드 fixture는 원문과 위키 버전이 모두 `2026-12-07T09:00:00Z`(KST 18:00)다 [확인].
  - `청킹` 제안 수락(`12/08 09:10`)과 되돌리기(`12/08 10:00`) 시각은 지어낸 예시다 [가정].

**공통 상태 규칙**

- **결과 없음은 오류가 아니다**: 빈 목록(`count 0`), Dreaming 이력 없음(`job_id null`), 근거 없는 챗봇 답(`citations []`)은 모두 `200`으로 온다 [확인]. 화면은 안내 문구와 다음 행동 버튼을 보여 준다.
- **오류 형식**: 오류는 모두 `{error_code, message, detail}`로 온다 [확인: `docs/CONVENTIONS.md` §3]. 무엇을 할지는 `error_code`로 고른다(코드 표 → 5절(5.2)).
  - 한국어 도메인 문구인 `message`는 그대로 보여 준다.
  - DRF 기본 오류(`400 INVALID`, `404 NOT_FOUND`)의 `message`는 영어로 오므로 → 2절(2.7)의 화면 문구로 바꾼다.
  - `401`이면 S01로 보내고 연결이 끊기면 `[다시 시도]`를 띄운다. 이 공통 처리도 → 2절(2.7)을 따른다 [가정].
- **영역 번호**: 와이어프레임 안의 `(1)`~`(6)`은 바로 아래 표의 영역 번호다.

## A.1 S02 원문 수집·컴파일 시작

```text
+------------------------------------------------------------------------------------------------+
| wikify    [원문 수집]    위키     제안 검수     타임라인     토픽 관리             데모 사용자 |
+------------------------------------------------------------------------------------------------+
| (1) 원문 추가        < Notion >    URL    PDF    텍스트                                        |
|     page_url      [ https://example.com/notion/rag-study-notes                    ]            |
|     notion_token  [ ******************** ]   가린 입력, 보낸 뒤 화면에 다시 표시하지 않음      |
|                                                                           [수집 시작]          |
|     수집 Job  job_type collect  status succeeded  documents_collected 1  versions_created 1    |
+------------------------------------------------------------------------------------------------+
| (2) 원문 목록   count 5                                                     2건 선택됨         |
|   선택 source_type   title                                 collected_at   latest_version_no    |
|   [x]  notion        RAG 스터디 노트                       12/07 18:00    1                    |
|   [x]  notion        검색 기법 정리: BM25와 벡터 검색      12/07 18:05    1                    |
|   [ ]  url           하이브리드 검색에서 RRF를 쓰는 이유   12/07 18:10    1                    |
|   [ ]  url           청크 크기 권장값을 다시 본다          12/07 18:15    1                    |
|   [ ]  url           성수동 카페 방문 후기                 12/07 18:20    1                    |
+------------------------------------------------------------------------------------------------+
| (3) 스키마 선택   name [ 개념 위키            v ]   mode preset   revision 1                   |
|     sections: 개요 / 핵심 원리 / 활용 사례 / 관련 개념              [대화로 만들기 > S07]      |
|                                                               [선택한 원문 2건 컴파일]         |
+------------------------------------------------------------------------------------------------+
| (4) 작업 진행   job_type compile   queued  >  [ running ]  >  succeeded | failed               |
|     started_at 18:30:00   경과 12초   (2~3초마다 상태 다시 조회, 퍼센트 진행률 없음)           |
|     완료 시: sources_read 2   pages_created 5   pages_updated 0   failed_pages 0건             |
|                                                                      [위키 열기 > S03]         |
+------------------------------------------------------------------------------------------------+
```

| 영역 | 표시·입력 값 (필드) | API → 저장 데이터 | 값을 만드는 작업 |
| --- | --- | --- | --- |
| (1) 원문 추가 | 요청: `notion_token`·`page_url`, 또는 `source_type`(`url`·`pdf`·`text`)과 `title`·`url`·`file`·`text`<br>응답 `202`: `job_id`, `job_type`, `status` | `POST /api/sources/notion/`, `POST /api/sources/upload/`(PDF는 `multipart/form-data`) → `source_document`, `source_version`, `source_chunk` | 수집 Job(`collect`) |
| (1) 수집 결과 | `result_summary.documents_collected`, `versions_created`, `source_document_ids` | `GET /api/jobs/{job_id}/` → `job` | 수집 Job |
| (2) 원문 목록 | `count`, `results[].source_type`, `title`, `collected_at`, `latest_version_no` | `GET /api/sources/` → `source_document`, `source_version` | 수집 Job, Notion 증분 수집(T19), 토픽 수집 DAG(`source_type` `topic_auto`) |
| (3) 스키마 선택 | `results[].name`, `mode`, `revision`, `rules_json.sections` | `GET /api/schemas/`(`created_at`, `id` 순) → `wiki_schema` | 프리셋 fixture(`loaddata demo`), 대화형 스키마(S07, `POST /api/schemas/chat/`) |
| (3) 컴파일 시작 | 요청: `source_document_ids`, `schema_id`<br>응답 `202`: `job_id` | `POST /api/wiki/compile/` → `job` | 컴파일 Job(`compile`) |
| (4) 작업 진행 | `status`, `started_at`, `finished_at`, `error_message`<br>`result_summary.sources_read`, `pages_created`, `pages_updated`, `failed_pages`, `wiki_page_ids` | `GET /api/jobs/{job_id}/`를 2~3초마다 조회 → `job` | 컴파일 Job. `wiki_page`·`wiki_version`·`wiki_citation`·`wiki_relation`을 쓰고 마지막에 요약을 남긴다 |

- **진행률 표시**: Job 응답에는 퍼센트 필드가 없고 `job.created_at`도 응답에 넣지 않는다 [확인: `backend/wiki/views.py`, `docs/DB_SPEC.md` §10]. 그래서 `status` 단계와 `started_at`부터 흐른 시간으로만 보여 준다. `queued` 동안의 경과 시간은 화면이 요청을 보낸 시각부터 계산한다 [가정].
- **중복 요청**: 같은 입력(스키마·원문 최신 버전·모델)으로 다시 누르면 서버는 대기·실행 중인 Job의 `job_id`를 그대로 돌려주고 화면은 그 Job을 이어서 조회한다. 조회와 생성을 advisory lock으로 묶어 동시에 눌러도 Job은 하나만 생긴다 [확인: `docs/SPEC.md` §5·§7.2, `backend/wiki/jobs.py`].
- **멈춘 Job**: 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job은 버려진 것으로 보고 같은 입력이 다시 들어올 때 `failed`(`INTERNAL_ERROR`)로 정리한 뒤 새 Job을 시작한다 [확인: `backend/wiki/jobs.py`]. 정리는 다시 요청할 때만 일어나므로 10분 넘게 `queued`인 화면에는 `[다시 시작]` 버튼을 둔다 [가정].
- **토큰 취급**: `notion_token`은 요청에만 싣는다. 화면, 로그, 응답 어디에도 다시 보이지 않는다 [확인: AGENTS.md §5].
- **스키마 목록**: 같은 `name`의 revision이 여러 개면 모두 보인다. 프리셋 3종은 데이터 마이그레이션 없이 `loaddata demo` fixture로만 들어가므로 적재 전에는 목록이 비어 있다 [확인: `backend/*/migrations`에 `RunPython` 없음]. 여기서 고른 스키마는 야간 Dreaming이 새 문서를 만들 때도 쓰인다. Dreaming은 최근 성공한 컴파일의 스키마를, 없으면 프리셋 `개념 위키` 중 가장 낮은 revision을 쓴다 [확인: `backend/wiki/services.py`] (→ 6절 DR13).
- **예시 수치**: `pages_created 5`는 시드 위키 5건이 초기 원문 2건에서 나왔다고 가정한 값이다 [가정]. `api_examples.json`의 예시 값은 3이다.

```text
+------------------------------------------------------------------------------------------------+
| [상태 A] 결과 없음: 원문 0건 (count 0)                                                         |
| (2) 원문 목록   count 0                                                                        |
|     아직 수집한 원문이 없습니다. Notion 페이지나 URL을 등록해 시작하세요.                      |
|     [선택한 원문 0건 컴파일]  <- 비활성                                                        |
+------------------------------------------------------------------------------------------------+
| [상태 B] 등록 오류: 응답 message를 그대로 표시                                                 |
| (1) ! 이미 동일한 내용의 원문이 수집되어 있습니다.          409 DUPLICATE_SOURCE               |
|       [기존 원문 보기]  <- detail.document_id 행으로 이동해 강조                               |
| (1) ! Notion 토큰 인증에 실패했거나 페이지 접근 권한이 없습니다.   400 NOTION_AUTH_ERROR       |
|       notion_token 칸을 비우고 다시 입력받음                                                   |
+------------------------------------------------------------------------------------------------+
| [상태 C] 오류: 컴파일 Job status failed                                                        |
| (4) ! 인용문이 원문 구간과 일치하지 않아 위키 반영을 중단했습니다.                             |
|       <- error_message의 콜론 뒤 문구 (CITATION_VERIFICATION_FAILED)                           |
|       기존 위키는 바뀌지 않았습니다.                                    [다시 컴파일]          |
+------------------------------------------------------------------------------------------------+
| [상태 D] 부분 성공: status succeeded, failed_pages 1건                                         |
| (4) pages_created 4   failed_pages: bm25 (CITATION_VERIFICATION_FAILED)                        |
|     반영하지 못한 문서가 있습니다. 나머지 문서는 위키에 저장됐습니다.  [위키 열기 > S03]       |
+------------------------------------------------------------------------------------------------+
```

| 상태 | 응답 조건 | 화면 처리 |
| --- | --- | --- |
| 결과 없음 | `GET /api/sources/`가 `count 0` | 안내 문구를 보여 주고 컴파일 버튼을 끈다 |
| 스키마 없음 | `GET /api/schemas/`가 `count 0`(fixture 적재 전) | 스키마 선택과 컴파일 버튼을 끄고 "선택할 스키마가 없습니다."를 보여 준다 [가정] |
| 등록 오류 | `409 DUPLICATE_SOURCE`(`detail.document_id`), `400 NOTION_AUTH_ERROR` | 기존 원문 행으로 이동하거나 토큰 칸을 비운다 |
| 수집 실패 | 수집 Job이 `status failed`. Notion 인증 오류가 Job 안에서 나면 `error_message`는 `NOTION_AUTH_ERROR: …`, 그 밖에는 `INTERNAL_ERROR: …`다 [확인: `docs/SPEC.md` §5]. 인증 오류가 요청 단계(`400`)와 Job 단계 중 어디서 나는지는 수집 구현(T05) 전이라 [미확인] | 콜론 뒤 문구를 (1) 아래에 보여 주고 인증 오류면 토큰 칸을 비운다 |
| 컴파일 요청 거절 | `400`, `error_code` `INVALID`(없는 스키마, 청크 없는 원문). 사유는 `detail`에 한국어로 있다 [확인: `backend/wiki/views.py`] | `detail`의 사유를 선택 영역 옆에 보여 준다. `message`는 DRF 기본 영어 문구라 쓰지 않는다(→ 2절(2.7)) |
| 컴파일 실패 | `status failed`. `error_message`는 `CITATION_VERIFICATION_FAILED: …`(통과한 문서 0건), `LLM_OUTPUT_INVALID: …`(재호출 뒤에도 해석 실패, 모델의 응답 거부·출력 잘림 포함), `INTERNAL_ERROR: …`(그 밖의 예외, 버려진 Job 정리) 중 하나다 [확인: `backend/wiki/errors.py`, `backend/wiki/llm.py`, `backend/wiki/jobs.py`]. 실패 기준 → 4절(4.4) | 콜론 뒤 문구와 함께 기존 위키가 그대로라고 알린다(이전 승인본 유지) |
| 부분 성공 | `status succeeded`인데 `failed_pages`에 `{slug, error_code}`가 있다. `error_code`는 `CITATION_VERIFICATION_FAILED`·`LLM_OUTPUT_INVALID`·`VERSION_CONFLICT` 중 하나다(뜻 → 4절(4.4), 결정 → 6절 DR5). slug가 없는 문서는 `pages[0]`처럼 순번으로 온다 [확인: `backend/wiki/compiler/service.py`] | 반영하지 못한 문서와 코드를 경고로 보여 준다. `error_code`별 사유 문구(출처 검증 실패·응답 형식 오류·그사이 편집됨)는 2절(2.7)을 따른다 |

## A.2 S03 위키 워크스페이스 + S04 모닝 브리핑 카드

```text
+------------------------------------------------------------------------------------------------+
| wikify     원문 수집    [위키]    제안 검수 (1)     타임라인     토픽 관리         데모 사용자 |
+------------------------------------------------------------------------------------------------+
| (S04) 모닝 브리핑   finished_at 12/08 03:05                                        [접기]      |
|   읽은 원문 3 (sources_read)    자동 보강 1 (pages_updated)    새 제안 1 (proposals_created)   |
|   승인 대기 1 (pending_proposal_count)                                [제안 검수 > S05]        |
|   updated_pages:  하이브리드 검색 - RRF 순위 결합 원리 보강                  [문서 열기]       |
+----------------------+------------------------------------------+------------------------------+
| (1) 문서  count 5    | (2) 하이브리드 검색 v2  [편집] [이력]    | (3) 출처 [8]                 |
| BM25                 | updated_at 12/08 03:05                   | 하이브리드 검색에서 RRF를    |
| RAG (검색 증강 생성) | ---------------------------------------- | 쓰는 이유  12/07 18:10 수집  |
| 임베딩               | ## 개념                                  | "RRF는 각 검색 결과에서      |
| 청킹             (1) | 하이브리드 검색은 [BM25] 같은 키워드     | 문서의 점수 대신 순위만      |
| > 하이브리드 검색    | 검색과 벡터 검색을 함께 실행해 결과를    | 사용한다."                   |
|                      | 하나로 합치는 방식이다.[1] ..[2] ..[3]   | [원문 열기]                  |
| (1) = 승인 대기 제안 | ## 벡터 검색                             | --------------------------   |
| * = user_edited      | 벡터 검색은 질문과 문서를 [임베딩]으로   | (4) 챗봇       [hybrid v]    |
|                      | 바꾼 뒤 ..[4] 정확한 숫자나 ..[5]        | Q 하이브리드 검색에서 RRF를  |
| [+ 원문 추가 > S02]  | ## 결과 합치기                           |   쓰는 이유는?               |
|                      | 하이브리드 검색에서는 ..[6] 두 검색의    | A RRF는 점수 범위가 다른     |
|                      | 점수는 범위가 서로 달라서 그대로 더하면  |   BM25와 벡터 검색의 순위를  |
|                      | 한쪽으로 치우칠 수 있다.[7] RRF는 점수   |   정규화 없이 합치기         |
|                      | 대신 순위만 써서 두 결과를 합친다.[8]    |   때문입니다.[1]             |
|                      |                       ^ v2 Dreaming 추가 |   [1] 하이브리드 검색 >      |
|                      |                                          |       결과 합치기            |
|                      | [BM25] [임베딩] = 내부 링크              |   hybrid   842ms             |
|                      | [n] = 출처 마커, 누르면 (3)              | [ 질문 입력      ] [보내기]  |
+----------------------+------------------------------------------+------------------------------+
```

| 영역 | 표시·입력 값 (필드) | API → 저장 데이터 | 값을 만드는 작업 |
| --- | --- | --- | --- |
| S04 브리핑 카드 | `finished_at`<br>`result_summary.sources_read`, `pages_updated`, `proposals_created`<br>`updated_pages[].title`, `change_summary`<br>`pending_proposal_count` | `GET /api/briefing/latest/` → 가장 최근에 성공한 Dreaming `job`의 `result_summary`(3키만), `wiki_version_ids`로 찾은 `wiki_version`, `proposal`(`pending`) 전체 건수 | Dreaming DAG(`wiki_dreaming`, 매일 KST 03:00) → Dreaming Job |
| (1) 문서 목록 | `count`, `results[].title`, `pending_proposal_count`(배지), `user_edited`(`*`) | `GET /api/wiki/pages/`(`title`, `id` 순) → `wiki_page`, `proposal` | 컴파일 Job, Dreaming Job(새 문서) |
| (2) 머리 | `title`, `current_version_no`, `updated_at`, `user_edited` | `GET /api/wiki/pages/{page_id}/` → `wiki_page` | 버전을 만드는 모든 작업 |
| (2) 본문 | `version.body_md`, `version.author_type`, `version.change_summary` | 같은 응답 → `wiki_version` | 컴파일 Job, Dreaming Job, 제안 수락, 직접 편집, 롤백 |
| (2) 내부 링크 | `body_md`의 `[[slug\|표시제목]]`. 목록 응답에서 `slug`로 `id`를 찾아 이동한다 | `GET /api/wiki/pages/` → `wiki_page.slug` | 컴파일 Job의 내부 링크 자동 연결(FR-08) |
| (2) 편집 저장 | 요청: `base_version_no`(지금의 `current_version_no`), `body_md`, `change_summary`<br>응답: 새 `version`. 본문이 직전 버전과 같으면 새 버전을 만들지 않고 현재 상태를 돌려준다 | `PUT /api/wiki/pages/{page_id}/` → `wiki_version`(`author_type` `user`), `wiki_page.user_edited = true` | 직접 편집. 커밋 직후 재색인(`reindex_wiki_page`)하며 재색인이 실패해도 저장은 `200`이다(→ 6절 DR9) |
| (3) 출처 | 상세 응답: `version.sentences[]`(`s{n}`)의 `citations[].quote_text`, `original_url`<br>원문 구간: `body_text`, `document.title`, `version_collected_at`(다시 수집한 원문이면 `document.collected_at`도) | 상세 응답과 `GET /api/chunks/{chunk_id}/` → `wiki_citation`, `source_chunk`, `source_document` | 수집 Job(원문 구간), 컴파일·Dreaming의 출처 검증 |
| (4) 챗봇 | 요청: `question`, `retrieval_mode`<br>응답: `answer`, `citations[].wiki_page_id`, `section_title`, `quote_text`, `original_url`, `latency_ms` | `POST /api/chat/` → `search_wiki` → ES `wiki_sections`. 질문 기록은 `chat_log`, 이력은 `GET /api/chat/logs/` | RAG 질의(요청할 때) |

- **출처 열기**: `[n]`을 누르면 상세 응답의 `sentences`에서 `s{n}`을 찾는다 [확인: `docs/SPEC.md` §8.1] (→ 6절 DR3). `sentences`에 없는 번호는 눌리지 않는 글자로 둔다 [가정].
- **출처 날짜**: (3)의 날짜는 `GET /api/chunks/{chunk_id}/`의 `version_collected_at`(인용한 원문 버전의 수집 시각)이다. 원문 v2의 청크를 인용하면 v2를 수집한 날짜가 나오고 문서 최초 수집일(`document.collected_at`)은 옆에 작게 적는다 [가정: 계약 예시에 추가 제안, T07] (→ 3절(3.3)).
- **챗봇 출처 이동**: 챗봇의 출처를 누르면 `wiki_page_id` 문서를 열고 `section_title` 소제목으로 스크롤한다 [확인: `docs/SPEC.md` §3 #16].
- **편집기 저장 형식**: 편집기는 마크다운 원문을 그대로 저장해야 한다. `[`를 `\[`로 바꾸는 직렬화기를 거치면 `[n]` 마커와 `[[slug]]` 링크가 사라진다 [확인: `docs/SPEC.md` §8.1] (→ 6절 DR3).
- **검색창 없음**: 위키 검색용 REST API가 없다(`search_wiki`는 내부 함수다). 그래서 검색 결과는 챗봇의 `citations`로만 보인다 [확인].
- **관련 문서 패널 없음**: 문서 간 관계(`wiki_relation`)는 저장하지만 상세 응답에 들어 있지 않아 관련 문서·백링크 패널은 그리지 않았다(O04, Could) [확인].
- **브리핑 날짜**: 브리핑 카드는 가장 최근에 **성공한** Dreaming만 보여 준다 [확인: `backend/wiki/review/services.py`]. 그래서 `finished_at`을 항상 함께 보여 지난밤 결과인지 알 수 있게 한다 [가정].
- **브리핑 수치와 목록**: `result_summary`는 3키만 오므로 Dreaming이 새로 만든 문서 수(`pages_created`)는 카드에 숫자로 나오지 않는다. 반면 `updated_pages`에는 그 새 문서도 들어 있어 "자동 보강 N"과 목록 길이가 다를 수 있다 [확인: `backend/wiki/services.py`, `backend/wiki/review/services.py`].

```text
+------------------------------------------------------------------------------------------------+
| [상태 A] 결과 없음: 위키 0건 + Dreaming 이력 없음                                              |
+------------------------------------------------------------------------------------------------+
| (S04) 모닝 브리핑   아직 야간 정리 기록이 없습니다.                                            |
|       매일 오전 3시(KST)에 새 원문을 위키에 반영합니다.                  승인 대기 0           |
|       (job_id, finished_at, result_summary = null, updated_pages = [])                         |
|       sources_read 0이면: 어젯밤에는 새로 반영할 원문이 없었습니다.                            |
+----------------------+------------------------------------------+------------------------------+
| (1) 문서  count 0    | (2) 아직 위키 문서가 없습니다.           | (4) 챗봇                     |
|                      |     원문을 모아 컴파일하세요.            | 위키 내용을 질문해 보세요.   |
|                      |     [원문 모아 컴파일하기 > S02]         |                              |
+----------------------+------------------------------------------+------------------------------+
| [상태 B] 오류: 편집 저장 충돌 409 VERSION_CONFLICT                                             |
| (2) ! 기준 버전이 최신이 아닙니다. 새로고침 후 다시 시도하세요.                                |
|       내 편집 (base_version_no 1)   |   서버 최신 detail.current_version_no 2, latest_body_md  |
|       [최신 본문 보기]   [내 편집 복사]      내 편집 내용은 지우지 않고 편집기에 남겨 둠       |
+------------------------------------------------------------------------------------------------+
| [상태 C] 결과 없음: 챗봇 근거 부족 (status 200, citations [])                                  |
| (4) Q 성수동 카페 영업시간이 어떻게 되나요?                                                    |
|     A 현재 위키에서 근거를 찾지 못했습니다.            출처 칩 없음, 일반 상식으로 답하지 않음 |
+------------------------------------------------------------------------------------------------+
| [상태 D] 오류: 원문 구간 조회 실패 (GET /api/chunks/{chunk_id}/)                               |
| (3) 404: 원문 구간을 찾을 수 없습니다.                                                         |
|     5xx·연결 끊김: 원문 구간을 불러오지 못했습니다.                       [다시 시도]          |
|     두 경우 모두 저장된 인용문(quote_text)과 원본 링크(original_url)만 보여 줌   [원문 열기]   |
+------------------------------------------------------------------------------------------------+
| [상태 E] 오류: 챗봇 또는 브리핑 응답 실패 (5xx, 연결 끊김)                                     |
| (4) 답변을 만들지 못했습니다. 잠시 후 다시 질문하세요.               [다시 시도]               |
| (S04) 브리핑을 불러오지 못했습니다.  <- 카드만 바꾸고 (1)(2) 사용은 막지 않음                  |
+------------------------------------------------------------------------------------------------+
```

- **챗봇 오류 코드**: ES나 외부 AI API 장애면 `503 SERVICE_UNAVAILABLE`이고 상태 E는 응답 `message`("검색 서버나 외부 AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.")를 보인다(→ 5절(5.2)) [가정: 24번 적용은 김혜현]. 그 밖의 실패 문구는 [가정]이다.

## A.3 S05 제안 검수

```text
+------------------------------------------------------------------------------------------------+
| wikify     원문 수집     위키    [제안 검수 (1)]    타임라인     토픽 관리         데모 사용자 |
+--------------------------------------+---------------------------------------------------------+
| (1) 승인 대기 제안   count 1         | (2) 청킹    reason conflict    op replace    s4         |
| > 청킹      conflict   replace       | change_summary: 청크 크기 권장값 갱신                   |
|   청크 크기 권장값 갱신              | 기존 수치와 충돌하는 새 원문이라 자동 반영하지 않음     |
+------------------------------+-------+------------------------+--------------------------------+
| (3) 기존 문장  before_text   | (4) 변경안  after_text         | (5) 근거 원문  citations       |
| RAG (검색 증강 생성)에서     | RAG에서 문서를 나누는 청크     | "RAG에서 문서를 나누는 청크의  |
| 문서를 나눌 때 청크 크기는   | 크기는 200토큰이 적당하다.     | 크기는 200토큰이 적당하다."    |
| 500토큰 정도가 적당하다.     |                                | 청크 크기 권장값을 다시 본다   |
|                              |                                | 12/07 18:15 수집  [원문 열기]  |
+------------------------------+--------------------------------+--------------------------------+
| (6) 결정                                              [거절  reject]      [수락  accept]       |
| 수락 결과: status accepted, new_version_no 2  ->  "청킹 v2 반영" 알림   [Diff 보기 > S06]      |
+------------------------------------------------------------------------------------------------+
```

| 영역 | 표시·입력 값 (필드) | API → 저장 데이터 | 값을 만드는 작업 |
| --- | --- | --- | --- |
| (1) 대기 목록 | `count`, `results[].wiki_page_title`, `reason`, `candidate_json.op`, `candidate_json.change_summary` | `GET /api/proposals/`(`pending`만, 기준 버전이 최근인 순) → `proposal`, `wiki_page` | Dreaming Job이 나눈다: `replace` → `conflict`, `delete` → `delete`, `user_edited` 문서의 모든 변경 → `user_edited`(→ 6절 DR12) |
| (2) 제안 머리 | `reason`, `candidate_json.op`, `sentence_id`, `section_title`, `change_summary` | 같은 응답 → `proposal.candidate_json` | Dreaming Job |
| (3) 기존 문장 | `candidate_json.before_text` | 같은 응답 → `proposal.candidate_json`(기준 버전 `base_version_id`의 문장) | Dreaming Job |
| (4) 변경안 | `candidate_json.after_text` | 같은 응답 → `proposal.candidate_json` | Dreaming Job(LLM 출력 중 인용 검증을 통과한 것) |
| (5) 근거 원문 | `candidate_json.citations[].quote_text`<br>원문 정보: `document.title`, `document.original_url`, `version_collected_at` | 같은 응답과 `GET /api/chunks/{chunk_id}/`(값은 `citations[].source_chunk_id`) → `source_chunk`, `source_document` | 수집 Job, 토픽 수집 DAG |
| (6) 결정 | 요청: `decision`(`accept`·`reject`)<br>응답: `status`, `new_version_no` | `POST /api/proposals/{proposal_id}/decision/` → `proposal.status`. 수락하면 새 `wiki_version`(`author_type` `proposal_accept`)이 생긴다 | 제안 수락 → 재색인 |

- **근거 원문 정보**: `candidate_json.citations`에는 `original_url`이 없다. 원문 제목·링크는 `GET /api/chunks/{chunk_id}/`의 `document.title`·`document.original_url`로, 수집일은 `version_collected_at`(인용한 원문 버전의 수집 시각)으로 채운다 [확인: `api_examples.json`].
- **제안 시각 없음**: 제안 목록 응답에는 생성 시각과 기준 버전 번호가 없고 `base_version_id`만 있다 [확인: `backend/wiki/review/views.py`]. 그래서 "언제, 어느 버전 기준 제안인지"는 그리지 않았다.
- **수락 검사**: 수락할 때는 문장 단위로 다시 검사한다. 기준 버전 이후 다른 제안이 수락됐더라도 대상 문장(`s4`)이 그대로면 수락된다 [확인: `docs/SPEC.md` §7.2] (→ 6절 DR11).
- **삭제 수락**: `op delete`를 수락하면 그 문장과 출처를 지운 새 버전이 생긴다. 본문에 같은 번호의 중복 마커가 남아 있어도 그 문장을 되살리지 않는다 [확인: `backend/wiki/review/services.py`].
- **예시의 근거**: `before_text`는 시드 `chunking` v1의 `s4`다. 저장값에는 `[[rag|RAG (검색 증강 생성)]]` 링크 표기가 들어 있어 화면이 렌더링한다 [확인]. `quote_text`는 시드 원문 `04-conflict-chunk-size.md`의 문장 그대로다 [확인]. `after_text`는 예시이며 실제 LLM이 쓸 문장은 [미확인]이다.

```text
+------------------------------------------------------------------------------------------------+
| [상태 A] 결과 없음: 대기 제안 0건 (count 0)                                                    |
| (1) 검토할 제안이 없습니다. 어젯밤 변경은 위키 상단 브리핑에서 볼 수 있습니다.                 |
|     [위키로 > S03]                                                                             |
+------------------------------------------------------------------------------------------------+
| [상태 B] 오류: 수락 409 VERSION_CONFLICT (대상 문장 s4가 제안 뒤에 바뀜)                       |
| (2) ! 제안의 기준 버전이 최신 위키 버전과 달라 수락할 수 없습니다.                             |
|       [문서에서 현재 문장 보기 > S03]   [거절]          목록은 다시 불러옴                     |
+------------------------------------------------------------------------------------------------+
| [상태 C] 오류: 409 PROPOSAL_NOT_PENDING                                                        |
| (2) ! 이미 처리된 제안입니다.   <- 목록을 다시 불러와 이 항목을 뺌                             |
+------------------------------------------------------------------------------------------------+
| [상태 D] op와 reason에 따른 표시                                                               |
|     op add     : (3) "(새 문장, section_title 소제목 끝에 추가)"   before_text = ""            |
|     op delete  : (4) "(이 문장을 삭제)"                            after_text = ""             |
|     reason user_edited : "직접 편집한 문서라 자동 반영하지 않고 제안으로 올렸습니다."          |
+------------------------------------------------------------------------------------------------+
```

## A.4 S06 버전 이력·Diff·롤백

```text
+------------------------------------------------------------------------------------------------+
| 청킹  >  버전 이력                                                     [위키로 > S03]          |
+--------------------------------+---------------------------------------------------------------+
| (1) 버전 목록   count 2        | (2) Diff   [A] v1  <->  [B] v2      [나란히 | 한 줄]          |
| [B] v2   proposal_accept       |   ## 권장 설정                                                |
|     12/08 09:10                | - [[rag|RAG (검색 증강 생성)]]에서 문서를 나눌 때 청크 크기는 |
|     청크 크기 권장값 갱신      |   500토큰 정도가 적당하다.[4] 앞뒤 청크를 50토큰가량 ..[5]    |
| [A] v1   llm   12/07 18:30     | + RAG에서 문서를 나누는 청크 크기는 200토큰이 적당하다.[4]    |
|     청킹의 정의와 청크 크기    |   앞뒤 청크를 50토큰가량 ..[5]                                |
|     500토큰·겹침 50토큰 ..     |   ^^^ 바뀐 부분 강조                                          |
|                                |                                                               |
| [A] [B] = 비교할 두 버전       |                                                               |
+--------------------------------+---------------------------------------------------------------+
| (3) 되돌리기   대상 [ v1  v ]   [v1으로 되돌리기]                                              |
|     확인: v1 내용을 복사해 새 버전 v3을 만듭니다. v1, v2 이력은 그대로 남습니다. [취소] [진행] |
|     결과: current_version_no 3, change_summary "버전 1으로 되돌리기", author_type rollback     |
+------------------------------------------------------------------------------------------------+
```

| 영역 | 표시·입력 값 (필드) | API → 저장 데이터 | 값을 만드는 작업 |
| --- | --- | --- | --- |
| (1) 버전 목록 | `count`, `results[].version_no`, `author_type`, `created_at`, `change_summary` | `GET /api/wiki/pages/{page_id}/versions/`(`version_no` 내림차순) → `wiki_version` | 버전을 만드는 모든 작업 |
| (2) Diff | 고른 두 버전의 `results[].body_md` | 같은 응답 → `wiki_version.body_md`. 차이는 서버가 아니라 프론트가 `diff2html`로 계산한다 | 없음(화면에서 계산) |
| (3) 되돌리기 | 요청: `version_no`<br>응답: `current_version_no`, `user_edited`, `version.change_summary`, `version.author_type` | `POST /api/wiki/pages/{page_id}/rollback/` → 새 `wiki_version`(`author_type` `rollback`), `wiki_page` | 롤백 → 재색인 |

- **Diff 모양**: 제안 수락의 `replace`는 대상 문장 `[4]`가 있던 줄을 그 자리에서 바꾼다. 그래서 Diff에는 한 줄이 바뀐 것으로 보인다 [확인: `backend/wiki/sentences.py`]. 줄 안에서 바뀐 부분 강조는 diff2html의 줄 안 표시 기능을 쓴다 [가정].
- **Dreaming `add`의 Diff**: 소제목의 마지막 줄이 출처 마커로 끝나는 문장이면 그 줄에 이어 쓰므로 한 줄이 바뀐 것으로 보인다(S03의 `하이브리드 검색` v2). 마지막 줄이 코드 블록·하위 소제목·출처 없는 글이면 새 단락으로 쓰므로 줄이 추가된 것으로 보인다 [확인: `docs/SPEC.md` §8.2].
- **되돌린 뒤 `user_edited`**: 대상 버전을 사용자가 썼거나(`user`) 사용자가 고친 문장이 있을 때만 `true`다 [확인: `docs/SPEC.md` §7.2].
- **같은 내용으로 되돌리기**: 대상 버전이 지금과 내용이 같아도 서버는 `author_type` `rollback` 새 버전을 만들고 재색인한다. 사용자가 되돌렸다는 기록을 남기기 위해서다 [확인: `docs/SPEC.md` §7.2, `backend/wiki/review/services.py`]. 화면은 대상 목록에서 현재 버전을 빼고, 내용이 같은 과거 버전을 고르면 확인 문구로 미리 알린다 [가정].

```text
+------------------------------------------------------------------------------------------------+
| [상태 A] 결과 없음: 버전 1개 (count 1)                                                         |
| (2) 아직 비교할 이전 버전이 없습니다.     Diff 버튼·(3) 되돌리기 비활성                        |
+------------------------------------------------------------------------------------------------+
| [상태 B] 현재와 같은 내용으로 되돌리기 (예: v3이 이미 v1 내용인데 v1을 다시 고름)              |
| (3) 확인: 현재 내용과 같습니다. 내용은 그대로 두고 되돌리기 기록(v4)만 남깁니다. [취소] [진행] |
|     결과: current_version_no 4, author_type rollback, v3과 v4의 Diff는 비어 있음               |
+------------------------------------------------------------------------------------------------+
| [상태 C] 오류: 404 NOT_FOUND (없는 문서 또는 버전)                                             |
| (3) ! 해당 버전이 없습니다.   <- 영어 message 대신 화면 문구, 버전 목록을 다시 불러옴          |
+------------------------------------------------------------------------------------------------+
```

## A.5 S09 이슈 타임라인

```text
+------------------------------------------------------------------------------------------------+
| wikify     원문 수집     위키     제안 검수    [타임라인]    토픽 관리             데모 사용자 |
+------------------------------------------------------------------------------------------------+
| 이슈 타임라인    문서 [ 하이브리드 검색      v ]                         최신 버전이 위        |
+------------------------------------------------------------------------------------------------+
| 12/08 03:05   v2   llm   RRF 순위 결합 원리 보강                                               |
|     |         새 근거: 하이브리드 검색에서 RRF를 쓰는 이유    12/07 18:10 수집   [원문 열기]   |
|     |         [v1과 비교 > S06]                                                                |
|     |                                                                                          |
| 12/07 18:30   v1   llm   키워드·벡터 검색을 합치는 하이브리드 검색의 개념과 결합 시 고려점..   |
|               새 근거: 검색 기법 정리: BM25와 벡터 검색       12/07 18:05 수집   [원문 열기]   |
+------------------------------------------------------------------------------------------------+
```

| 영역 | 표시·입력 값 (필드) | API → 저장 데이터 | 값을 만드는 작업 |
| --- | --- | --- | --- |
| 문서 선택 | `results[].title`, `id` | `GET /api/wiki/pages/` → `wiki_page` | 컴파일 Job, Dreaming Job |
| 타임라인 항목 | `results[].created_at`, `version_no`, `author_type`, `change_summary` | `GET /api/wiki/pages/{page_id}/versions/` → `wiki_version` | 버전을 만드는 모든 작업 |
| 새 근거 | `results[].sources[].title`, `original_url`, `collected_at` | 같은 응답 → `wiki_citation` → `source_chunk` → `source_version.created_at`, `source_document` | 수집 Job, 토픽 수집 DAG(`topic_collect`, KST 02:00) → Dreaming DAG(KST 03:00) |

- **새 근거의 범위**: `sources`에는 그 버전에서 **새로** 인용된 원문 버전만 날짜순으로 들어 있다. 직전 버전에도 있던 원문은 빠진다 [확인: `docs/SPEC.md` §7.2] (→ 6절 DR16). 그래서 항목마다 "이 버전을 바꾼 새 근거"를 보여 준다.
- **엔드포인트**: S06과 같은 엔드포인트를 쓰고 새 엔드포인트는 없다(→ 6절 DR16). 날짜 범위 필터는 이번 범위에 넣지 않았다 [확인: PR #14 설명의 "하지 않은 것"].
- **수집 날짜**: `collected_at`은 인용한 원문 **버전**이 생긴 시각(`source_version.created_at`)이다. 같은 문서라도 v2를 인용하면 v2를 수집한 날짜가 나오며 S03 출처 패널·S05 근거 원문의 `version_collected_at`과 같은 뜻이다(→ 3절(3.3)).
- **많은 버전**: 목록은 50건씩 나뉜다(`PAGE_SIZE` 50) [확인: `backend/config/settings.py`]. 50건을 넘으면 `next`로 이어서 불러온다 [가정].

```text
+------------------------------------------------------------------------------------------------+
| [상태 A] 결과 없음: 버전 1개                                                                   |
|     아직 변화 이력이 없습니다. 새 원문이 들어오면 야간 Dreaming이나 제안 수락으로 새 버전이    |
|     생깁니다.                                                                                  |
+------------------------------------------------------------------------------------------------+
| [상태 B] 결과 없음: 새 근거 없는 버전 (sources [])   예: 1.5 시연 6~7단계 뒤의 청킹            |
| 12/08 10:00   v3   rollback          버전 1으로 되돌리기                                       |
|               이 버전에서 새로 인용한 원문 없음 (직접 편집·되돌리기 등)                        |
| 12/08 09:10   v2   proposal_accept   청크 크기 권장값 갱신                                     |
|               새 근거: 청크 크기 권장값을 다시 본다          12/07 18:15 수집   [원문 열기]    |
+------------------------------------------------------------------------------------------------+
| [상태 C] 결과 없음 / 오류                                                                      |
|     위키 0건: 타임라인을 볼 위키 문서가 없습니다.  [원문 모아 컴파일하기 > S02]                |
|     404 NOT_FOUND: 문서를 찾을 수 없습니다.  <- 문서 선택으로 돌아감                           |
+------------------------------------------------------------------------------------------------+
```
