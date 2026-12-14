# 4. 데이터 처리와 서비스 구성 (F1204)
> 서비스 기획서의 한 절이다. 전체 목차와 표기 범례는 저장소 최상위 README.md에 있다.

> 표기는 README 범례를 따른다. 기준일은 2026-12-10이다. 테이블·컬럼은 → 3절, 엔드포인트는 → 5절, 과제 요소 이름(외부 데이터 반복 수집·정기 집계 등)은 → 1절(1.7), 화면 값의 출처는 → 2절(2.6), 결정 번호(DR)는 → 6절(6.8)을 따른다.

**처리 원칙**: 사용자가 화면 앞에서 기다리는 결과는 **실시간**으로 처리한다. 요청이 오면 Job을 시작하고(`202` + `job_id`), 저장 직후 재색인한다. 외부 소스 수집과 원문·위키 대조처럼 하루 단위로도 충분하고 LLM 호출이 많은 일은 **정기 처리**(Airflow 야간 DAG)로 둔다. 웹 API는 저장된 결과만 읽는다(→ 4.7).

**현재 상태 (2026-12-10)**
- 코드가 있는 것은 Job 실행(`backend/wiki/jobs.py`), 컴파일, Dreaming, 재색인 호출부(`backend/wiki/versions.py`), DAG 2개다. Job 실행(`start_job`·`start_job_once`), 컴파일, Dreaming, 제안·브리핑·타임라인과 DAG 2개는 모두 PR #9~#14 병합으로 `main`에 있다 [확인].
- 수집(`backend/collector/`), ES 색인, RAG(`backend/search_rag/`)는 아직 골격만 있다. `search_wiki`·`reindex_wiki_page`는 `NotImplementedError`를 낸다 [확인].
- 그래서 실제 경로의 Dreaming은 김혜현의 `search_wiki` DB Mock이 병합되기 전까지 원문마다 실패한다. 테스트는 `search_wiki`를 monkeypatch로 바꿔 끼웠다 [확인: PR #12 설명].
- 실제 LLM API는 아직 한 번도 호출하지 않았다(`USE_MOCK_LLM=true`) [확인].

## 4.1 처리 방식과 최신성 기준

목표 수치는 2절(2.3)의 [가정] 값을 그대로 쓴다.

| 결과 (화면) | 처리 방식 | 작업 | 주기 · 트리거 | 최신성 기준 |
| --- | --- | --- | --- | --- |
| 원문 등록·목록 (S02) | 실시간 | 수집 Job(`collect`) | 사용자 요청 시 `202` + `job_id` [확인] | `202`는 1초 안에 돌려준다 [가정]. Job이 끝나면 바로 목록에 보인다. 완료 시간 목표는 정하지 않았다 [미확인] |
| Job 진행률 (S02) | 실시간 | Job 상태 조회 | 2~3초 폴링 [확인] | 상태 변화가 다음 폴링(3초 이내)에 보인다 [확인] |
| 위키 생성·재컴파일 (S03) | 실시간 | 컴파일 Job(`compile`) | 사용자 요청 시 [확인] | 원문 2건을 2분 안에 컴파일한다 [가정]. 실제 LLM으로 재 보지 않았다 [미확인] |
| 직접 편집·제안 수락·롤백 (S03·S05·S06) | 실시간(동기) | 새 `wiki_version` + 재색인 | 저장 요청 시 [확인] | 3초 안에 응답한다 [가정]. 저장 응답과 함께 화면에 반영되고 커밋 직후 같은 요청 안에서 재색인을 부른다(FR-14·FR-17) [확인: `backend/wiki/versions.py`의 `on_commit`]. ES 반영은 T16 구현 뒤부터다 [확인] |
| 챗봇 답변 (S03 우측) | 실시간 | RAG 질의 | 질문할 때 [확인] | p95 10초 이내 [가정]. `chat_log.latency_ms`로 잰다 [확인] |
| 대화형 스키마 미리보기 (S07) | 실시간(동기 `200`) | `LLM_MODEL` 턴당 1~2회 | 대화 턴마다 [확인] | 응답과 함께 표시한다 [확인] |
| 토픽 원문 (S02 목록) | 정기 | 토픽 수집 DAG(`topic_collect`) → 토픽 Job(`topic`) | 매일 UTC 17:00 = KST 02:00 [확인: `backend/dags/topic_collect_dag.py`] | 하루 1회라 공개 뒤 수집까지 최대 약 24시간이다 [가정: 계산]. arXiv는 발표(KST 월~금 10:00) 약 16시간 뒤에 수집한다 [확인: 계산]. GeekNews는 피드가 약 8시간분만 담아 그 밖의 글은 놓친다(→ 4.4) [가정: 계산] |
| 모닝 브리핑·자동 보강·제안 (S04·S05) | 정기 | Dreaming DAG(`wiki_dreaming`) → Dreaming Job(`dreaming`) | 매일 UTC 18:00 = KST 03:00 [확인: `backend/dags/dreaming_dag.py`] | 원문이 03:00 Dreaming 시작 전에 저장되면 그날 아침 브리핑에 보인다 [확인: 처리 대상을 Job 시작 때 고름]. 토픽 원문은 공개 뒤 최대 약 25시간, arXiv는 발표 뒤 약 17시간이다 [가정: 계산] |
| Notion 변경 반영 | 실시간(사용자가 다시 수집) | Notion 증분 수집(T19) → 수집 Job | S02에서 다시 수집을 요청할 때(`POST /api/sources/notion/`) [확인]. 밤에 자동으로 도는 경로(DAG·내부 엔드포인트)는 명세에 없다 [미확인] | 다시 수집한 뒤 다음 Dreaming까지(최대 하루) [가정] |
| 이슈 타임라인 (S09) | 조회할 때 계산 | 버전 목록 조회 | 요청 시 [확인] | 저장된 버전·인용을 그대로 읽으므로 새 버전이 커밋되는 즉시 보인다(컴파일·편집·수락·롤백·Dreaming) [확인] |

- **정기 처리로 둔 이유**: 외부 소스가 하루에 한 번 갱신된다. arXiv는 일~목(미 동부)에 하루 한 번 발표하고 arXiv RSS의 `Cache-Control`은 약 23.6시간이다 [확인: 3절(3.2) 샘플]. Dreaming은 원문마다 LLM을 보통 1회, 많으면 4회 부르므로(→ 4.5) 사용자 요청 경로에 두지 않는다 [확인: `docs/SPEC.md` §8.2, `backend/wiki/services.py`].
- **두 DAG의 순서**: 두 DAG는 서로를 트리거하지 않고 1시간 간격으로 순서를 맞춘다(→ 6절 DR18). 토픽 수집이 03:00을 넘겨 끝나면 그때까지 커밋되지 않은 원문은 다음 날 Dreaming이 처리한다. Dreaming은 아직 처리하지 않은 원문 버전을 차집합으로 고르므로(→ 4.4, 6절 DR12) 원문 버전을 빠뜨리지 않는다. 문서마다 최신 버전만 고르므로 v1을 처리하기 전에 v2가 들어오면 v2만 대조한다. 이때 처리하지 않은 v1의 문단은 빼지 않으므로 v2 전체가 대조된다 [확인: `backend/wiki/services.py`의 `_new_chunks`, PR #12 댓글].
- **놓친 날**: 두 DAG 모두 `catchup=False`, `retries: 1`이다. 서버가 꺼져서 놓친 날은 소급해서 실행하지 않는다 [확인]. 로컬 환경은 DAG가 일시정지 상태로 생성되므로 직접 켜야 한다 [확인: `infra/docker-compose.yml`].

## 4.2 저장소 역할

| 저장소 | 담는 데이터 | 기준 키 | 쓰는 시점 | 읽는 기능 | 이 저장소에 둔 이유 |
| --- | --- | --- | --- | --- | --- |
| **PostgreSQL 16** (`llm_wiki` DB) — 서비스 원본 | 13개 테이블: 원문(`source_document`·`source_version`·`source_chunk`), 위키(`wiki_page`·`wiki_version`·`wiki_citation`·`wiki_relation`), `wiki_schema`, `proposal`, `job`, `topic`, `chat_log`, `llm_credential` [확인] | UUID PK, `UNIQUE(source_type, external_id)`, `UNIQUE(document_id, content_hash)`, `wiki_page.slug`(UNIQUE), `UNIQUE(wiki_page_id, version_no)`, `job.input_hash` [확인] | 수집·토픽·컴파일·Dreaming Job의 커밋, 편집·수락·롤백 요청, 챗봇 질문 [확인] | S02~S09의 모든 화면, Dreaming 처리 대상 선택 [확인] | 단일 진실 공급원이다. FK로 문장에서 청크까지 이어지는 출처 무결성을 지킨다. `source_version`·`wiki_version`은 UPDATE하지 않는 불변 이력이라 그 자체가 장기 보관본이 된다 [확인] |
| **Elasticsearch 8** `wiki_sections` — 검색 | 위키 **최신 버전**의 H2/H3 섹션 하나가 ES 문서 한 건이다. `section_title`·`content`(Nori), `embedding`(`dense_vector`, `EMBEDDING_DIM=768`), `citations` [확인]. 필드 상세 → 3절(3.8) | `wiki_page_id` + 섹션, `version_id`. ES 문서 `_id` 규칙은 정하지 않았다 [미확인] (제안 → 3절(3.8)) | 새 `wiki_version`을 커밋한 직후 `reindex_wiki_page`가 그 문서의 이전 섹션을 지우고 다시 적재한다 [확인: `docs/SPEC.md` §3 #13] | `search_wiki`: 챗봇(S03), Dreaming 후보 문서 검색, 10문항 평가 [확인] | 한국어 형태소 검색(Nori)과 벡터 kNN을 함께 쓴다. 장기 보관소가 아니라 PostgreSQL에서 다시 만들 수 있는 색인이므로 백업하지 않는다(→ 6절 DR2) [가정]. 다시 만드는 전체 재색인 명령은 아직 없다 [확인]. OOM이 반복되면 Plan B로 `pgvector`를 쓴다 [확인] |
| **로컬 디스크** `LOCAL_MEDIA_ROOT` — 파일 장기 보관 | Notion 이미지 파일 [확인] | 로컬 경로(`source_version.body_md`에 치환해 기록) [확인: `docs/SPEC.md` §5] | 수집 Job이 블록을 받는 즉시. Notion 파일 URL은 1시간 뒤 만료된다 [확인: Notion 공식 문서] | 원문·위키 화면의 이미지 표시(S03) [가정] | 객체 스토리지 없이 단일 서버에서 영구 경로를 만든다. 운영 compose에는 아직 미디어 볼륨이 없다(backend 서비스도 T20 TODO) [확인: `infra/docker-compose.prod.yml`]. 파일명 규칙 제안 → 3절(3.9) |
| **DB 백업** (T26) — 장기 보관·복구 | `pg_dump` 덤프와 미디어 폴더 압축본 [가정: → 3절(3.9)] | 백업 날짜(UTC) [가정] | 매일 1회 [가정: 시각·보관 기간 미정] | IT09 시연 5건 복구 재현 [확인: `docs/SPEC.md` §4], 10문항 평가용 고정 스냅샷 [가정] | HDFS를 쓰지 않는 대신 이 백업으로 장기 보관한다(→ 6절 DR2). 원문·위키 이력이 불변 행으로 쌓이므로 덤프 하나로 모든 이력을 복원할 수 있다. 백업 스크립트는 아직 없다 [확인] |
| (참고) Airflow 메타 DB·로그 | DAG 실행 이력 | DAG run | DAG가 실행될 때마다 | 운영 확인(Airflow UI `:8080`) | 같은 PostgreSQL 컨테이너 안의 별도 `airflow` DB에 둔다. 로그는 `airflow_logs` 볼륨에 둔다 [확인: `infra/docker-compose.yml`] |

- **저장하지 않는 것**
  - arXiv PDF 본문: 이용 조건상 허락 없이 저장·제공할 수 없다 [확인: arXiv API 이용 조건]. 그래서 제목·저자·초록만 저장한다 [가정: 설계].
  - GeekNews가 링크한 원문 기사: 크롤링하지 않는다 [가정: 결정 제안].
  - 자격 정보: `metadata_json`·`job.error_message`·로그·API 응답에 넣지 않는다 [확인: `AGENTS.md` §5].

## 4.3 가공 데이터 계보

화면 값 하나하나의 API 필드는 → 2절(2.6). 이 표는 화면이 읽는 결과가 어떤 입력에서 어떤 작업으로 언제 만들어지는지를 묶는다. 실패 처리의 상세는 → 4.4.

| 화면이 읽는 결과 (API) | 입력 | 처리 (작업) | 주기 | 저장 위치 | 실패 시 처리 |
| --- | --- | --- | --- | --- | --- |
| S01 로그인 `POST /api/auth/google/` (MVP 2) | Google OAuth 코드 | 코드를 검증하고 허용 이메일이면 서명된 Bearer 토큰(12시간)을 발급한다. MVP 1은 `DEV_BYPASS_AUTH`로 `demo@local`을 주입한다 | 요청 시 | Django 기본 사용자 테이블(13개 테이블 밖) [가정] | 코드가 무효면 `401 UNAUTHORIZED` [확인: `docs/contracts/api_examples.json`]. 12/13까지 안 되면 데모 계정(Plan B) |
| S02 원문 목록 `GET /api/sources/` | Notion 페이지·URL·PDF·텍스트 | 수집 Job(`collect`): Markdown 변환(`docs/SPEC.md` §5 범위 밖 블록은 평문 폴백) → 청크 분할 → `content_hash` 계산. PDF 추출용 `pypdf`는 `backend/requirements.txt`에 있다 [확인] | 요청 시 | `source_document`·`source_version`·`source_chunk`, 이미지는 `LOCAL_MEDIA_ROOT` | 해시가 같으면 `409 DUPLICATE_SOURCE`. Notion 토큰·권한 오류는 요청 시 `400 NOTION_AUTH_ERROR`, Job 실행 중이면 Job `failed` + `NOTION_AUTH_ERROR` [확인: `api_examples.json`, `docs/SPEC.md` §5] |
| S02 Job 진행률 `GET /api/jobs/{job_id}/` | 202 엔드포인트가 부르는 `start_job_once`·`start_job` | `queued → running → succeeded \| failed` 기록 | 2~3초 폴링 | `job` | `error_message`에는 에러 코드와 고정 문구만 남긴다(예외 문구·토큰 없음) [확인: `docs/SPEC.md` §5] |
| S03 위키 목록·본문·출처 마커 `GET /api/wiki/pages/…` | 선택한 원문 최신 버전의 청크 + `rules_json` + 기존 문서 제목 목록 + 제목이 원문에 나오는 기존 문서 본문(최대 10개) [확인: `backend/wiki/compiler/service.py`] | 컴파일 Job(`compile`): `LLM_MODEL` 1회(여러 문서를 응답 하나로) → 문서별 구조·인용 검증 → 실패 문서만 1회 수리 → 내부 링크 연결 → 최종 마커 재확인 | 요청 시 | `wiki_page`·`wiki_version`(`author_type=llm`)·`wiki_citation`·`wiki_relation`, `job.result_summary` | 실패 문서는 `failed_pages`에 남는다. 통과 0건이면 Job `failed`이고 이전 승인본을 유지한다(→ 4.4, 6절 DR5) |
| S03 출처 팝오버 `GET /api/chunks/{chunk_id}/` | `wiki_citation.source_chunk_id` | 조회만 | 요청 시 | `source_chunk`(불변) + `source_document`. 날짜는 인용한 원문 버전의 수집 시각(`version_collected_at` = `source_version.created_at`)이다 [확인: `api_examples.json`] | 원문 버전이 불변이라 수집 당시 문장이 그대로 남는다 [확인]. arXiv·GeekNews 링크는 abs·topic 페이지로 둔다 [가정] |
| S03 편집 저장 `PUT /api/wiki/pages/{page_id}/` | 사용자 `body_md` + `base_version_no` | 마커를 기준으로 출처를 이어받고 바뀐 문장은 `user_edited=true`로 표시한다(LLM 없음, → 6절 DR3) | 요청 시(동기) | `wiki_version`(`author_type=user`), `wiki_page.user_edited=true` → 재색인 | 기준 버전이 다르면 `409 VERSION_CONFLICT`. 본문이 같으면 새 버전을 만들지 않는다 [확인] |
| S03 챗봇 `POST /api/chat/` | 질문 + `retrieval_mode` | RAG 질의: `search_wiki(retrieval_mode)` → 최고 점수가 임계값 이상이면 `LLM_MODEL`로 답변 | 질문할 때 | `chat_log`(`answer`·`citations_json`·`retrieval_mode`·`latency_ms`) | 임계값 미만이면 "현재 위키에서 근거를 찾지 못했습니다."를 돌려준다 [확인]. 임계값 수치는 정하지 않았다 [미확인] |
| ES 섹션 (챗봇·Dreaming의 입력) | 최신 `wiki_version.body_md` + 인용 | 재색인(`reindex_wiki_page`): H2/H3 분할 → `EMBEDDING_MODEL` → 적재 | 새 버전을 커밋한 직후(컴파일·Dreaming·편집·수락·롤백) [확인: `backend/wiki/versions.py`] | `wiki_sections` | 실패해도 저장은 유지한다(→ 4.4, 6절 DR9) |
| S04 모닝 브리핑 `GET /api/briefing/latest/` | 아직 처리하지 않은 최신 `source_version` | Dreaming Job: 원문과 위키 대조 → 결과 집계 | 매일 KST 03:00 | `job.result_summary`. `updated_pages`는 조회 때 `wiki_version_ids`로 조인한다 | 최근 **성공한** Job을 기준으로 하므로 실패한 밤에는 그 전 결과가 보인다. Dreaming 이력이 없으면 `200` + `null`/`[]`(→ 6절 DR15) [확인] |
| S05 제안 검수 `GET /api/proposals/`, `POST …/decision/` | Dreaming 출력의 `replace`·`delete`, `user_edited` 문서의 모든 변경 | 코드가 `op`로 분기해 `Proposal(pending)`을 만든다. 그 원문 버전을 `candidate_json.source_version_id`에 처리 기록으로 남긴다 [확인: `docs/DB_SPEC.md` §9]. 수락하면 `op`대로 문장을 바꾸거나 지우거나 붙여 새 버전을 만든다 | 생성은 매일 03:00, 결정은 사용자 요청 시 | `proposal.candidate_json`. 수락하면 `wiki_version`(`proposal_accept`) + 재색인 | 대상 문장이 바뀌었으면 `409 VERSION_CONFLICT`, 이미 처리된 제안이면 `409 PROPOSAL_NOT_PENDING`(→ 6절 DR11). `delete`를 수락한 뒤 같은 번호의 중복 마커가 본문에 남아 있어도 지운 문장을 되살리지 않는다 [확인: PR #13 댓글] |
| S06 버전 이력·Diff·롤백 `GET …/versions/`, `POST …/rollback/` | `wiki_version` 목록 | Diff는 프론트가 두 버전의 `body_md`로 계산한다. 롤백은 대상 버전의 본문·문장·출처·관계·`category`를 복사해 새 버전을 만든다. 대상 내용이 현재와 같아도 `rollback` 버전과 재색인을 남긴다 [확인: `docs/SPEC.md` §7.2, PR #11 댓글] | 조회·요청 시 | `wiki_version`(`author_type=rollback`) + 재색인 | 없는 버전이면 `404`. 과거 버전은 고치지 않는다 [확인] |
| S07 대화형 스키마 `POST /api/schemas/chat/`, 직접 저장 `POST /api/schemas/` | 사용자 메시지 + 기준 스키마 / `rules_json` | 대화형은 `LLM_MODEL` → `RulesJson` 검증을 턴당 최대 2회 한다. 두 경로 모두 같은 `create_schema`가 이름별 advisory lock 안에서 revision을 정해 저장하므로 같은 이름을 동시에 만들어도 revision이 겹치지 않는다 [확인: `backend/wiki/schema/services.py`] | 대화 턴마다, 요청 시 | `wiki_schema`(`mode=chat`, 같은 이름 revision + 1, 추가만 함, → 6절 DR14) | 해석 실패나 규칙 위반이 2회 이어지면 `502 LLM_OUTPUT_INVALID`. 기준 스키마는 바꾸지 않는다 [확인] |
| S08 관심 토픽 `GET/POST /api/topics/` | 키워드·채널·제외 조건 | 검증 후 저장 | 요청 시 | `topic` | `UNIQUE(keyword, channel)`에 걸리면 거절한다. 에러 코드는 정하지 않았다 [미확인] |
| S02 토픽 원문 (`source_type=topic_auto`) | 활성 `topic` × 채널(`arxiv` = arXiv API, `rss` = GeekNews 피드) [가정: → 3절(3.1)] | 토픽 Job(`topic`): 피드 조회(3초 간격) → 키워드 1차 필터 → `LLM_LIGHT_MODEL` 관련도·신규성 필터 → 저장 | 매일 KST 02:00 | `source_document`(`topic_id`)·`source_version`·`source_chunk` | 같은 `external_id`이고 해시도 같으면 새 버전을 만들지 않는다 [확인: `docs/DB_SPEC.md`]. 0건이어도 `succeeded`로 둔다 [가정]. DAG가 1회 재시도한다 [확인]. `news` 채널은 확인한 후보가 이용 조건과 충돌해 빼자고 제안한다. PLAN §4 Plan B("뉴스 API 또는 RSS 1종")와도 다른 범위 변경이라 팀이 정한다(→ 6절 DR19) [미확인] |
| S09 이슈 타임라인 `GET …/versions/`의 `change_summary`·`sources` | `wiki_version` + 그 버전에서 새로 인용된 `source_version` | 조회할 때 조인한다(따로 저장하지 않음, → 6절 DR16) | 요청 시 | 별도 저장 없음. 날짜는 `source_version.created_at`(인용한 원문 버전의 수집 시각)으로, S03 팝오버의 `version_collected_at`(60행)과 같은 기준이다 [확인: `docs/SPEC.md` §7.2] | 새로 인용된 원문이 없으면 `sources=[]` [확인] |
| 10문항 검색 평가표 (발표 산출물) | Q01~Q10 | `retrieval_mode` 3종으로 `POST /api/chat/` 호출 | MVP 3에 1회 | `chat_log` + 비교표 문서 | 같은 DB 스냅샷(백업)에서 다시 실행한다 [가정] |

## 4.4 실패와 재처리 기준

수집 단계(외부 API·원천별 누락)의 상세는 → 3절(3.4·3.10). 이 표는 처리 단계 전체의 기준을 한곳에 둔다.

| 상황 | 처리 기준 | 근거 |
| --- | --- | --- |
| 같은 원문을 다시 입력(단건) | `content_hash`가 같으면 새 레코드를 만들지 않고 `409 DUPLICATE_SOURCE`(`detail.document_id`)를 돌려준다 | [확인: `docs/SPEC.md` §7.1, `api_examples.json`] |
| 같은 문서를 다시 수집(Notion·토픽) | `UNIQUE(source_type, external_id)`로 기존 문서를 재사용한다. 본문 해시가 같으면 새 버전을 만들지 않는다. 바뀌었으면 `version_no` + 1로 새 버전을 만들고 이전 버전은 그대로 둔다 | [확인: `docs/DB_SPEC.md` §2·§3] |
| 해시·식별자 정규화 | 공백을 정규화하고 Notion 이미지 서명 URL을 로컬 경로로 바꾼 **뒤에** 해시를 계산한다. 서명 URL이 조회마다 바뀌면 같은 페이지도 매번 새 버전이 되기 때문이다. 지금 시드는 원본 파일 바이트 해시를 쓴다. `external_id`는 arXiv는 `vN`을 뗀 abs URL(API와 RSS가 같은 키가 됨), GeekNews는 entry `id`를 쓴다. Notion 페이지 ID에 하이픈을 넣을지는 정하지 않았다(시드는 하이픈 없는 32자리 hex) | [가정: 실측 필요, → 3절(3.4) / 확인: `backend/seeds/README.md`] |
| 같은 사건, 다른 표기 | 식별자로는 막을 수 없으므로 토픽 Job의 LLM 신규성 필터(FR-04)가 거른다 | [확인: `docs/SPEC.md` FR-04, 샘플 확인] |
| 외부 API 오류 | Notion 429·529와 GET의 5xx는 `Retry-After`를 지키고 지수 백오프로 재시도하되 횟수에 상한을 둔다. 401·403은 Job `failed` + `NOTION_AUTH_ERROR`로 기록하고 토큰 값은 남기지 않는다. arXiv는 3초 이상 간격을 두고 연결을 하나만 쓴다. GeekNews도 같은 간격을 둔다 | [확인: Notion·arXiv 공식 문서의 제한 / 가정: 재시도 설계, `docs/WBS.md` T14] |
| 같은 작업을 겹쳐 시작(연타·동시 요청·DAG 재시도·수동 실행) | `start_job_once`가 PostgreSQL advisory lock(`job:{job_type}:{input_hash}`)으로 조회와 생성을 묶는다. 같은 키의 `queued`·`running` Job이 있으면 그 `job_id`를 돌려주므로 동시에 요청해도 Job은 하나만 생긴다. Dreaming은 입력과 상관없이 고정 키라 한 번에 하나만 돈다 | [확인: `backend/wiki/jobs.py`, `services.py`, `docs/SPEC.md` §5, PR #10 댓글] |
| 버려진 Job (실행 전·실행 중 워커 재시작) | 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job은 버려진 것으로 본다. 같은 키로 다음에 시작할 때 `failed`(`INTERNAL_ERROR`)로 정리한 뒤 새 Job을 시작한다. 정리는 같은 키를 다시 시작할 때만 일어나므로 그 전까지 폴링 화면은 `queued`·`running`을 계속 본다(→ 2절(2.7) 장시간 안내) | [확인: `backend/wiki/jobs.py`, `docs/DB_SPEC.md` §10 `created_at`] |
| 컴파일 가공 실패 | ① 응답 전체를 해석하지 못하면 1회 다시 부르고 그래도 실패하면 Job `LLM_OUTPUT_INVALID`다. 응답 거부와 출력 잘림도 `LLM_OUTPUT_INVALID`다. ② 응답 안의 한 문서만 키가 빠지거나 자료형이 틀리면 그 문서만 `LLM_OUTPUT_INVALID` 실패 문서로 떼어 수리 대상으로 넘긴다. ③ 인용 검증: 본문에 출처 마커가 하나도 없거나, 소제목·빈 줄·코드·표 구분선이 아닌데 마커로 끝나지 않는 줄이 있으면 실패다. 원문이 NFD여도 인용은 원문 그대로의 구간을 저장한다. ④ 실패 문서만 모아 수리를 **1번** 부른다. 수리가 해석 실패·거부여도 이미 통과한 문서는 저장한다. ⑤ 링크를 넣고 푼 최종 본문의 마커가 검증한 문장과 달라지면 그 문서는 `CITATION_VERIFICATION_FAILED`로 뺀다. ⑥ 끝까지 실패한 문서는 `failed_pages`에 남기고, 통과 0건이면 Job `CITATION_VERIFICATION_FAILED`이며 위키는 바뀌지 않는다. 원문은 이미 저장돼 있어 같은 요청으로 다시 실행하면 된다. 부분 성공은 `AGENTS.md` §7.3 문구와 달라 PR #9에서 합의를 기다린다(→ 6절 DR5) | [확인: `docs/SPEC.md` §8.1, `backend/wiki/llm.py`, `compiler/service.py`, PR #9 댓글] |
| LLM을 기다리는 동안 사용자가 편집 | 컴파일은 그 문서를 건너뛰고 `failed_pages`에 `VERSION_CONFLICT`로 남긴다. Dreaming은 `user_edited`가 켜졌으면 `add`도 `Proposal(user_edited)`로 바꾼다. 편집으로 `replace`·`delete`의 대상 문장이 사라졌으면 그 원문을 실패로 보고 다음 실행에서 현재 본문 기준으로 다시 대조한다 | [확인: `docs/SPEC.md` §8.1·§8.2, PR #12 댓글(3452cab)] |
| Dreaming 원문 단위 실패 | 원문 하나를 트랜잭션 하나로 처리한다. 다음 경우 그 원문의 트랜잭션을 되돌리고 `failed_source_version_ids`에 남겨 다음 실행에서 다시 고른다: 수리를 1회 해도 출처·대상 문장 검증에 실패, 두 번 다 응답 해석 실패(거부·잘림 포함), `add`로 붙인 문장이 마커로 다시 읽히지 않음, 새 문서가 최종 마커 검증이나 버전 충돌로 저장되지 못함, 대상 문장이 사라짐. 수리 요청은 오류 없는 항목까지 포함한 전체 응답을 다시 받는다. 처리 대상이 있었는데 성공이 0건이면 Job `failed` → DAG 예외 → Airflow가 1회 재시도한다 | [확인: `docs/SPEC.md` §8.2·§8.4, `backend/wiki/services.py`, `backend/dags/`, PR #12 댓글] |
| `add` 자동 반영 위치 | 그 소제목의 마지막 줄이 마커로 끝나는 문장이면 그 줄에 이어 쓰고, 코드 블록·하위 소제목·출처 없는 글로 끝나면 새 단락으로 쓴다. 소제목이 없으면 본문 끝에 새 `##` 소제목을 만든다 | [확인: `docs/SPEC.md` §8.2] |
| Dreaming 재실행 시 중복 방지 | 처리 대상은 문서별 최신 `source_version` 중 처리하지 않은 것이다. 처리한 버전 = ① 위키 버전에 인용됨 ∪ ② 그 원문으로 만든 `Proposal`(`candidate_json.source_version_id`, 원문별 트랜잭션 안에서 기록) ∪ ③ 성공한 Dreaming의 `source_version_ids`. 노이즈 원문(`relevant=false`)도 ③에 남으므로 다시 부르지 않는다. 원문 v2는 **이미 처리한** 이전 버전과 같은 문단(공백 정규화 후 같은 청크)만 빼고 대조한다 | [확인: `docs/SPEC.md` §8.2, `backend/wiki/services.py`의 `processed_source_versions`·`_new_chunks`] |
| Dreaming 새 문서의 스키마 | Job 시작 때 한 번 정한다. 최근 성공한 컴파일의 `schema_id`, 없으면 프리셋 `개념 위키` 중 가장 낮은 revision(시드)을 쓴다(→ 6절 DR13). 프리셋은 데이터 마이그레이션이 아니라 `loaddata demo` fixture로만 들어가므로, fixture가 없고 컴파일 이력도 없는 DB에서는 Dreaming Job이 `INTERNAL_ERROR`로 실패한다 | [확인: `backend/wiki/services.py`의 `new_page_schema`·`preset_schema`, `backend/wiki/migrations/`] |
| 워커 재시작이 Dreaming에 주는 영향 | 버려진 Job은 다음 DAG 실행 때 위 기준으로 정리된다. 자동 반영한 원문은 인용(①), 제안을 만든 원문은 `source_version_id`(②)로 처리 기록이 남으므로 다시 처리되지 않고 제안도 중복되지 않는다. 노이즈·새 문단 없음·반영할 변경 없음으로 끝난 원문은 Job이 성공해야 기록되므로 이런 원문만 다음 실행에서 한 번 더 판정된다(LLM 호출만 늘고 데이터는 중복되지 않음) | [확인: `backend/wiki/services.py`, PR #12 댓글] |
| 데이터가 없는 날 | 처리할 원문이 0건이면 Dreaming Job은 `succeeded`이고 집계는 0, 목록은 비어 있다. 브리핑 카드도 0건으로 보인다. arXiv는 KST 일·월 02:00 실행에서 새 건 0건이 정상이다. 토픽 Job이 0건이어도 `succeeded`로 둔다 | [확인: `services.py`의 `run_dreaming` / 확인: 계산(발표 일정) / 가정: 토픽 Job] |
| 재색인 실패 | 저장은 되돌리지 않고 로그만 남긴다(요청은 `200`). 같은 문서를 다음에 저장할 때 다시 맞춰진다. 전체 재색인 경로는 정하지 않았다 | [확인: `versions.py`, → 6절 DR9 / 미확인: 전체 재색인] |
| 실행을 놓치거나 시간 초과 | 놓친 날은 소급하지 않는다. Dreaming은 다음 실행이 밀린 원문을 모두 처리한다. arXiv는 최근 7일 `submittedDate` 창을 매일 밀어 가며 겹치는 건을 `external_id`로 거른다. GeekNews는 피드 20건(약 7.9시간 분량) 밖의 글을 놓친다. DAG는 Job이 1시간 안에 끝나지 않으면 예외를 내고, 재시도할 때 같은 Dreaming Job이 아직 실행 중이면(2시간 이내) 그 Job을 다시 쓴다 | [확인: `backend/dags/internal_api.py`, `jobs.py` / 가정: 수집 창] |
| 실패 알림 | 브리핑은 최근 **성공한** Job만 보여 주므로, 실패한 밤은 배치 실패 알림으로 알린다. DAG task가 재시도까지 실패하면 `on_failure_callback`이 `ALERT_WEBHOOK_URL`로 웹훅을 보낸다 | [확인: `docs/SPEC.md` §5, `backend/dags/internal_api.py`, PR #18] |

## 4.5 데이터 양과 AI 호출 수

데이터 양과 AI 호출 수 추정은 이 절이 기준이다. 다른 절은 이 값을 가리킨다.

**데이터 양**: 합계 = 초기 적재 + 하루 증가 × 수집 기간. 수집 기간은 T22가 12/17에 병합된 뒤 발표 전까지 KST 02:00 실행이 최대 4회(12/18~12/21)라 4일로 본다 [가정: → 6절(6.4)].

| 데이터 | 초기 적재 | 하루 증가 | 4일 합계 |
| --- | --- | --- | --- |
| `source_document` (Notion·단건) | 시드 원문 5건: fixture 2건 + Dreaming 시연 때 넣는 3건(→ 1절(1.5)) [확인: `backend/seeds/README.md`. 텍스트로 넣는 것은 가정] | 바뀐 Notion 페이지 0~5개 [가정] | 5~25 [가정] |
| `source_document` (`topic_auto`) | 0 | arXiv 후보 4.7~6.6건(구절 하나 기준, 7일 평균) [확인: 계산]과 GeekNews 20건/회 중 키워드 통과 0~2건 [가정]. LLM 필터를 통과한 것만 적재하므로 최대 약 5~9건 [가정: 통과율 미확인] | 최대 20~36 [가정] |
| `source_version` | 2건(+ 시연 입력 3건) [확인] | 새 문서 + Notion 수정 + arXiv 개정판(표본 100건 중 v2가 9건 [확인]) ≈ 5~14건 [가정] | 25~61 [가정] |
| `source_chunk` | 14건(원문 2건) [확인: `backend/seeds/demo.json`] | 원문당 1~2개(초록), 5~10개(GeekNews 요약 약 3,200자), Notion은 블록 수만큼 [가정] | 수백 건 이내 [가정] |
| `wiki_page` / `wiki_version` | 5 / 5 [확인] | 새 버전 1~10개(자동 보강·편집·수락·롤백) [가정] | 버전 9~45 [가정] |
| `wiki_citation` | 33 [확인] | 새 버전 수 × 약 7행. 새 버전은 인용을 다시 적재하며, 시드 평균은 33 ÷ 5 ≈ 6.6행이다 [확인: 평균 / 가정: 버전 수] | 약 60~300 [가정] |
| `proposal` | 0 | 0~3건. 시드의 충돌 원문 1건이 최소 1건을 만든다 [가정] | 0~12 [가정] |
| `job` | 0 | 정기 2건(`topic`·`dreaming`) + 사용자 요청 [확인: DAG 2개] | 8 + 요청 수 |
| `chat_log` | 0 | 질문 10~20건 [가정] | 40~80 + 평가 30행(10문항 × 3모드) [가정] |
| ES `wiki_sections` | 14건(시드 위키 5건의 H2/H3) [확인: 시드 본문 집계] | 새 문서 1개당 약 3건. 최신 버전만 두므로 버전 수와는 무관하다 [확인: `docs/SPEC.md` §6.2] | 14~38 [가정: 새 문서 하루 0~2개] |
| `LOCAL_MEDIA_ROOT` | 0(시드 원문 5건에 이미지 없음) [확인] | Notion 이미지 수·크기 [미확인] | [미확인] |

- **크기와 메모리**: 시드 원문 파일은 한 건에 1.1~1.8KB이다 [확인]. 768차원 float32 벡터는 섹션당 약 3KB(3,072바이트)이다 [확인: 계산]. 데이터는 다 합쳐 수 MB 수준이다 [가정]. 8GB 서버의 메모리 부담은 데이터가 아니라 ES JVM 힙(`-Xms1g -Xmx1g`, 컨테이너 `mem_limit: 2g`)이다 [확인: `infra/docker-compose.yml`].
- **외부 API 호출**
  - Notion: 페이지당 약 7회(블록 50개, 중첩 5개 가정) → 하루 0~35회. 1분 한도(180회)의 약 1/5이다 [가정].
  - arXiv: 토픽당 하루 1회 [가정].
  - GeekNews: 피드 1회 + 키워드 1차 필터를 통과한 글의 topic 페이지마다 1회 [가정].

**하루 AI 호출 수**: 단가는 공식 가격표 확인 필요 [미확인]. 지금 `.env.example`은 메인 `claude-sonnet-5-5`, 경량 `claude-haiku-5-5`, 임베딩 `gemini-embedding-2`(768차원)이다 [확인]. 하루 호출은 건당 1~2회(첫 호출 + 수리 또는 재시도)로 셌다.

| 호출 | 모델 변수 | 건당 호출 | 하루 건수 | 하루 호출 | 토큰 규모 |
| --- | --- | --- | --- | --- | --- |
| 토픽 필터 | `LLM_LIGHT_MODEL` | 기사당 1회 [확인: 경량 모델 사용은 `docs/SPEC.md` §5 / 가정: 건당 횟수, T22 설계 전] | 후보 5~9건 [가정] | 5~9 | arXiv 초록은 평균 1,502자 ≈ 375토큰이다. 하루 약 2~3천 토큰 + 프롬프트 [가정] |
| 컴파일 | `LLM_MODEL` | 요청(문서 묶음)당 1회. 실패 문서가 있으면 수리 +1회. 첫 호출만 해석 실패 때 1회 다시 불러 **최대 3회** [확인: `backend/wiki/compiler/service.py`, 수리는 `retry=False`] | 요청 0~3건 [가정] | 0~6 | 원문 청크 전체 + `rules_json` + 문서 제목 목록 + 관련 문서 본문 최대 10개 [확인: 입력 구성], 토큰 수 [미확인] |
| Dreaming | `LLM_MODEL` | 원문당 1회, 검증 실패 시 수리 +1회. 첫 호출과 수리 모두 해석 실패 때 1회씩 다시 불러 **최대 4회**. 새 문단이 없는 v2는 0회. 노이즈 원문도 판정에 1회를 쓴다 [확인: `backend/wiki/services.py`의 `_generate_dreaming`] | 새 원문 버전 5~14건 [가정] | 5~28 | `rules_json` + 문서 제목 목록 + 후보 문서 3개의 본문·문장 목록 + 원문 청크 [확인: 입력 구성], 토큰 수 [미확인] |
| 임베딩(섹션) | `EMBEDDING_MODEL` | 섹션당 1회 | 새 버전 1~10개 × 약 3섹션 [가정] | 3~30 | 섹션 본문 |
| 임베딩(질의) | `EMBEDDING_MODEL` | `search_wiki`를 vector·hybrid로 부를 때마다 1회 [가정: 구현 미정] | Dreaming 원문 5~14건 + 질문 10~20건 | 15~34 | 질의 문장 |
| RAG 답변 | `LLM_MODEL` | 질문당 1회. 임계값 미만이면 0회 [가정] | 질문 10~20건 [가정] | 10~20 | 상위 섹션(`search_wiki` 기본 `top_k=5`) + 질문 [확인: 기본값] |
| 대화형 스키마 | `LLM_MODEL` | 턴당 1회, 해석 실패·규칙 위반이면 +1회(최대 2회) [확인: `backend/wiki/schema/services.py`] | 턴 0~5회 [가정] | 0~10 | 기준 `rules_json` + 메시지 |
| **합계** | | | | 메인 15~64 · 경량 5~9 · 임베딩 18~64 [가정] | 10문항 평가 1회분은 RAG 최대 30회 + 질의 임베딩 20회(keyword 모드는 임베딩 불필요) [가정] |

- 재호출 상한(컴파일 3회, Dreaming 4회, 스키마 2회)을 모두 쓰는 최악의 날은 메인 모델이 최대 약 95회다 [가정: 계산].

## 4.6 확인 방법 (단계별 건수 · 최신 수집 시각 · 처리되지 않은 원문)

| 확인 항목 | 방법 | 기대값과 이상 신호 | 시점 |
| --- | --- | --- | --- |
| 단계별 건수·최신 시각 | 아래 SQL ① | 원문 → 버전 → 청크 → 위키 버전 → 인용 수가 모두 늘고 `latest`가 마지막 수집일이다 | 매일 아침, 통합일 |
| 채널별 최신 수집 시각 | SQL ② | 활성 토픽마다 최근 2일 안에 수집 기록이 있다. arXiv는 KST 일·월 실행에서 0건이 정상이다 [확인: 계산] | 매일 아침 |
| Job 실행과 Dreaming 집계 | SQL ③, Airflow UI | 매일 `topic`·`dreaming`이 1건씩 `succeeded`다. 버려진 Job(10분 넘은 `queued`, 2시간 넘은 `running`)은 0건이다. Dreaming `sources_read` = `source_version_ids` 길이 [확인: `services.py`] | 매일 아침 |
| 처리되지 않은 원문(처리 대기) | SQL ④ | 03:00 Dreaming 직후 0건이다. 남아 있으면 `failed_source_version_ids`에 들어갔거나 Dreaming이 실패한 것이다 | 매일 아침 |
| 출처 없는 출처 단위 | SQL ⑤ | 0건(`AGENTS.md` §7 출처 무결성) | 통합일 |
| ES와 최신 섹션 대조 | SQL ⑥ + ES `_count`, `version_id` 집계 | 문서 수가 같고 ES의 `version_id`가 모두 현재 버전이다. 시드만 있으면 14건 [확인] | 편집·수락 뒤, 통합일 |
| 브리핑 대기 건수 | `GET /api/briefing/latest/`의 `pending_proposal_count`와 `SELECT count(*) FROM proposal WHERE status = 'pending'` 비교 | 두 값이 같다 [확인: `docs/SPEC.md` §7.2] | IT03 |

아래 쿼리는 `docs/DB_SPEC.md`의 테이블·컬럼으로 작성했고 아직 실행해 보지 않았다 [미확인].

```sql
-- ① 단계별 건수와 최신 시각
SELECT 'source_document' AS stage, count(*) AS n, max(collected_at) AS latest FROM source_document
UNION ALL SELECT 'source_version', count(*), max(created_at) FROM source_version
UNION ALL SELECT 'source_chunk', count(*), NULL FROM source_chunk
UNION ALL SELECT 'wiki_version', count(*), max(created_at) FROM wiki_version
UNION ALL SELECT 'wiki_citation', count(*), NULL FROM wiki_citation
UNION ALL SELECT 'proposal_pending', count(*), NULL FROM proposal WHERE status = 'pending';

-- ② 토픽·채널별 최신 수집 시각 (수집 0건인 토픽도 보이도록 topic 기준)
SELECT t.channel, t.keyword, t.is_active, count(d.id) AS docs, max(d.collected_at) AS latest_collected
FROM topic t LEFT JOIN source_document d ON d.topic_id = t.id
GROUP BY t.id, t.channel, t.keyword, t.is_active
ORDER BY latest_collected NULLS FIRST;

-- ③ 최근 7일 Job 실행 결과
SELECT job_type, status, count(*) AS runs, max(finished_at) AS last_finished
FROM job WHERE created_at > now() - interval '7 days'
GROUP BY job_type, status ORDER BY job_type, status;

--    버려진 Job: 같은 입력으로 다시 시작할 때 failed(INTERNAL_ERROR)로 정리될 대상 (0건이어야 함)
SELECT id, job_type, status, created_at, started_at
FROM job
WHERE (status = 'queued'  AND created_at < now() - interval '10 minutes')
   OR (status = 'running' AND started_at < now() - interval '2 hours');

--    최근 성공 Dreaming 집계
SELECT finished_at,
       (result_summary->>'sources_read')::int                          AS sources_read,
       jsonb_array_length(result_summary->'source_version_ids')        AS processed,
       jsonb_array_length(result_summary->'failed_source_version_ids') AS failed,
       (result_summary->>'pages_updated')::int                         AS pages_updated,
       (result_summary->>'proposals_created')::int                     AS proposals_created
FROM job WHERE job_type = 'dreaming' AND status = 'succeeded'
ORDER BY finished_at DESC LIMIT 7;

-- ④ 처리되지 않은 원문 = 다음 Dreaming 처리 대기
--    (backend/wiki/services.py의 processed_source_versions·select_sources와 같은 조건)
WITH latest AS (
  SELECT DISTINCT ON (document_id) id, created_at
  FROM source_version ORDER BY document_id, version_no DESC
), done AS (
  SELECT jsonb_array_elements_text(result_summary->'source_version_ids') AS id
  FROM job WHERE job_type = 'dreaming' AND status = 'succeeded'
  UNION
  SELECT sc.source_version_id::text
  FROM wiki_citation wc JOIN source_chunk sc ON sc.id = wc.source_chunk_id
  UNION
  SELECT candidate_json->>'source_version_id' FROM proposal
)
SELECT count(*) AS pending_sources, min(l.created_at) AS oldest_pending
FROM latest l
WHERE NOT EXISTS (SELECT 1 FROM done d WHERE d.id = l.id::text);

-- ⑤ 현재 버전에서 인용이 없는 출처 단위 (0건이어야 함)
SELECT p.slug, s->>'sentence_id' AS sentence_id
FROM wiki_page p
JOIN wiki_version v ON v.wiki_page_id = p.id AND v.version_no = p.current_version_no
CROSS JOIN LATERAL jsonb_array_elements(v.sentences_json) AS s
WHERE NOT EXISTS (
  SELECT 1 FROM wiki_citation c
  WHERE c.wiki_version_id = v.id AND c.sentence_id = s->>'sentence_id'
);

-- ⑥ ES와 대조할 최신 버전 H2/H3 섹션 수 (분할 규칙은 search_rag 구현에 맞춰 조정)
SELECT count(*) AS latest_sections
FROM wiki_page p
JOIN wiki_version v ON v.wiki_page_id = p.id AND v.version_no = p.current_version_no
CROSS JOIN LATERAL regexp_matches(v.body_md, '^#{2,3} ', 'gn') AS m;
-- ES: GET wiki_sections/_count → latest_sections와 같아야 함
-- ES: GET wiki_sections/_search {"size":0,"aggs":{"v":{"terms":{"field":"version_id","size":1000}}}}
--     → 버킷의 version_id가 모두 현재 버전 id여야 함
```

## 4.7 무거운 계산은 미리 저장하고 웹 API는 저장된 결과만 읽기

| 구분 | API | 요청 안에서 하는 계산 |
| --- | --- | --- |
| 저장 결과만 읽음 | `GET /api/sources/`, `/api/chunks/{chunk_id}/`, `/api/jobs/{job_id}/`, `/api/schemas/`, `/api/topics/`, `/api/wiki/pages/…`, `/api/proposals/`, `/api/briefing/latest/`, `…/versions/`, `/api/chat/logs/` | DB 조회만 한다. 브리핑은 저장된 `result_summary`와 대기 건수 COUNT만 읽는다. 타임라인 `sources`는 조인만 한다. Diff는 프론트가 계산한다. LLM·임베딩은 호출하지 않는다 [확인: wiki 뷰 코드 / 가정: 아직 코드가 없는 collector·search_rag 조회 API] |
| `202`로 넘김 | `POST /api/sources/notion/`, `/api/sources/upload/`, `/api/wiki/compile/`, `/api/internal/dreaming/run/`, `/api/internal/topics/collect/` | 수집·컴파일·Dreaming·토픽 수집은 Job 워커 스레드에서 돌고 결과는 `job.result_summary`와 각 테이블에 저장된다 [확인: `docs/SPEC.md` §7] |
| 요청 안에서 AI를 부르는 예외 | `POST /api/chat/`, `POST /api/schemas/chat/` | RAG 답변은 질문 시점에만 만들 수 있다. 스키마 대화는 턴당 1~2회 호출한다 [확인] |
| 주의 | `PUT /api/wiki/pages/{page_id}/`, 제안 수락, 롤백 | 재색인 임베딩이 요청 스레드의 `on_commit`에서 동기로 돈다(컴파일·Dreaming은 Job 워커 스레드에서 돈다) [확인: `versions.py`]. 실제 임베딩으로 응답이 3초(→ 2절(2.3))를 넘으면 재색인을 Job 워커 스레드로 넘긴다 [가정] |

## 4.8 서비스 구성도

실선은 데이터 전달, 점선은 트리거(스케줄·커밋 후 호출)다. 화살표의 글자는 전달하는 데이터와 주기다.

```mermaid
flowchart TB
  USER["사용자 브라우저<br/>Vue 3 · S01~S09"]
  NGINX["HTTPS 프록시<br/>Nginx (운영)"]

  subgraph APP["API 서버 · Django + DRF (gunicorn 2w/4t)"]
    API["REST 뷰<br/>요청 검증 · 저장 결과 조회"]
    WORKER["Job 워커 스레드<br/>collect · compile · dreaming · topic"]
    REIDX["재색인<br/>reindex_wiki_page"]
    RAG["RAG 질의<br/>search_wiki + 답변"]
  end

  SCHED["배치 스케줄러<br/>Airflow LocalExecutor"]

  subgraph STORE["저장소"]
    PG[("서비스 원본<br/>PostgreSQL 16 · 12 테이블")]
    ES[("검색 색인<br/>Elasticsearch wiki_sections")]
    MEDIA[("이미지 보관<br/>LOCAL_MEDIA_ROOT")]
    BAK[("DB 백업<br/>T26")]
  end

  subgraph EXT["외부 원천"]
    NOTION["Notion API<br/>개인 필기"]
    ARXIV["arXiv API<br/>arxiv 채널 · 초록"]
    GEEK["GeekNews 피드<br/>rss 채널 · 요약"]
  end

  subgraph AI["AI API · LLM_API_KEY"]
    LLM["메인 LLM<br/>LLM_MODEL"]
    LIGHT["경량 LLM<br/>LLM_LIGHT_MODEL"]
    EMB["임베딩<br/>EMBEDDING_MODEL"]
  end

  USER <-->|"HTTPS REST JSON · 요청 시, Job 폴링 2~3초"| NGINX
  NGINX <--> API
  API -->|"202 + job_id · 요청 시 (Notion·URL·PDF·텍스트·컴파일)"| WORKER
  SCHED -.->|"topic_collect · 매일 KST 02:00<br/>POST /api/internal/topics/collect/"| API
  SCHED -.->|"wiki_dreaming · 매일 KST 03:00<br/>POST /api/internal/dreaming/run/"| API

  NOTION -->|"페이지 블록 · 이미지 · 수집 Job 때"| WORKER
  ARXIV -->|"Atom 초록 · 토픽당 하루 1회, 3초 간격"| WORKER
  GEEK -->|"Atom 20건 + 요약 페이지 · 하루 1회"| WORKER

  PG -->|"원문 청크 · rules_json · 처리 대상 원문"| WORKER
  WORKER -->|"기사 제목·초록 · 기사당 1회"| LIGHT
  WORKER -->|"원문 청크 + rules_json · 컴파일 묶음당 1~3회, Dreaming 원문당 1~4회"| LLM
  WORKER -->|"Dreaming 후보 문서 3개 검색"| ES
  WORKER -->|"원문 · 위키 버전 · 인용 · 제안 · job.result_summary"| PG
  WORKER -->|"Notion 이미지 파일 · 수집 즉시"| MEDIA

  API -->|"편집 · 수락 · 롤백 새 버전 · 즉시"| PG
  API -->|"대화형 스키마 · 턴당 1~2회"| LLM
  PG -.->|"버전 커밋 직후 on_commit"| REIDX
  REIDX -->|"H2/H3 섹션 텍스트 · 섹션당 1회"| EMB
  REIDX -->|"섹션 + 벡터 + citations"| ES

  API -->|"질문 · 요청 시"| RAG
  RAG -->|"질문 임베딩 1회"| EMB
  RAG -->|"hybrid 검색 · 상위 섹션"| ES
  RAG -->|"상위 섹션 + 질문 · 질문당 1회"| LLM
  RAG -->|"chat_log"| PG

  PG -->|"위키 · 브리핑 · 제안 · 버전 · 타임라인 조회"| API
  MEDIA -.->|"이미지 파일 · 제공 경로 미정"| NGINX
  PG -.->|"덤프 · 매일 1회 (미확인)"| BAK
```

Must 기능의 데이터가 화면까지 끊기지 않는 세 경로 [확인: 구성도의 화살표 기준]:

1. **수집 → 컴파일 → 열람**(FR-02·03·05·07·09·11): Notion·단건 입력 → Job 워커 → PostgreSQL → Job 워커(컴파일, 메인 LLM) → PostgreSQL → REST 뷰 → S03.
2. **Dreaming → 브리핑·검수**(FR-12·14·15): 스케줄러 → 내부 엔드포인트 → Job 워커(PostgreSQL 처리 대상 → ES 후보 검색 → 메인 LLM) → PostgreSQL → REST 뷰 → S04·S05·S06. 후보 검색이 `search_wiki`를 거치므로 DB Mock이 병합되기 전에는 이 경로가 실제로 돌지 않는다 [확인].
3. **재색인 → 검색 → 챗봇**(FR-17·18·19·20): 버전 커밋 → 재색인 → 임베딩 → ES → RAG 질의(메인 LLM) → `chat_log` → S03 챗봇 패널·10문항 평가표.
