# wikify — LLM Wiki & Dreaming 서비스 기획서

Notion 필기와 관심 토픽 문서(뉴스·RSS·arXiv)를 모아 문장마다 원문 출처가 달린 개념별 위키로 컴파일하고, 밤마다 새 원문으로 갱신(Dreaming)한 결과를 아침 브리핑과 근거 기반 챗봇으로 보여 주는 웹 서비스입니다.

> 교육 과정 "프로젝트 기획(12회차)" 산출물인 **서비스 기획서 초안**입니다. 구현과 발표의 기준이며, 구현하며 확인한 사실과 바뀐 결정을 반영해 계속 갱신합니다.
> - 기준일: 2026-12-10
> - 설계 기준: `main`(홍석진 PR #9~#14·#16~#21 병합, 2026-12-10)
> - 구현의 세부 계약(필드명·상태 코드·테이블)은 `docs/SPEC.md`, `docs/DB_SPEC.md`, `docs/contracts/`가 기준이고, 이 기획서와 다르면 그 문서가 우선합니다.

## 목차

| # | 항목 | 요구사항 | 위치 |
| --- | --- | --- | --- |
| 1 | 서비스 개요 | F1201 | 이 문서 [1절](#1-서비스-개요-f1201) |
| 2 | 기능과 화면 | F1202 | [docs/proposal/02-features-and-screens.md](docs/proposal/02-features-and-screens.md) |
| 3 | 데이터 설계 | F1203 | [docs/proposal/03-data-design.md](docs/proposal/03-data-design.md) |
| 4 | 데이터 처리와 서비스 구성 | F1204 | [docs/proposal/04-processing-and-architecture.md](docs/proposal/04-processing-and-architecture.md) |
| 5 | API 명세 | F1205 | [docs/proposal/05-api-spec.md](docs/proposal/05-api-spec.md) |
| 6 | 구현 계획과 결정 기록 | F1206 | [docs/proposal/06-plan-and-decisions.md](docs/proposal/06-plan-and-decisions.md) |
| A | 화면 와이어프레임 (선택) | F1207 | [docs/proposal/A-wireframes.md](docs/proposal/A-wireframes.md) |
| B | 개발 안내 (기술 스택·폴더·Orca·로컬 설정) | — | 이 문서 [부록 B](#부록-b-개발-안내) |

## 표기 범례

기획서 전체에서 데이터·수치·외부 조건·일정에 관한 서술에는 아래 표시를 붙입니다.

- **[확인]**: 저장소의 문서·코드, 직접 받은 데이터 샘플, 공식 문서로 확인한 사실
- **[가정]**: 확인하지 않은 전제, 목표치, 계산으로 낸 추정
- **[미확인]**: 확인이 필요하지만 아직 확인하지 못한 항목

화면 ID(S01~S09)와 과제 요소 이름(1.7)은 모든 절이 같은 것을 씁니다.

## 1. 서비스 개요 (F1201)

### 1.1 한 줄 소개

**wikify (LLM Wiki & Dreaming)**: Notion 필기와 관심 토픽 문서를 모아 문장마다 원문 출처가 달린 개념별 위키로 컴파일합니다. 밤마다 새 원문으로 위키를 갱신(Dreaming)하고, 그 결과를 아침 브리핑과 근거 기반 챗봇으로 보여 주는 개인 학습 위키 서비스입니다.

### 1.2 사용자

| 항목 | 내용 |
| --- | --- |
| 대표 사용자 | RAG·검색 기술을 공부하며 AI 서비스 개발 직무를 준비하는 주니어 개발자 1명 [가정: 사용자 인터뷰는 하지 않음] |
| 가진 데이터 | Notion에 쌓인 강의·스터디 필기, 따라 읽는 기술 뉴스와 논문 [가정] |
| 사용 범위 | 단일 사용자입니다. 13개 테이블 어디에도 사용자별 분리 컬럼이 없습니다 [확인: `docs/DB_SPEC.md`]. 회원가입과 다중 사용자 권한은 Won't입니다 [확인: `docs/PLAN.md` §4] |

**서비스를 여는 때** (화면별 표시 값과 그 출처의 기준 → 2절(2.6))

| # | 언제 | 왜 | 화면 | 보는 데이터 |
| --- | --- | --- | --- | --- |
| ① | 아침, 전날 밤 Dreaming이 끝난 뒤 | 밤사이 위키가 무엇을 왜 바꿨는지 확인하고, 자동 반영되지 않은 변경을 승인하거나 거절하려고 | S04 → S05 → S06 | 읽은 원문 수·자동 보강 수·새 제안 수(`job.result_summary`), 제안 3단 비교(`proposal.candidate_json`) |
| ② | 공부한 Notion 노트나 읽은 기사를 정리할 때 | 흩어진 필기를 개념별 문서로 묶으려고 | S02 → S03 | Job 진행 상태(`job.status`), 새 위키 문서와 문장별 `[n]` 출처 |
| ③ | 면접·과제 전 | 개념을 확인하고, 질문하고, 근거 원문까지 보려고 | S03(뷰어·출처 팝오버·챗봇), S09 | 위키 섹션, `source_chunk` 발췌·`original_url`·수집일, 챗봇 답변과 인용 |

### 1.3 해결할 문제

| 불편 | 원인 | wikify의 해결 |
| --- | --- | --- |
| 같은 개념의 필기가 여러 Notion 페이지에 흩어져 있어 정리에 시간이 든다 [가정] | 필기는 날짜나 강의 단위로 쌓이고 개념 단위로 다시 묶이지 않는다 [가정] | 스키마(분류 기준·목차)를 기준으로 LLM이 컴파일해 개념별 문서를 만든다 (FR-05~07) |
| 새 기사·논문이 나올 때마다 노트를 고치기 어렵다 | 새 문서가 매일 나온다. 초록에 "retrieval augmented generation"이 들어간 arXiv 논문만 하루 4.7~6.6건이고 [확인: 샘플 계산], GeekNews 글은 하루 46~61건이다 [가정: 글 번호로 추정] (→ 1.6.1) | 야간 Dreaming이 새 원문을 기존 문서와 대조한다. 보강은 자동 반영하고, 충돌·삭제·직접 편집 문서의 변경은 제안으로 만든다 (FR-12, FR-14) |
| 정리한 내용이 어디서 왔는지 확인하기 어렵다 [가정] | 요약하고 다시 쓰는 과정에서 문장과 원문의 연결이 끊긴다. LLM 요약은 원문에 없는 문장을 만들 수 있다 [가정] | LLM이 쓴 문장마다 `source_chunk` 인용을 달고, `quote_text`가 원문과 일치하는지 코드로 검증한다 (FR-07, FR-10, `AGENTS.md` §7.3) |
| 무엇이 언제 바뀌었는지 모른다 [가정] | 노트를 덮어쓰면 이전 내용과 그 근거가 사라진다 | 불변 버전 이력, Diff·롤백, 이슈 타임라인을 둔다 (FR-15, FR-16) |

**문제 정의 한 문장**

> RAG·검색 기술을 공부하는 주니어 개발자가 Notion 필기와 새 기사·논문이 계속 쌓이는 상황에서, 흩어진 노트를 개념별로 정리하고 최신 내용으로 고치는 데 시간이 들고 내용의 출처를 확인하기 어려우므로, Notion 필기와 관심 토픽의 뉴스·RSS·arXiv 문서를 모아 문장마다 원문 출처가 달린 개념별 위키와 야간 자동 갱신(Dreaming)·변경 브리핑·근거 기반 챗봇을 제공한다.

- 문장 속 "뉴스"는 팀이 정한 범위입니다. 샘플로 확인한 뉴스 API 후보 두 곳(Google News RSS, 네이버 검색 API)은 이용 조건 때문에 쓸 수 없고 [확인], 기술 뉴스 요약은 `rss` 채널의 GeekNews 피드로 조건부 가능합니다 [확인]. `news` 채널을 뺄지는 팀이 정합니다 [미확인] (→ 1.6.1, 6절(DR19)).

**점검**

| 질문 | 답 | 결과 |
| --- | --- | --- |
| 대표 사용자가 1명인가 | 주니어 개발자 1명을 대상으로 하는 단일 사용자 구조다 | 예 [확인: `docs/DB_SPEC.md`] |
| 데이터로 풀 수 있는가 | 원문을 인용 단위인 `source_chunk`로 나눠 위키 문장의 근거(`wiki_citation`)로 쓴다. 정리는 컴파일이, 갱신은 Dreaming이 맡는다. 시드 원문 03·04·05가 자동 반영·충돌 제안·무시로 갈리는 코드 경로는 테스트가 정한 LLM 출력으로 확인했다 [확인: `backend/wiki/tests/test_dreaming.py`]. 실제 LLM의 판단과 출력 품질은 아직 재지 않았다 [미확인] | 예 (품질은 미확인) |
| 지금 받을 수 있고 계속 갱신되는가 | arXiv API는 지금 받을 수 있고 일~목(미 동부) 발표로 갱신된다 [확인]. GeekNews 피드는 조건부로 가능하다 [확인]. Notion은 공식 문서만 확인했고 실제 호출은 T04에서 한다 [미확인]. 뉴스 API 후보 두 곳은 쓸 수 없다 [확인] | 예 (`news` 채널은 제외 검토, Notion은 미확인) |
| 화면에서 무엇을 보여 주는가 | 문장별 `[n]` 출처 팝오버(S03), 밤사이 변경 수치 3개(S04), 제안 3단 비교(S05), 버전 Diff(S06), 버전별 변화와 근거 원문 수집일(S09), 출처가 달린 챗봇 답변(S03) | 예 (→ 2절(2.5·2.6)) |

### 1.4 주요 기능 (MoSCoW)

분류 기준: Must = `docs/SPEC.md` §1의 P0, Should = P1, Could = P2와 선택 작업 O01~O05, Won't = `docs/PLAN.md` §4 Non-Goals·§5 Post-MVP·HDFS. 기능별 화면·API·저장 데이터·작업과 Must 수용 조건의 기준은 2절(2.1·2.2)입니다.

| MoSCoW | 기능 (FR) | 단계 |
| --- | --- | --- |
| Must (P0, 13건) | 원문 수집·중복 차단(FR-02·03), 프리셋 스키마 3종(FR-05), 비동기 컴파일·출처 코드 검증(FR-07), 3단 워크스페이스(FR-09), 에디터·수정 보호(FR-11) | MVP 1 |
| Must | 야간 Dreaming(FR-12), 제안 수락·거절(FR-14), Diff·롤백(FR-15), 섹션 재색인(FR-17), 하이브리드 검색(FR-18), 출처 기반 RAG 챗봇(FR-19) | MVP 2 |
| Must | 10문항 검색 평가·HTTPS 배포(FR-20) | MVP 3 |
| Should (P1) | 출처 팝오버(FR-10, MVP 1) / Google 로그인(FR-01)·대화형 스키마(FR-06)·모닝 브리핑(FR-13) (MVP 2) / 관심 토픽 자동 수집(FR-04)·이슈 타임라인(FR-16) (MVP 3) | MVP 1~3 |
| Could | 내부 링크 자동 연결(FR-08, P2지만 PR #9에 구현됨 [확인]), O01~O05(수집 인박스, 공유 링크, 문단 단위 보호, 백링크·연결 추천, `pgvector` 폴백) | 보류 |
| Won't | 회원가입·다중 사용자 권한, 지식 그래프 시각화, PDF 내보내기, 경력기술서 생성, Post-MVP 백로그, HDFS | — |

- FR-10(출처 팝오버)과 FR-13(모닝 브리핑)은 Should(P1)이지만 1.5의 3분 시연과 12/11·12/16 통합 시나리오(`docs/PLAN.md` §3)의 핵심 장면입니다 [확인]. 등급은 P1로 두고 일정·컷라인에서만 Must처럼 다루자는 안이 있으며, 등급을 올릴지는 팀이 정합니다 [미확인] (→ 6절(DR22)).

### 1.5 시연 목표와 순서 (3분)

**시연 목표**: 다음 흐름을 출처까지 따라가며 확인하는 것입니다. 아래 표는 구현이 끝난 뒤 동작을 확인하는 합격 기준으로도 씁니다.

1. Notion 필기 2건이 문장마다 출처가 달린 위키가 된다.
2. 밤사이 들어온 원문 3건(보강·충돌·노이즈)이 자동 반영, 제안, 무시로 나뉜다.
3. 그 결과를 브리핑, 제안 검수, Diff, 챗봇, 타임라인에서 볼 수 있다.

**시연 데이터와 준비**

- **원문**: `backend/seeds/sources/`의 5건을 씁니다 [확인].
  - 초기: 01 "RAG 스터디 노트", 02 "검색 기법 정리: BM25와 벡터 검색"
  - 보강: 03 "하이브리드 검색에서 RRF를 쓰는 이유"
  - 충돌: 04 "청크 크기 권장값을 다시 본다". 시드 위키 `chunking`의 "500토큰"과 원문의 "200토큰"이 맞지 않습니다 [확인]
  - 노이즈: 05 "성수동 카페 방문 후기"
- **시작 상태**: 프리셋 스키마 3종은 데이터 마이그레이션이 아니라 `loaddata demo` fixture로만 들어갑니다 [확인: `backend/*/migrations/`에 데이터 적재 없음]. 이 fixture에는 `demo@local` 사용자, 원문 01·02와 청크 14개, 위키 5건도 함께 들어 있습니다 [확인: `backend/seeds/README.md`]. 그래서 fixture를 넣고 시작하면 2행은 같은 slug에 새 버전을 더하는 재컴파일이 되고(바뀐 것이 없으면 버전 없음), 빈 위키에서 2행을 보이려면 프리셋만 넣는 방법을 따로 정해야 합니다 [미확인: 팀 결정]. Dreaming의 새 문서 스키마 폴백과 S07 Mock도 프리셋 `개념 위키`가 있어야 동작합니다 [확인: `backend/wiki/services.py`, `backend/wiki/schema/services.py`].
- **01·02 입력**: 시연용 Notion 페이지에 옮겨 두고 Notion으로 등록합니다 [미확인: T04에서 Notion 접근을 검증하기 전]. 접근이 안 되면 텍스트로 입력합니다.
- **03~05 입력**: 시드 URL이 example.com 가상 주소라서 URL 수집이 안 됩니다 [확인: `backend/seeds/manifest.json`]. 그래서 텍스트로 입력합니다 [가정]. 부록 A(A.1)의 와이어프레임은 manifest대로 URL 입력으로 그렸으므로, 시드를 실제 URL 원문으로 바꿀지 함께 정합니다 [미확인].
- **Dreaming 실행**: 원래 매일 KST 03:00에 도는 배치입니다 [확인: `backend/dags/dreaming_dag.py`, → 6절(DR18)]. 시연에서는 Airflow에서 `wiki_dreaming`을 한 번만 실행합니다 [가정]. 로컬 환경은 DAG가 일시정지 상태로 생성됩니다 [확인: `infra/docker-compose.yml`]. 켜는 시점은 아래 "compose 첫 실행 순서"를 따릅니다.
- **compose 첫 실행 순서**: 새 DB에서는 첫 Google 로그인보다 먼저 `docker compose -f infra/docker-compose.yml exec backend python manage.py loaddata demo_sources`를 실행합니다. fixture의 `demo@local`이 `auth.user` pk=1이라, 먼저 로그인한 사용자 행을 덮어써 다시 로그인해야 합니다 [확인: 12/14 재현]. `wiki_dreaming`은 4행에서 원문 03~05를 넣은 뒤에 `docker compose -f infra/docker-compose.yml exec airflow-scheduler airflow dags unpause wiki_dreaming`으로 켭니다. `catchup=False`라 켜는 순간 지난 주기 실행이 하나 생길 것이므로 그 실행을 "어젯밤 배치"로 쓰고 따로 실행하지 않습니다 [미확인: Airflow를 띄워 보지 않음]. 켜도 실행이 생기지 않으면 Airflow 화면에서 한 번만 손으로 실행합니다. 처리할 원문이 없는 실행이 뒤에 또 성공하면 브리핑(최근 성공한 Dreaming 기준)이 0건으로 바뀝니다 [확인: `backend/wiki/review/services.py` `latest_briefing`].
- **선행 조건**:
  - Dreaming(4~6행)은 `search_wiki`로 후보 문서를 찾고, 챗봇(9행)도 같은 검색을 씁니다. MVP 1에서는 `backend/search_rag/contracts.py`가 DB에서 섹션 BM25를 직접 계산합니다 [확인: `backend/search_rag/README.md`]. ES(T16)로 바꿔도 두 함수의 계약은 그대로입니다.
  - fixture 적재는 재색인을 부르지 않습니다 [확인: 재색인은 `backend/wiki/versions.py`에서만 부름]. ES 구현 뒤에는 시드 위키 5건(섹션 14개)을 `python manage.py reindex_wiki`로 따로 재색인합니다 [확인: `backend/seeds/README.md`, PR #17].
- **LLM**: 실제 LLM 호출이 주 경로입니다. `USE_MOCK_LLM=true`의 기계적 Mock은 Dreaming에서 후보 1위 문서에 원문 첫 문장을 `add`만 하므로 충돌 제안(5·6행)을 만들지 못합니다 [확인: `backend/wiki/compiler/mock.py`]. 비상용인 시드 시나리오 녹화 재생은 코드와 `record_llm` 명령이 PR #19로 병합됐고, 녹화 4건(컴파일 1·Dreaming 3)도 PR #23으로 병합됐습니다. 재생하려면 동작하는 `search_wiki`(Mock 또는 ES)가 있어야 합니다 [확인: `backend/seeds/llm_recordings/README.md`, → 6절(DR8)].
- **기대값의 성격**: 생성 문서 6건, 브리핑 수치(읽은 원문 3·자동 보강 2·새 제안 3), 타임라인 원문은 실제 LLM 녹화(PR #23)를 재생한 값입니다 [확인: `backend/wiki/tests/test_llm_recording.py`]. 실제 LLM으로 다시 돌리면 달라질 수 있습니다.

| # | 시간 | 화면 | 사용자 행동 | 확인할 데이터 결과 (합격 기준) | API | 저장 데이터 · 작업 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 0:00 | S01 | 로그인한다(Google, 지연 시 데모 계정. 데모 계정은 `DJANGO_DEBUG=true`·`DEV_BYPASS_AUTH=true`에서만 됨) | S03로 들어가고, 이후 보호 API가 `401`을 내지 않는다 | `POST /api/auth/google/` | Django 사용자 테이블(13개 테이블 밖) |
| 2 | 0:10 | S02 | 원문 01·02를 등록하고 목록을 확인한다. 프리셋 `개념 위키`를 고르고 컴파일한다 | 원문 목록 2건. 진행 상태가 `queued → running → succeeded`로 바뀌고, 끝나면 S03로 자동 진입한다. 좌측 목록에 개념 문서 6건(`rag`·`embedding`·`chunking`·`bm25`·`vector-search`·`hybrid-search`)이 보인다 [확인: 녹화 `compile-initial`, PR #23. 실제 LLM으로 돌리면 달라질 수 있음] | `POST /api/sources/notion/` ×2(`202`), `GET /api/sources/`, `GET /api/schemas/`, `POST /api/wiki/compile/`(`202` + `job_id`), `GET /api/jobs/{job_id}/`(2~3초 폴링) | `source_document`·`source_version`·`source_chunk`, `job`(`collect`, `compile`) → `wiki_page`·`wiki_version`·`wiki_citation`·`wiki_relation` / 수집 Job, 컴파일 Job, 재색인 |
| 3 | 0:40 | S03 | `하이브리드 검색` 문서를 열고 문장 끝 `[1]`을 누른다. 이어서 본문의 `BM25` 링크를 누른다 | 팝오버에 원문 2~3줄(`body_text`), 원문 제목, 수집일, `original_url`이 보인다. 수집일은 인용한 원문 버전의 수집 시각(`version_collected_at`, KST 표시)이다. 원문을 다시 수집해 v2를 인용했다면 v2의 날짜가 보이고 문서 최초 수집일(`document.collected_at`)은 함께 적는다. 링크를 누르면 `bm25` 문서로 이동한다 | `GET /api/wiki/pages/`, `GET /api/wiki/pages/{page_id}/`, `GET /api/chunks/{chunk_id}/` | 읽기만 한다 |
| 4 | 1:00 | S02 | 원문 03·04·05를 텍스트로 입력한다. "어젯밤 배치"로 `wiki_dreaming`을 실행한다 | 원문 목록 5건, Dreaming Job이 `succeeded`가 된다 | `POST /api/sources/upload/` ×3(`202`), (Airflow가 호출) `POST /api/internal/dreaming/run/`, `GET /api/jobs/{job_id}/` | `source_*`, `job`(`dreaming`) / Dreaming DAG(`wiki_dreaming`), Dreaming Job(`dreaming`) |
| 5 | 1:15 | S04 | S03 상단의 브리핑 카드를 본다 | 읽은 원문 3(노이즈 포함), 자동 보강 2(`하이브리드 검색`에 RRF 문장 2개, `청킹`에 문장 3개), 새 제안 3(`청킹` 2·`하이브리드 검색` 1, 승인 대기 배지 합계 3). 새 문서 `RRF`는 숫자에는 없지만 카드의 `updated_pages` 목록에는 함께 나오므로 목록 길이가 "자동 보강" 수와 다르다 [확인: 녹화 `dreaming-03~05`, PR #23, `backend/wiki/review/services.py`] | `GET /api/briefing/latest/` | `job.result_summary`(`sources_read`, `pages_updated`, `proposals_created`) |
| 6 | 1:30 | S05 | `청킹` 제안을 열어 3단 비교를 보고 수락한다 | `청킹`의 교체 제안에서 기존 "500토큰" 문장, 변경안 "200토큰", 근거 원문 04 발췌가 나란히 보인다. 수락하면 새 버전이 생기고 `청킹` 배지가 2에서 1이 된다(남은 1건은 근거를 잃은 실습 문장 삭제 제안) [확인: 녹화 재생으로 제안 3건 모두 수락됨] | `GET /api/proposals/`, `POST /api/proposals/{proposal_id}/decision/` | `proposal.status=accepted`, `wiki_version`(`author_type=proposal_accept`) / 재색인 |
| 7 | 1:50 | S06 | `청킹`의 두 버전을 Diff로 비교한 뒤 이전 버전으로 되돌린다 | 바뀐 줄이 하이라이트된다. 되돌리면 과거 버전을 고치지 않고 새 버전("버전 N(으)로 되돌리기")이 추가된다. 대상 내용이 현재와 같아도 롤백 버전은 남는다 | `GET /api/wiki/pages/{page_id}/versions/`, `POST /api/wiki/pages/{page_id}/rollback/` | `wiki_version`(`author_type=rollback`) / 재색인 |
| 8 | 2:05 | S03 | `임베딩` 문서의 한 문장을 에디터로 고쳐 저장한다 | 새 버전이 생기고 직접 편집 보호 표시(`user_edited=true`)가 붙는다 | `PUT /api/wiki/pages/{page_id}/`(`base_version_no` 포함) | `wiki_version`(`author_type=user`), `wiki_page.user_edited` / 재색인 |
| 9 | 2:20 | S03 우측 | "하이브리드 검색에서 RRF를 쓰는 이유는?"을 묻고 답변의 `[1]`을 누른다. 이어서 "성수동 카페 영업시간은?"을 묻는다 | 첫 답변에 위키 섹션과 원문 03 인용이 붙고, 누르면 해당 섹션으로 스크롤된다. 둘째 질문에는 "현재 위키에서 근거를 찾지 못했습니다."가 나온다 | `POST /api/chat/`(`retrieval_mode=hybrid`) | `chat_log` / RAG 질의(`search_wiki`) |
| 10 | 2:40 | S08 → S09 | 토픽 `retrieval augmented generation`을 채널 `arxiv`로 등록한다. `하이브리드 검색`의 타임라인을 연다 | 토픽 목록에 1건이 보인다. 타임라인에 버전별 `change_summary`와 그 버전에서 새로 인용된 원문·수집일(`sources[].collected_at` = 인용한 원문 버전의 생성 시각)이 보이고, Dreaming이 만든 버전에는 원문 03이 나온다 [가정] | `POST /api/topics/`, `GET /api/topics/`, `GET /api/wiki/pages/{page_id}/versions/`(`sources`) | `topic` / 토픽 수집 DAG(`topic_collect`)는 KST 02:00에 돌아서 시연 중에는 결과를 보여 주지 않는다 |

- **예비 시연**(질의응답용, 3분에는 넣지 않음 [가정]):
  - S07 대화형 스키마로 새 revision을 만들고 재컴파일에 반영한다.
  - 옛 `base_version_no`로 저장해 `409 VERSION_CONFLICT`를 확인한다.
  - 같은 원문을 다시 넣어 `409 DUPLICATE_SOURCE`를 확인한다.
  - 10문항 검색 평가 비교표를 보여 준다.
- **수집일**: 3행 팝오버와 10행 타임라인의 수집일은 모두 인용한 원문 버전의 수집 시각입니다(`version_collected_at`, `sources[].collected_at`). 원문을 다시 수집해 v2를 인용하면 v2의 날짜가 보입니다. 청크 API의 `version_collected_at`은 이 PR에서 계약 예시에 추가해 제안했습니다 [가정: T07 구현, 최수빈·김혜현 검토] (→ 3절(3.3)).
- **시간 위험**: 컴파일과 Dreaming의 LLM 응답 시간을 아직 재지 않아 3분 안에 끝나는지 모릅니다 [미확인]. 목표치(원문 2건 컴파일 2분 이내, 챗봇 p95 10초)는 2절(2.3)의 [가정]을 따르고 T27 리허설에서 잽니다.
  - 표의 시각 배분(2행 컴파일 30초)은 실제 LLM 기준이 아닙니다. 녹화 재생(`USE_MOCK_LLM=true`, 실제 LLM 출력 녹화를 재생, PR #19) 기준입니다 [가정].
  - 실제 LLM으로 시연하면 컴파일 목표가 2분이라 3분 안에 들지 않으므로, 2행은 컴파일을 시작해 진행 상태만 보이고 미리 컴파일해 둔 결과로 넘어갑니다 [가정].
  - 3분은 리허설에서 확인할 목표입니다.

### 1.6 타당성 검토 결과

| 검토 | 결과 | 근거 |
| --- | --- | --- |
| 데이터 타당성 | **가능**: 주제는 유지합니다. 단, `news` 채널은 **불가**, Notion 실제 호출은 **미확인**입니다 | 1.6.1 |
| 기술 타당성 | **가능**: 단, 실제 LLM 출력 품질과 8GB 서버 동시 구동은 **미확인**, 검색(`search_rag`)은 **미구현**입니다 | 1.6.2 |
| 비용·일정 타당성 | 비용은 **미확인**(단가 미확인, 호출은 하루 수십 회 규모 [가정]), 일정은 **가능(조건부)**입니다 | 1.6.3 |

**1.6.1 데이터 타당성** (샘플 확인: 2026-12-10 00:22~00:25 UTC, 호스트당 요청 3회 이내. ID는 3절(3.1)의 데이터 소스 ID이고, 항목별 상세는 → 3절(3.2))

| ID | 원천 | 역할(채널) | 판정 | 핵심 근거 |
| --- | --- | --- | --- | --- |
| D3 | arXiv API (`export.arxiv.org/api/query`) | `arxiv` 주 경로 | 가능 | HTTP 200으로 100건을 받았다 [확인]. 메타데이터는 CC0, PDF 저장·제공 금지, 3초에 1회·동시 연결 1개 [확인]. 발표는 KST 월~금 10:00 [확인: 발표 일정, 시차는 계산]. 구절 "retrieval augmented generation" 기준 하루 4.7~6.6건 [확인: 샘플 계산] |
| D4 | arXiv RSS (`rss.arxiv.org/rss/cs.CL`) | `rss` 보조, API 장애 때 대체 | 조건부 가능 | 한 번 발표분이 188건으로 키워드 질의의 약 28배라 키워드 1차 필터가 필요하다 [확인: 샘플 계산]. 항목마다 `dc:rights` 라이선스가 있고 토·일은 쉰다 [확인] |
| D5 | GeekNews 피드 (`news.hada.io/rss/news`) | `rss` 1차 후보(한국어 기술 뉴스 요약) | 조건부 가능 | FeedBurner를 거쳐 20건을 받았다 [확인]. robots.txt `ai-input=yes`·`ai-train=no`, 약관 제10조가 과도한 자동화 요청을 금지한다 [확인]. 재사용·저장 허락은 [미확인]. 하루 46~61건이고 피드 20건은 약 7.9시간분이다 [가정: 글 번호로 추정]. 표본 20건 중 RAG 관련 제목은 0건 [확인] |
| D1 | Notion API | 개인 필기(FR-02) | 조건부 가능(실호출 미확인) | 토큰이 없어 공식 문서 3건만 확인했다 [확인]. 연결당 분당 180회(Business·Enterprise 600회), 넘으면 `429`+`Retry-After`, 파일 URL은 1시간 뒤 만료 [확인]. 하루 변경 0~5페이지면 약 35회 호출로 분당 한도의 1/5이다 [가정: 계산] |
| D2 | 단건 입력(URL·PDF·텍스트) | 사용자가 직접 넣는 문서 | 해당 없음 | 사용자 입력이라 외부 샘플 대상이 아니다. 계약은 `docs/SPEC.md` §7.1 [확인] |
| D6 | Google News RSS | `news` 후보 | 불가 | 피드 고지가 개인 피드 리더의 비상업 용도만 허용한다. 링크가 원문으로 가지 않고 요약도 없다 [확인] |
| D7 | 네이버 검색 API(뉴스) | `news` 후보 | 불가 | 약관 2.3이 AI 입력·저장을 금지하고, 2026-07-30부터 신규 신청을 받지 않는다 [확인] |
| D8 | 시드 원문 5건 | 시연·테스트 | 가능 | `backend/seeds/sources/` 5건, 각 1,111~1,774 bytes, 팀이 만든 가상 원문 [확인] |

- **결론**: 주제를 바꾸지 않습니다.
  - 개인 필기(Notion)와 논문(arXiv)이 핵심 원천입니다. arXiv는 받을 수 있음을 확인했고 [확인], Notion은 실측이 남았습니다 [미확인].
  - `news` 채널(뉴스 API)은 이용 조건 때문에 쓸 수 없습니다 [확인]. 기술 뉴스는 `rss` 채널의 GeekNews로 받는 안이 남습니다(조건부).
  - `docs/PLAN.md` §4 Plan B는 지연 시 FR-04 채널을 "뉴스 API 또는 RSS 1종"으로 줄이는 것입니다 [확인]. `news`를 빼고 `rss`+`arxiv` 2채널로 가는 안은 Plan B와 다른 범위 변경이라 수집 담당(최수빈)과 팀이 정합니다 [미확인] (→ 6절(DR19)).
  - 정해지면 S08의 채널 선택지, `topic.channel` 값, 1.3의 문제 정의 문장을 함께 고칩니다. 그때까지 화면과 문서는 "`rss`·`arxiv` 지원, `news`는 팀 결정 전까지 미지원"으로 표시합니다.
- **데이터가 설계에 주는 조건**(PDF 미저장, 영어 `quote_text` 유지, Notion 이미지 즉시 로컬 저장 후 `content_hash`, 하루 1회 수집 시 GeekNews 누락, 시연은 시드 원문 사용) → 3절(3.3).

**1.6.2 기술 타당성**

| 역할 | wikify에서 맡는 일 | 근거와 상태 | 판정 |
| --- | --- | --- | --- |
| 수집 | Notion, arXiv API, RSS·Atom을 순차로 호출한다. `Retry-After`와 백오프를 지킨다 | 호출 한도는 1.6.1에서 확인했다 [확인]. `httpx`·`pypdf`는 `backend/requirements.txt`에 있고, RSS·Atom은 표준 `xml.etree`로 읽힌다 [확인: 샘플 분석]. 수집 로직(T05~T07, T19, T22)은 아직 없다 [확인] | 가능 |
| 스트리밍 | 쓰지 않는다. 원천이 하루 1회 발표(arXiv)되거나 사용자 요청 단위라 이벤트 스트림이 필요 없다 [가정]. 실시간 가공은 요청 시 Job과 저장 직후 재색인으로 한다 (→ 1.7) | — | 해당 없음 |
| 배치 | Airflow `LocalExecutor`로 `topic_collect`(UTC 17:00 = KST 02:00) 다음에 `wiki_dreaming`(UTC 18:00 = KST 03:00)을 돌린다. DAG는 내부 HTTP 엔드포인트만 부르고 Job을 3초 간격으로 폴링한다. 같은 입력의 Job은 advisory lock 안에서 조회·생성해 하나만 돌고, 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job은 버려진 것으로 보고 `failed`(`INTERNAL_ERROR`)로 정리한 뒤 새로 시작한다(컴파일·Dreaming 공통) | [확인: `backend/dags/`, `backend/wiki/jobs.py`, `docs/DB_SPEC.md` §10 `job.created_at`, → 6절(DR1·DR18·DR20)]. 버려진 Job은 heartbeat 없이 시간으로만 판정한다 [확인: 코드 주석]. Airflow 2.10.4 이미지에서 두 DAG 모두 파싱을 통과했다 [확인: PR #12·#14 테스트 기록] | 가능 |
| 추천 | 내부 링크를 자동으로 연결하고(FR-08), 문서 간 관계(`broader`, `prerequisite`, `contrasts`)를 `wiki_relation`에 저장한다. 조회 화면은 Could(O04)다 | 컴파일 코드에 구현됨(PR #9) [확인] | 가능 (화면은 Could) |
| 검색 | ES 8 `wiki_sections`(H2/H3 섹션 단위, Nori와 `dense_vector` 768차원 cosine)를 쓰고, `search_wiki`는 `keyword`·`vector`·`hybrid` 세 모드를 지원한다 | ES 8.15.3 컨테이너는 `mem_limit: 2g`, JVM은 `-Xms1g -Xmx1g`이다 [확인: `infra/docker-compose.yml`, `.env.example`]. MVP 1의 `backend/search_rag/contracts.py`는 ES 없이 DB에서 섹션 BM25를 계산하고 세 모드를 모두 keyword로 처리한다 [확인: `backend/search_rag/README.md`]. OOM이 반복되면 `pgvector`로 바꾼다(O05) | 가능 (미구현) |
| 보관 | PostgreSQL 16이 원본(SoT)이다. 이력은 불변으로 두고, 이미지는 로컬에 영구 저장하며, DB를 백업한다 (→ 6절(DR2)) | `SourceVersion`·`WikiVersion`은 수정하려 하면 예외를 낸다 [확인: `backend/collector/models.py`, `backend/wiki/models.py`]. 백업(T26)은 아직 없다 [확인] | 가능 |
| AI | LangChain `init_chat_model`과 `with_structured_output`(Pydantic v2)으로 구조화 출력을 받는다. 응답 해석 실패·응답 거부·출력 잘림은 `LLM_OUTPUT_INVALID`로 기록한다. 출처는 코드로 검증한다: 정규화 후 부분 문자열(10자 이상)이어야 하고, 원문에서 잘라 낸 구간을 저장하며, 출처 마커가 없거나 마커로 끝나지 않는 서술 줄이 있으면 실패다. 검증은 문서 단위 부분 성공이다. Dreaming의 분기는 LLM이 아니라 코드가 정한다 | [확인: `backend/wiki/llm.py`, `docs/SPEC.md` §8.1·§8.2, → 6절(DR3·DR4·DR5·DR7·DR12)]. 부분 성공은 `AGENTS.md` §7.3 문구와 어긋나 팀 합의 대기다 [확인: PR #9]. 테스트는 `USE_MOCK_LLM=true`로 통과했다고 기록돼 있다 [확인: PR #9~#14 테스트 기록, 이번 검토에서 다시 실행하지 않음]. 실제 `claude-sonnet-5-5`는 녹화 4건에서 출처 검증을 모두 통과했지만(PR #23) 그 밖의 출력 품질과 인용 통과율은 [미확인] | 가능 (품질은 미확인) |
| 서버 | 8GB 서버 한 대에 PG, ES, Airflow, DRF(gunicorn 2w/4t), Nginx를 함께 올린다 | 동시 구동 메모리를 아직 재지 않았다(T20) [미확인] | 미확인 |

**1.6.3 비용·일정 타당성**

AI API 호출 (추정 기준 모델: 메인 `claude-sonnet-5-5`, 경량 `claude-haiku-5-5`, 임베딩 `gemini-embedding-2`(768차원). 서버 키는 `LLM_API_KEY` 하나이고 공급자는 키 접두사로 정하며, 모델은 `LLM_MODEL`·`LLM_LIGHT_MODEL`·`EMBEDDING_MODEL`로 고른다 [확인: PR #34]. 하루 추정의 기준 → 4절(4.5))

| 처리 단위 | 모델 | 호출 수 | 근거 |
| --- | --- | --- | --- |
| 컴파일 Job 1건(원문 여러 건 묶음) | `LLM_MODEL` | 보통 1회, 최대 3회: 첫 호출, 응답 해석 실패 시 재호출 1회, 실패 문서 수리 1회(수리는 재호출 없음) | [확인: `backend/wiki/compiler/service.py`] |
| Dreaming 원문 버전 1건 | `LLM_MODEL` | 보통 1회, 최대 4회: 첫 호출과 수리 호출이 각각 해석 실패 시 1회씩 재호출한다. 노이즈 판정에도 1회를 쓰고, 새 문단이 없는 v2는 0회 | [확인: `backend/wiki/services.py`의 `_dream_one`·`_generate_dreaming`] |
| 대화형 스키마 1턴 | `LLM_MODEL` | 1~2회(해석 실패·규칙 위반 시 1회 재시도, 2회 실패면 `502 LLM_OUTPUT_INVALID`) | [확인: `backend/wiki/schema/services.py`] |
| 토픽 후보 문서 1건 | `LLM_LIGHT_MODEL` | 관련도·신규성 판정 1회 | [가정: T22 설계 전이라 묶음 호출 여부 미정] |
| 위키 문서 1건 재색인 | `EMBEDDING_MODEL` | H2/H3 섹션 수만큼. 시드 위키는 5건 합계 14섹션 | [확인: `backend/seeds/wiki/`]. 묶음 호출 여부는 [가정: T16 전] |
| RAG 질문 1건 | `LLM_MODEL`과 `EMBEDDING_MODEL` | 답변 1회(임계값 미만이면 0회)와 질의 임베딩 1회 | [가정: T17 전] |

- **하루 규모**(대표 사용자 1명, `arxiv` 토픽 1개와 `rss` 토픽 1개 기준): 토픽 후보 최대 5~9건, Dreaming 원문 버전 5~14건, 질문 10~20건을 넣으면 메인 모델 15~64회, 경량 모델 5~9회, 임베딩 18~64회입니다 [가정] (→ 4절(4.5)).
- **토큰**: arXiv 초록은 평균 약 375토큰이므로, 필터 입력은 토픽당 하루 약 2~3천 토큰에 프롬프트가 더해집니다 [가정: 영문 4자를 1토큰으로 봄]. 컴파일·Dreaming은 시드 녹화 4건에서 호출당 입력이 약 3.4~4.3천 토큰이었습니다 [확인: `backend/seeds/llm_recordings/README.md`]. 그보다 긴 원문의 토큰 수는 [미확인]입니다.
- **하루 비용**: 작업별로 (호출 수 × 호출당 토큰 × 모델 단가)를 더한 값입니다. 단가는 공식 가격표 확인 필요 [미확인]이므로 금액은 계산하지 않았습니다. 호출이 하루 수십 회 규모라 2주 개발·시연 범위에서 비용이 결정적인 위험은 아니라고 봅니다 [가정].

일정 (2026-12-10 기준, 상세 → 6절(6.1·6.7))

| 구분 | 내용 |
| --- | --- |
| `main`에 병합됨 | T01~T03, T08(프리셋 3종, `GET /api/schemas/`), T28(Job, 인증 우회, 에러 형식) (PR #1~#8) [확인] |
| 병합(홍석진, 12/10) | PR #9(T09 컴파일·출처 검증) → #10(T10 위키 API, `job.created_at` 마이그레이션) → #11(T18 버전·롤백·스키마 생성) → #12(T15 Dreaming·DAG) → #13(T18 제안·브리핑·대화형 스키마) → #14(T23 타임라인·토픽 DAG), #16(운영 settings), #17(시연 리셋), #18(배치 실패 알림), #19(녹화 재생 Mock), #20(인계 노트), #21(503 장애 응답) [확인] |
| 그 뒤 병합·리뷰 중(홍석진) | 병합: #15(이 기획서), #22(LLM·임베딩 키 분리), #23(실제 LLM 녹화), #25(문서 윤문). 리뷰 중: #26(`config/urls.py`에 collector 연결, #24 위에 쌓음) [확인] |
| 아직 병합 전 | 최수빈 T05·T06(PR #24, 리뷰 수정 요청 5건 대기)과 T07, 김혜현 T11·T12(화면)와 `search_rag` DB Mock [확인] |
| 화면 | 프론트엔드는 빈 화면 2개(`frontend/src/views/`)뿐이라 S01~S09 9개 화면이 남았다 [확인] |
| LLM | 녹화용 실제 호출 4회(PR #23) 말고는 `USE_MOCK_LLM=true`로 개발 중이다 [확인] |
| 남은 일정 | 12/11 MVP 1 통합, 12/16 MVP 2 통합, 12/18 기능 동결, 12/21 발표 인계 [확인: `docs/PLAN.md` §1] |
| 컷라인 | 12/13에 늦으면 OAuth를 데모 계정으로 바꾼다. 12/16에 늦으면 토픽 수집을 "뉴스 API 또는 RSS 1종"으로 줄인다. OOM이 반복되면 `pgvector`로 바꾼다 [확인: `docs/PLAN.md` §4] |

- **판정: 가능(조건부)**
  - 위키 백엔드는 선행 작업이 병합되는 즉시 착수하는 원칙으로 WBS 날짜보다 먼저 진행해 MVP 3 타임라인 API까지 PR로 올라와 있습니다 [확인: PR #14, → 6절(DR17)].
  - 위험은 12/11 통합 전에 수집 API(T05~T07), 위키 화면(T11·T12), `search_rag` DB Mock이 하루 안에 병합돼야 한다는 점입니다 [가정]. Mock은 Dreaming 실경로의 게이트이기도 합니다 [확인].
  - 병합이 늦으면 `loaddata demo` 원문으로 통합 리허설을 합니다 (→ 6절(6.3)).

### 1.7 과제 요소 대응표

이 표의 이름을 2~6절과 부록 A가 그대로 씁니다.

| 과제 요소 | wikify에서 무엇인가 | 작업 | 저장 | 화면 | 상태(12/10) |
| --- | --- | --- | --- | --- | --- |
| 외부 데이터 반복 수집 | Notion 증분 수집(`last_edited`, T19)과 관심 토픽 자동 수집 DAG(매일 KST 02:00, T22·T23). 채널은 `rss`·`arxiv`를 쓰고, `news`는 팀 결정 전까지 미지원으로 둔다 [미확인] (→ 6절(DR19)) | 수집 Job(`collect`), 토픽 수집 DAG(`topic_collect`)·토픽 Job(`topic`) | `topic`, `source_document`, `source_version`, `source_chunk` | S02, S08 | 토픽 DAG 래퍼만 있음(PR #14). 수집 로직은 미구현이고, Notion 증분 수집을 부르는 DAG·엔드포인트도 아직 없음 [확인] |
| 실시간 가공 | 사용자가 요청하면 컴파일한다(`202` + `job_id` 폴링). 직접 편집 저장, 제안 수락, 롤백은 즉시 새 버전을 만들고, 커밋 직후 ES를 재색인한다. 재색인이 실패해도 저장은 유지한다 (→ 6절(DR9)) | 컴파일 Job(`compile`), 재색인(`reindex_wiki_page`) | `job`, `wiki_version`, `wiki_citation`, ES `wiki_sections` | S02 진행 상태, S03, S05, S06 | API는 PR #10~#13에 있음. 재색인 본체는 미구현이라 경고 로그만 남음 [확인] |
| 정기 집계 | 야간 Dreaming(매일 KST 03:00)의 `job.result_summary`를 모닝 브리핑으로 보여 준다(읽은 원문 수, 자동 보강 수, 제안 수) | Dreaming DAG(`wiki_dreaming`), Dreaming Job(`dreaming`) | `job.result_summary` | S04 | PR #12·#13 [확인] |
| 서비스 원본 저장 | PostgreSQL 16의 13개 테이블 | 모든 작업 | 13개 테이블 | 모든 화면 | 모델과 마이그레이션은 `main`에 있고, `job.created_at`을 더하는 `wiki` 마이그레이션 0003도 PR #10 병합으로 `main`에 있음 [확인] |
| 검색 저장 | Elasticsearch `wiki_sections`. 위키 최신 버전의 H2/H3 섹션 하나가 ES 문서 하나다 | 재색인 | ES | S03 챗봇(간접) | T16 미구현 [확인] |
| 장기 보관 | HDFS는 쓰지 않는다(8GB 서버 한 대, 3인 2주). 대신 불변 이력(`source_version`·`wiki_version`에 UPDATE·DELETE 없음), DB 일일 백업(T26), Notion 이미지 로컬 영구 저장(`LOCAL_MEDIA_ROOT`)으로 보관한다 (→ 6절(DR2)). ES는 PostgreSQL에서 다시 만들 수 있는 색인이라 따로 백업하지 않는다 [가정]. `LOCAL_MEDIA_ROOT`를 백업에 넣을지는 [미확인]. arXiv는 PDF 없이 초록만 보관한다 [가정: 확인한 이용 조건에 따른 설계]. GeekNews 요약을 불변 보관해도 되는지는 [미확인] | 수집 Job, 백업(T26) | `source_version`, `wiki_version`, 백업 파일, `LOCAL_MEDIA_ROOT` | S06, S09 | 불변 가드는 있음 [확인]. 백업은 미구현 [확인] |
| 추천 | 내부 링크 자동 연결(FR-08, `[[slug\|제목]]`)과 문서 간 관계(`wiki_relation`) 저장. "연결 추천·백링크 화면"은 Could(O04) | 컴파일 Job, Dreaming Job | `wiki_version.body_md`, `wiki_relation` | S03 본문 링크 | PR #9 [확인] |
| 검색 | `search_wiki(query, top_k, mode)`(`keyword`·`vector`·`hybrid`). Dreaming과 RAG가 함께 쓴다 | RAG 질의, Dreaming Job | ES | S03 챗봇 | Mock과 ES 구현 모두 병합 전 [확인] |
| 분석 결과물·기간 분석 | 모닝 브리핑 집계, 10문항 검색 평가(`Hit@3`, 발표 비교표), 이슈 타임라인(기간 분석: 버전별 변화와 근거 원문 버전의 수집 시각) | Dreaming Job, RAG 질의(평가 때 `retrieval_mode`를 지정) | `job.result_summary`, `chat_log`(`retrieval_mode`, `latency_ms`), `wiki_version`, `wiki_citation` | S04, S09, 발표 비교표 | 타임라인 API는 PR #14. 평가(T24)는 미착수 [확인] |
| RAG | 출처 기반 챗봇(FR-19). 최고 점수가 임계값 미만이면 "현재 위키에서 근거를 찾지 못했습니다."를 반환한다 | RAG 질의 | `chat_log` | S03 우측 | T17 미구현. 임계값은 아직 정하지 않음 [미확인] |
| Agent | Dreaming. 아직 처리하지 않은 원문 버전(위키에 인용되지 않았고, 그 원문으로 만든 제안도 없고, 성공한 Dreaming 처리 목록에도 없는 것)마다 `search_wiki`로 후보 문서 3개를 찾는다. LLM이 `add`·`replace`·`delete`를 내면 코드가 정책대로 자동 반영과 Proposal로 나눈다 (→ 6절(DR12)). 에이전트형 야간 배치이며, 도구를 스스로 고르는 범용 에이전트는 아니다 | Dreaming Job | `wiki_version`, `proposal` | S04, S05 | PR #12. DB 검색(`feat/T21-mvp1-demo`)으로 실제 경로가 동작한다 [확인: `backend/wiki/tests/test_demo_path.py`] |

## 2~6절 요약

| 절 | 요약 | 상세 |
| --- | --- | --- |
| **2. 기능과 화면** (F1202) | FR-01~20을 MoSCoW로 나눔(Must = P0 13건). Must 기능마다 사용자 스토리와 화면에서 확인할 수 있는 수용 조건(데이터 반영 시점 포함), 비기능 요구사항(최신성·신뢰성·보안·확장성·성능), 사용자 흐름, 화면 S01~S09의 표시 값과 출처, 로딩·결과 없음·오류 안내 | [docs/proposal/02-features-and-screens.md](docs/proposal/02-features-and-screens.md) |
| **3. 데이터 설계** (F1203) | 데이터 소스 D1~D8과 샘플 확인 결과(arXiv API 가능, GeekNews·arXiv RSS 조건부 가능, Google News RSS·네이버 뉴스 API 불가, Notion은 공식 문서만 확인), 원본 데이터의 식별자·시각·중복 기준, PostgreSQL 12 테이블 ERD, 가공 데이터, ES `wiki_sections` 색인, HDFS 대신 쓰는 장기 보관, 누락·실패 처리 | [docs/proposal/03-data-design.md](docs/proposal/03-data-design.md) |
| **4. 데이터 처리와 서비스 구성** (F1204) | 실시간(요청 시 Job, 저장 직후 재색인)과 정기(KST 02:00 토픽 수집, 03:00 Dreaming) 처리, 저장소 역할, 화면 결과마다 입력→처리→주기→저장→실패 처리를 적은 가공 데이터 계보, 실패·재처리 기준, 데이터 양과 하루 AI 호출 수 추정, 단계별 대조 방법, 서비스 구성도 | [docs/proposal/04-processing-and-architecture.md](docs/proposal/04-processing-and-architecture.md) |
| **5. API 명세** (F1205) | REST 공통 규칙, 상태 코드와 에러 코드, 25개 API의 요청·응답·조회 데이터·최신성·결과 없음·오류, 화면별 호출 순서, 핵심 API JSON 예시, 명세 반영이 필요한 후보 | [docs/proposal/05-api-spec.md](docs/proposal/05-api-spec.md) |
| **6. 구현 계획과 결정 기록** (F1206) | 일정(12/7~12/20, 통합 12/11·12/16·12/18), WBS 선행관계에 따른 작업 순서, 첫 작업(데이터 한 건이 수집부터 화면까지 같은 ID로 이어지는 흐름), 데이터가 쌓이는 시간과 초기 적재, 인증키·AI API 한도 확인 시점, 기능별 담당과 완료 기준, 진행 현황, 결정 기록(DR 번호), 위험과 Plan B | [docs/proposal/06-plan-and-decisions.md](docs/proposal/06-plan-and-decisions.md) |
| **부록 A. 화면 와이어프레임** (F1207, 선택) | S02·S03(+S04)·S05·S06·S09의 영역별 표시 항목과 값의 출처(원본·추천·검색·집계·AI), 결과 없음·오류 상태 화면 | [docs/proposal/A-wireframes.md](docs/proposal/A-wireframes.md) |

## 팀이 정해야 할 결정 (우선순위 순)

각 항목은 "결정할 것 — 담당 — 영향"입니다. 정한 뒤에는 6절(6.8) 결정 기록과 해당 절, `docs/`의 명세를 함께 고칩니다.

1. 12/11 1차 통합 게이트: `search_wiki` DB Mock을 언제 병합할지, 수집(T05~T07)·위키 화면(T11·T12)이 늦으면 `loaddata demo` 원문으로 같은 ID 흐름을 대신 리허설할지 — 3인(Mock은 김혜현) — Dreaming 실경로(원문마다 실패), 챗봇, 1절(1.5) 4~6·9행 시연, 6.3 통과 조건
2. `AGENTS.md` 규칙 수정: §7.3을 문서 단위 부분 성공(DR5) 문구로 고칠지, §6.1 재색인 시점에 롤백·재컴파일을 넣고 `contracts.py` docstring을 맞출지 — 3인 합의(docstring은 김혜현) — PR #9 병합 여부와 그 위 스택(#10~#14), 2.2 M4 수용 조건, 합의가 안 되면 `if not passed` 한 줄 되돌림
3. AI API 호출 한도와 운영 키 관리(첫 호출·녹화·기본 모델·키 분리는 12/10에 정함: PR #22·#23) — 3인 — 3분 시연 시간, 비상 시연 경로, 하루 호출·비용 추정(4.5)
4. FR-10(출처 팝오버)·FR-13(모닝 브리핑) 등급을 P1으로 두고 컷라인에서만 Must처럼 다룰지, P0로 올릴지(DR22) — 3인 — 2.1 MoSCoW, 6.6 등급, 지연 시 미루는 순서, `docs/SPEC.md` §1
5. 시연 데이터 준비: fixture 전체 적재로 시작할지, 프리셋만 넣고 빈 위키에서 컴파일할지. 원문 03~05를 텍스트로 넣을지 `manifest.json`의 example.com URL을 실제 원문으로 바꿀지 — 홍석진(시드)·최수빈(T04 검수) — 1절(1.5) 2·4행 기대값, 부록 A.1의 `source_type`
6. `news` 채널을 빼고 FR-04를 `rss`(GeekNews)+`arxiv`로 운영할지(DR19, Plan B와 별개인 범위 변경), GeekNews 재사용 허락, `topic_collect` 6시간 간격 여부, RSS 피드 URL 저장 위치 — 3인(최수빈 주관, DAG 주기는 홍석진) — S08 선택지, `topic.channel`·`api_examples.json`, 1.3 문제 정의 문장, T22 범위, GeekNews 약 2/3 누락
7. Notion 수집 계약: 증분 수집(T19)을 실행하는 주체(DAG·내부 엔드포인트)와 토큰 저장 위치, `last_edited_time` 저장 키, Notion `external_id` 하이픈 규칙과 `pdf`·`text`의 `external_id`, `content_hash` 정규화 순서 — 최수빈 — FR-02 체크포인트 #4, `docs/DB_SPEC.md` 선행 수정, 중복 판정과 시드 해시 불일치
8. 김혜현 파트 계약: 에디터를 마크다운 소스 모드로 저장할지(DR3), RAG 임계값의 값·환경변수와 `retrieval_mode` 기본값, 10문항 Hit@3 판정 방법·기록 위치 — 김혜현 — `[n]` 마커·`[[slug]]` 보존(M6), FR-19 근거 부족 응답, FR-20 비교표
9. API 명세 후보 일괄(5.7): 청크 API `version_collected_at` 추가 제안 검토(최수빈 T07 구현·김혜현 팝오버, 이 PR에서 계약 예시에 추가), 503 장애 응답은 PR #21로 정함(챗봇 24번에 같은 클래스 적용은 김혜현), 기본 오류 문구 한국어화(`LANGUAGE_CODE`), 제안 수락 409 문구, 대화형 스키마 200/202, 버려진 Job 폴링 상한, 토픽 중복·`result_summary` 형식 — 홍석진(`config/`·`wiki/`)·최수빈·김혜현, 예시는 공동 — 2.7 화면 문구, S03·S05·S09 날짜, 12/16 통합
10. 운영 준비: DB 백업 주기·보관 기간과 `LOCAL_MEDIA_ROOT` 포함 여부, 동결 뒤 서버 DAG 계속 운영과 시연 토픽 키워드, 운영 compose의 Nori ES 이미지와 8GB 메모리 실측(T20) — 3인(T20은 최수빈) — IT08·IT09, 타임라인·브리핑 누적 데이터

---

## 부록 B. 개발 안내

### 주요 기능 흐름 (6단계)
1. **진입**: Google OAuth 로그인 (Plan B: 데모 계정)
2. **수집**: Notion API · 단건 URL/PDF/텍스트 입력 · 관심 토픽 자동 수집(뉴스·RSS·arXiv) → 불변 원문(`SourceVersion`) 적재
3. **스키마 & 컴파일**: 프리셋 3종 / LLM 대화형 스키마 기반 위키 컴파일 + 출처 코드 검증 + `job_id` 폴링
4. **위키 워크스페이스**: 3단 UI(목록 · 마크다운 뷰어/에디터 · 출처 스니펫/챗봇), `user_edited` 보호
5. **Dreaming & 검수**: 야간 증분 대조(보강 자동 반영 vs 충돌/보호 구간 Proposal), 모닝 브리핑, Diff/롤백, 이슈 변천사 타임라인
6. **RAG 챗봇**: Elasticsearch(Nori + `dense_vector`) 하이브리드 검색 기반 출처 답변 및 10문항 검색 비교 평가

---

### 기술 스택
- **Frontend**: Vue 3, Vite, Pinia, Vue Router
- **Backend**: Python 3.11~3.14, Django, Django REST Framework
- **Database (SoT)**: PostgreSQL 16
- **Search / Vector**: Elasticsearch 8 (단일 노드, Nori + `dense_vector`, JVM 1~2GB)
- **Batch / Scheduler**: Apache Airflow (`LocalExecutor`)
- **Infra**: Docker Compose, Nginx (단일 8GB RAM 서버 기준)

---

### 팀원별 사용 폴더 & 소유권

병렬 개발 시 충돌을 막기 위해 **각 담당자는 본인 소유 폴더만 수정**하는 것을 원칙으로 합니다. 공용 폴더 수정이 필요할 때는 팀 합의 후 반영합니다.

| 담당자 | 역할 | 주 사용 폴더 (소유권) | 세부 작업 내용 |
| --- | --- | --- | --- |
| **최수빈 (팀원 1)** | 문서 수집 · 인프라 · 인증 | `backend/collector/`<br>`infra/` | - `backend/collector/auth/`: Google OAuth 로그인 · Bearer 토큰 · 허용 이메일 (Plan B: 데모 계정)<br>- `backend/collector/ingest/`: Notion API · 단건 URL/PDF 수집 · 중복 차단<br>- `backend/collector/topic/`: 관심 토픽 자율 수집(뉴스·RSS·arXiv) · LLM 필터<br>- `backend/collector/models.py`: `Topic`, `SourceDocument`, `SourceVersion`, `SourceChunk`<br>- `backend/collector/views.py`: 원문 목록 · 스냅샷 조회 API<br>- `infra/`: Docker Compose(로컬/8GB 운영), Nginx HTTPS, DB 백업 |
| **홍석진 (팀원 2)** | 핵심 백엔드 · 컴파일 · Dreaming | `backend/wiki/`<br>`backend/dags/`<br>`backend/seeds/`<br>`backend/config/` | - `backend/wiki/models.py`: `WikiSchema`, `WikiPage`, `WikiVersion`, `WikiCitation`, `WikiRelation`, `Proposal`, `Job` (Day 1 12개 모델 통합 마이그레이션 담당)<br>- `backend/wiki/schema/`: 프리셋 3종 · LLM 대화형 스키마<br>- `backend/wiki/compiler/`: 스키마 기반 LLM 컴파일 · 내부 링크<br>- `backend/wiki/validator/`: 출처 코드 검증 · `job_id` 폴링<br>- `backend/wiki/review/`: Proposal 수락/거절, Diff/롤백, 브리핑, 타임라인 API<br>- `backend/wiki/views.py`: 위키 CRUD · 직접 편집(`user_edited`) 보호<br>- `backend/dags/`: Dreaming · 토픽 수집 Airflow DAG (내부 HTTP 엔드포인트 호출 래퍼)<br>- `backend/seeds/`: 가상 원문·위키 시드 5건, 프리셋 스키마 3종<br>- `backend/config/`: Django `settings.py` · `urls.py` 머지 전담 |
| **김혜현 (팀원 3)** | 프론트엔드 · ES · RAG 챗봇 | `frontend/`<br>`backend/search_rag/` | - `frontend/src/views/`: 3단 위키 워크스페이스(`WikiWorkspace.vue`), 타임라인(`Timeline.vue`)<br>- `frontend/src/components/`: 에디터, 출처 팝오버, 브리핑, Diff, Proposal, 챗봇 패널<br>- `frontend/src/mocks/`, `src/api/`: Day 1 예시 JSON Mock 및 API 연동<br>- `backend/search_rag/contracts.py`: `search_wiki`, `reindex_wiki_page` 공용 계약<br>- `backend/search_rag/models.py`: `ChatLog`<br>- `backend/search_rag/es_client.py`: ES Nori + `dense_vector` 섹션 색인/검색<br>- `backend/search_rag/chatbot.py`: 출처 기반 RAG 챗봇 API · 10문항 평가 |
| **공동** | 계약 · 프로젝트 공용 설정 | `AGENTS.md`(`CLAUDE.md`), `README.md`<br>`docs/` (`docs/contracts/`)<br>`.env.example`, `.github/`<br>`backend/requirements.txt` | - Day 1 계약(API 예시 JSON, ES 매핑, 함수 시그니처)<br>- 기술·DB·요구사항 명세, 일정, 팀 컨벤션 문서 |

---

### Monorepo 폴더 구조

```text
wikify/
├── AGENTS.md                   # [공동] AI 에이전트 · 팀 병렬 개발 규칙 (필독)
├── CLAUDE.md                   # AGENTS.md symlink (Claude Code용)
├── README.md                   # [공동] 프로젝트 안내 및 폴더 소유권
├── .env.example                # [공동] 환경변수 템플릿
├── orca.yaml                   # [공동] Orca 워크스페이스 설정 스크립트 · 공용 명령
├── .githooks/                  # [공동] 브랜치 · 커밋 명명 규칙 검사 훅
├── docs/
│   ├── proposal/               # [공동] 서비스 기획서 2~6절·부록 A (README 1절과 한 묶음)
│   ├── PLAN.md                 # [공동] 마일스톤 · 역할별 MVP 계획 · 통합 체크포인트 · Plan B
│   ├── WBS.md                  # [공동] T01~T28 · O01~O05 작업 목록 및 완료 기준
│   ├── SPEC.md                 # [공동] 요구사항 · 기능 · 테스트 + 아키텍처 · REST API · LLM 출력 · Dreaming 정책
│   ├── DB_SPEC.md              # [공동] PostgreSQL 13개 테이블 스키마 명세
│   ├── CONVENTIONS.md          # [공동] Git, 코드 스타일, API, DB 컨벤션
│   └── contracts/              # [공동] Day 1 계약 (API 예시 JSON, ES 매핑 JSON 등)
├── backend/
│   ├── config/                 # [홍석진] Django 프로젝트 공용 설정 (settings · urls 머지 전담)
│   ├── collector/              # [최수빈] 원문 모델, 인증(auth), Notion/URL 수집(ingest), 토픽(topic)
│   ├── wiki/                   # [홍석진] 위키·Job 모델, 스키마, 컴파일, 출처검증, 검수/타임라인
│   ├── dags/                   # [홍석진] Airflow DAG (내부 HTTP 엔드포인트만 호출하는 얇은 래퍼)
│   ├── search_rag/             # [김혜현] ES 색인, search_wiki/reindex_wiki_page, RAG 챗봇
│   └── seeds/                  # [홍석진] 가상 원문·위키 시드 5건 & 프리셋 스키마 3종
├── frontend/                   # [김혜현] Vue 3 3단 워크스페이스 · 검수 · 타임라인 · 챗봇 UI
└── infra/                      # [최수빈 / 공동] Docker Compose(로컬/운영), Nginx, 백업 스크립트
```

---

### Orca로 작업하기

팀원 모두 Orca로 작업합니다. 아래 두 설정은 저장소 파일로 공유되지 않으므로 각자 한 번씩 맞춥니다.

1. Orca 설정 → Git에서 두 항목을 바꿉니다.
   - **브랜치 접두사**: `접두사 없음` (기본값은 Git 사용자 이름을 붙여 `<type>/<WBS-ID>-<slug>` 형식을 깨뜨립니다)
   - **브랜치 및 워크트리 자동 이름 바꾸기**: 끔
2. 이 저장소를 Orca에 추가하고 워크스페이스를 만듭니다. 이름은 브랜치 이름에서 `/`를 `-`로 바꿔 짓습니다.
   ```bash
   orca worktree create --name feat-T05-notion-ingest --branch feat/T05-notion-ingest
   ```
3. 처음 만들 때 Orca가 `orca.yaml` 실행을 승인할지 묻습니다. 승인하면 아래가 자동으로 실행됩니다.
   - 명명 규칙 훅 켜기 (`git config core.hooksPath .githooks`)
   - `.env` 준비 (기본 체크아웃의 `.env`를 복사, 없으면 `.env.example`에서 생성)
   - `backend/.venv` 생성과 `backend/requirements.txt` 설치 (Python 3.11~3.14 필요. `python3`가 범위 밖이면 설치된 `python3.11`~`python3.14`를 찾아 씁니다)
   - `frontend/` 의존성 설치
4. `orca.yaml`의 공용 명령(`infra up`, `infra down`, `lint`, `test`, `frontend dev`)으로 같은 방식으로 실행합니다.

Orca 워크스페이스 밖(기본 체크아웃)에서 커밋한다면 훅을 직접 켭니다: `git config core.hooksPath .githooks`

---

### 초기 설정 가이드 (로컬)

1. 환경변수 파일 생성
   ```bash
   cp .env.example .env
   ```
2. 컨벤션 및 병렬 개발 계약 확인
   - [AGENTS.md](./AGENTS.md)
   - [docs/SPEC.md](./docs/SPEC.md) · [docs/DB_SPEC.md](./docs/DB_SPEC.md) · [docs/PLAN.md](./docs/PLAN.md)
   - [docs/CONVENTIONS.md](./docs/CONVENTIONS.md)
3. Docker Compose 로컬 인프라 실행 (골격 구성 후 서비스별 구현 진행)
   ```bash
   docker compose -f infra/docker-compose.yml up -d
   ```
