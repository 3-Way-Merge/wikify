# 6. 구현 계획과 결정 기록 (F1206)
> 서비스 기획서의 한 절이다. 전체 목차와 표기 범례는 저장소 최상위 README.md에 있다.

표기는 README 범례를 따른다. 기준일은 2026-12-10(KST)이다.

- **근거**: `docs/PLAN.md`, `docs/WBS.md`, `docs/SPEC.md`, git 이력, PR #1~#14. 팀원 2(홍석진)의 결정은 PR #9~#14의 설명·댓글과 `docs/`에 근거한다.
- **일정 원칙**: 날짜에 묶는 것은 팀 통합 체크 3회(12/11·12/16·12/18)뿐이다. 개별 작업은 WBS 날짜를 기다리지 않고, 선행작업이 `main`에 병합되면 바로 시작한다. 다른 파트가 아직 만들지 않은 기능은 계약에 맞춘 Mock으로 대신한다(→ DR17).
- **번호**: 결정은 3절의 데이터 소스 ID(D1~D8)와 헷갈리지 않게 `DR`(Decision Record) 번호로 쓴다. 아직 정하지 않은 일은 6.10에 모았다.

## 6.1 일정 파악 결과

| 기간 | 단계 | 마감·체크포인트 | 그 전에 `main`에 있어야 하는 작업 | 상태 (12/10) |
| --- | --- | --- | --- | --- |
| 12/7 (Day 1) | 계약 잠금 | 모델·API 예시 JSON·시드 5건·`contracts.py` 시그니처 커밋 | T01·T02·T03 | 완료(PR #1~#4) [확인] |
| 12/8~12/9 | MVP 1 기반 | 공용 백엔드를 먼저 병합 | T28(12/8, PR #6), T08(12/8~9, PR #7·#8) | 완료 [확인] |
| 12/8~12/11 | MVP 1 코어 | **12/11 저녁 1차 통합 (T13)** | T07·T10·T11·T12 + `search_rag` DB Mock | T10은 PR #10으로 병합됐고, 나머지는 미병합 [확인] |
| 12/12~12/16 | MVP 2 Dreaming·RAG | 12/13 OAuth Plan B 판단일, **12/16 저녁 2차 통합 (T21)** | T14~T20. Dreaming 실경로는 12/11 게이트의 `search_wiki` DB Mock이 있어야 돈다 | T15·T18은 PR #11~#13으로 병합 [확인] |
| 12/16~12/18 | MVP 3 자율수집·배포 | 12/16 토픽 채널 Plan B 판단일, **12/18 저녁 기능 동결 (T25)**, 산출물·백업 (T26) | T22·T23·T24 | T23은 PR #14로 병합 [확인] |
| 12/19~12/20 | 안정화 | 결함 수정, 8GB 메모리 점검, 3분 데모 리허설 (T27) | T26 | — |
| 12/21 | 발표 | 인계 | T27 | — |

- 1차 통합까지 남은 시간은 하루다 [확인]. 12/11에 막힐 수 있는 지점은 6.3과 6.9에 정리했다.
- 통합 체크를 통과한 날에는 태그와 DB 백업을 남긴다 [확인: `docs/CONVENTIONS.md` §1]. 이 백업을 10문항 평가의 고정 스냅샷으로 쓴다 [가정].

## 6.2 작업 순서 (WBS 선행관계)

화살표는 `docs/WBS.md`의 선행작업이다. 작업을 시작하기 전에 `main`에 병합되어 있어야 하는 작업이라는 뜻이다 [확인]. 웹 화면(T11·T12)은 Day 1부터 예시 JSON으로 병행하고, 실제 데이터는 통합 작업에서 연결한다.

```mermaid
flowchart TB
  subgraph D0["Day 1 기반 (12/7~8)"]
    T01["T01 범위·규칙"] --> T02["T02 계약 잠금"]
    T02 --> T03["T03 Docker Compose"]
    T02 --> T28["T28 Job·인증 우회·에러 형식"]
  end
  subgraph L1["① 수집·저장 (최수빈)"]
    T04["T04 시드 검수·Notion 접근"] --> T05["T05 Notion·URL·PDF 수집"] --> T06["T06 불변 버전·content_hash"] --> T07["T07 원문·스니펫 API"]
    T14["T14 Google OAuth"] --> T19["T19 Notion 증분·이미지"] --> T22["T22 토픽 자동 수집"]
  end
  subgraph L2["② 가공 (홍석진)"]
    T08["T08 프리셋 스키마"] --> T09["T09 컴파일·출처 검증"] --> T10["T10 위키 API·409"]
    T18["T18 제안·롤백·브리핑·대화형 스키마"]
  end
  subgraph L3["③ 추천·검색·배치"]
    T15["T15 Dreaming DAG (홍석진)"]
    T16["T16 ES 색인·search_wiki (김혜현)"]
    T23["T23 타임라인·토픽 DAG (홍석진)"]
  end
  subgraph L4["④ AI·웹 (김혜현)"]
    T11["T11 3단 위키·팝오버"]
    T12["T12 입력·Job 진행률"]
    T17["T17 RAG 챗봇·검수 UI"]
    T24["T24 토픽·타임라인 UI·10문항 평가"]
  end
  subgraph G["통합 게이트 (공동)"]
    T13{{"T13 1차 통합 12/11"}}
    T20["T20 8GB 시험 배포"]
    T21{{"T21 2차 통합 12/16"}}
    T25{{"T25 기능 동결 12/18"}}
    T26["T26 산출물·백업"] --> T27["T27 안정화·인계"]
  end
  MOCK["search_rag DB Mock (Day 1)"]
  T01 --> T04
  T02 --> T08 & T11
  T28 --> T05 & T09
  T04 --> T09
  T06 --> T10
  T03 --> T12 & T15 & T16
  T07 & T10 & T11 & T12 & MOCK --> T13
  T13 --> T14 & T15 & T20
  T15 --> T18 --> T23
  T10 & T11 --> T16 --> T17
  T12 --> T17
  T17 & T18 & T19 & T20 --> T21
  T17 --> T24
  T21 & T22 & T23 & T24 --> T25 --> T26
```

| 체인 | 경로 | 일정에 주는 영향 |
| --- | --- | --- |
| 데이터 공급 (최수빈) | T04→T05→T06→T07 → T13 → T14→T19→T22 → T25 | 실제 원문이 들어와야 컴파일·Dreaming·타임라인이 실데이터로 돈다. T22가 늦어지는 만큼 토픽 수집이 쌓이는 날이 줄어든다(→ 6.4) [확인] |
| 가공 (홍석진) | T28→T09→T10 → T13 → T15→T18→T23 → T25 | T09~T23을 12/10에 앞당겨 PR #9~#14로 올렸고, 같은 날 리뷰를 거쳐 순서대로 병합했다 [확인] |
| 검색·AI·웹 (김혜현) | MOCK → T13, T11·T12 → T13, T10·T11 → T16 → T17 → T24 → T21·T25 | `search_wiki` DB Mock이 있어야 Dreaming이 실경로로 돈다 [확인: PR #12]. ES(T16)가 끝나야 FR-14의 "ES 검색 결과 즉시 갱신", FR-19 RAG, 10문항 평가를 확인할 수 있다 [확인] |

## 6.3 첫 작업: 데이터 한 건을 수집부터 화면까지 (12/11 1차 통합)

12/11에는 기능을 넓히지 않고 원문 한 건을 같은 ID로 화면까지 이어 붙인다. 통과 조건은 하나다. 같은 `source_chunk_id`가 컴파일 결과, `wiki_citation`, 상세 응답, 스니펫 API, `[1]` 팝오버에 그대로 나와야 한다.

```mermaid
flowchart LR
  A["S02 원문 입력<br/>POST /api/sources/upload/<br/>collect Job"] --> B["source_document<br/>source_version<br/>source_chunk"]
  B --> C["S02 컴파일 시작<br/>POST /api/wiki/compile/<br/>compile Job · GET /api/jobs/{job_id}/"]
  C --> D["wiki_page · wiki_version<br/>sentences_json s1<br/>wiki_citation"]
  D --> E["GET /api/wiki/pages/{page_id}/<br/>sentences[].citations"]
  E --> F["S03 본문 [1] 클릭<br/>GET /api/chunks/{chunk_id}/"]
  F --> G["S03 출처 팝오버<br/>발췌 2~3줄 + original_url"]
```

| 단계 | 시드 기준 ID (demo fixture) | 담당·작업 | 상태 (12/10) |
| --- | --- | --- | --- |
| 원문 | `source_document` `00000002-…-000000000001` "RAG 스터디 노트" → `source_version` `00000003-…-000000000001` | 최수빈 T05·T06 | 미병합. 대신 `loaddata demo`로 적재 [확인] |
| 청크 | `source_chunk` `00000004-0000-4000-8000-000001000002` (원문 1번의 두 번째 문단) | 최수빈 T06 | fixture에 있음 [확인] |
| 인용 | `wiki_citation` `00000008-…-000000000001` = `rag` v1의 `s1` → 위 청크 | 홍석진 T09·T10 | fixture에 있음. 컴파일·상세 API는 PR #9·#10으로 병합 [확인] |
| 화면 | `rag` 본문 `[1]` → `s1` → `GET /api/chunks/00000004-0000-4000-8000-000001000002/` | 최수빈 T07(API), 김혜현 T11(팝오버) | 미병합 [확인] |
| 편집 | `PUT /api/wiki/pages/{page_id}/`로 v2가 생기고 `user_edited=true`가 된다. 이전 `base_version_no`로 다시 저장하면 `409` | 홍석진 T10, 김혜현 T11 | API는 PR #10 [확인] |

- 앞부분은 테스트가 같은 순서로 재현한다 [확인: PR #10, `backend/wiki/tests/test_wiki_api.py`].
  - `loaddata demo` → 컴파일 `202`, 같은 입력이면 같은 Job
  - 실제 스레드에서 돈 Job을 `GET /api/jobs/{job_id}/`로 폴링해 `succeeded`
  - 목록·상세 키가 `api_examples.json`과 같음
  - 오래된 `base_version_no`로 PUT하면 `409`(재색인 0회)
- 재색인은 `contracts.py`가 `NotImplementedError`라 경고 로그만 남는다 [확인: PR #10]. 팝오버 구간(T07·T11)은 코드가 없어 확인하지 못했다 [확인].
- 실제 수집이 12/11까지 병합되지 않으면 demo fixture 원문으로 같은 경로를 시연하고, 실제 수집 경로는 다음 날로 미룬다 [가정: 팀 확인 필요, → 6.10].
- 12/11에 시간이 모자라면 FR-08 내부 링크 이동 확인을 가장 먼저 미룬다 [가정]. FR-08은 FR 20개 중 유일한 P2이고 [확인: `docs/SPEC.md` §1], 백엔드 링크 연결은 PR #9에 이미 있다 [확인: `backend/wiki/compiler/links.py`]. 컴파일·출처 검증·목록·상세·PUT과 `[1]` 팝오버(→ DR22)는 미루지 않는다.

## 6.4 데이터가 쌓이는 시간과 초기 적재

정기 집계와 기간 추이는 수집을 시작하고 밤이 지나야 보인다. 그래서 시드로 최소 화면을 먼저 보장하고, 실데이터는 서버에서 따로 쌓는다.

| 결과물 (만드는 작업) | 처음 보이는 시점 | 필요한 누적 | 초기 적재 | 일정에 반영한 내용 |
| --- | --- | --- | --- | --- |
| 정기 집계: S04 모닝 브리핑 (`wiki_dreaming` DAG, 매일 KST 03:00) | 새 원문이 1건 이상 들어온 뒤 Dreaming이 한 번 돌았을 때 | Dreaming 성공 1회. 이력이 없으면 빈 상태를 `200`으로 돌려준다(DR15) [확인] | 시드 원문 03·04·05를 텍스트로 입력하고 `wiki_dreaming`을 손으로 실행한다 [가정]. manifest의 03~05는 example.com 가상 `url`이라 URL로는 수집되지 않는다 [확인: `backend/seeds/manifest.json`]. 테스트도 세 원문을 `source_type=text`로 넣는다 [확인: `backend/wiki/tests/test_dreaming.py`] | 선행: `search_wiki` DB Mock 병합. Dreaming이 후보 검색에 쓰는데 지금은 `NotImplementedError`다 [확인]. 12/16 2차 통합 시나리오. 실제 야간 실행은 T19·T20 이후 첫 밤인 12/16 새벽부터 [가정] |
| 기간 분석: S09 이슈 타임라인 (`GET …/versions/`의 `sources`) | 한 문서에 날짜가 다른 원문으로 버전이 2개 이상 생겼을 때 | 버전 2개 이상 | `hybrid-search`는 v1(원문 02, fixture 수집 시각 2026-12-07T09:00Z)에서 Dreaming v2(원문 03)로, `chunking`은 v1에서 제안을 수락하면 v2(원문 04)로 이어진다 [확인: fixture, `test_dreaming.py`] | 시드만으로 두 시점은 보장된다. 그 이상의 기간 추이는 토픽 수집이 쌓인 만큼만 보인다 |
| 외부 데이터 반복 수집: 토픽 원문 (`topic_collect` DAG, 매일 KST 02:00) | 토픽(S08)을 등록한 다음 날 02:00, 또는 DAG 수동 실행 | 실행 1회에 하루치. T22가 12/17에 병합되면 발표 전 KST 02:00 실행은 12/18~12/21 최대 4회다 [가정: 4절(4.5)의 수집 4일과 같은 가정] | 시드 03을 `topic_auto`로 넣어 Dreaming 연결을 검증하는 테스트가 있다 [확인: `test_dreaming.py`] | T22가 병합되면 바로 T20 시험 서버에 토픽을 등록하고 두 DAG를 켠다. DAG는 일시정지 상태로 생성된다 [확인: `infra/docker-compose.yml`]. 12/18 동결은 코드 동결이므로 동결 뒤에도 수집은 계속 돌린다 [가정: 팀 합의 필요, → 6.10] |
| 외부 데이터 반복 수집: Notion 증분 (T19, `last_edited`) | 같은 페이지를 수정한 뒤 두 번째 수집 | 수집 2회 | 시연용 Notion 페이지를 미리 한 번 수집해 둔다 [가정] | T19(12/15) 이후 시연 전에 수정본으로 v2를 만드는 리허설을 한다 |
| 분석 결과물: 10문항 검색 평가 (발표 산출물) | ES 색인(T16) 이후 | 시드 위키 5건과 Dreaming 결과의 같은 스냅샷 | `loaddata demo`는 버전 쓰기 경로를 거치지 않아 재색인이 일어나지 않는다 [확인: 재색인은 `backend/wiki/versions.py`만 부름]. 그래서 전체 재색인이 필요한데 절차(명령)는 정하지 않았다 [미확인, → 6.10] | T24(12/16~17) 전에 스냅샷을 고정하고 통합일 백업을 기준으로 측정한다 |
| RAG: 챗봇 (RAG 질의) | ES 색인 이후 바로 | 시드 위키 5건 = H2/H3 섹션 14개 [확인: 시드 본문 집계] | 위와 같은 전체 재색인 | 12/16 2차 통합 |

## 6.5 외부 조건: 인증키·AI API 한도 확인 시점

| 조건 | 환경변수 (`.env.example`) | 필요한 작업·시점 | 늦어도 | 현재 상태 | 막히면 |
| --- | --- | --- | --- | --- | --- |
| Notion Integration Token | `NOTION_API_TOKEN`, DB 저장용 `FERNET_KEY` | T04·T05 (12/8~9) | 12/11 1차 통합 | 발급·접근 검증 여부를 확인하지 못했다 [미확인] | demo fixture와 URL·텍스트 입력(FR-03)으로 대신한다 |
| LLM API 키 | `LLM_API_KEY` 하나(공급자는 키 접두사로 정함, GMS 키는 `S16`), 모델은 `LLM_MODEL`·`LLM_LIGHT_MODEL` [확인: PR #34] | 시드 시나리오 녹화는 12/10에 끝남(PR #23) [확인] | 12/11 | 녹화용 실제 호출 4회(입력 15,990·출력 19,912토큰, 약 $0.23) 말고는 `USE_MOCK_LLM=true`로 개발 중이다 [확인] | 기계적 Mock으로 수집·컴파일·편집 경로를 시연한다. 기계적 Mock은 Dreaming에서 `add`만 내서 충돌 제안(1절(1.5) 5·6행)을 만들지 못한다. 그 장면은 녹화 재생으로 보이며, 녹화는 컴파일 녹화로 만든 위키와 동작하는 `search_wiki`(Mock 또는 ES)가 있어야 재생된다(→ DR8) |
| 임베딩 키 | `LLM_API_KEY`와 같은 키(GMS·Gemini·OpenAI 키면 임베딩, Anthropic 키면 임베딩 없음), `EMBEDDING_MODEL`, `EMBEDDING_DIM=768` [확인: PR #34] | T16 (12/11~14) | 12/14 | 키 발급과 실호출은 [미확인] | 임베딩을 만들 수 없으면 `search_rag`가 keyword(Nori) 검색으로 내려간다 [확인: `docs/SPEC.md` §5] |
| Google OAuth 클라이언트 | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` | T14 (12/14). 운영 redirect URI에는 T20의 HTTPS 도메인이 필요하다 | 12/13 (Plan B 판단일) | [미확인] | 사전 발급한 데모 계정(`docs/PLAN.md` §4) |
| 뉴스 API 키 | 변수가 아직 없다 [확인] | T22 (12/16~17) | 12/16 (Plan B 판단일) | 후보 두 곳(Google News RSS·네이버 검색 API)이 이용 조건 때문에 불가로 판정됐다 [확인: 3절(3.1·3.2)]. 공급자는 정하지 않았다 [미확인] | arXiv API·GeekNews 피드는 키 없이 받았다 [확인: 3절(3.2)]. `rss`+`arxiv`로 운영하는 안을 팀이 정한다(→ DR19) |
| AI API 호출 한도 (분당 요청·토큰 한도, 사용 등급) | — | 첫 실호출 전에 공급자 콘솔에서 확인 | 12/11 | [미확인] | 토픽 필터는 경량 모델로, 평가는 고정 스냅샷으로 1회만 돌린다 |
| 8GB 서버·도메인·HTTPS 인증서 | `infra/docker-compose.prod.yml` | T20 (12/14~15) | 12/15 | [미확인]. 운영 compose에는 backend·nginx가 아직 없다(T20 TODO) [확인] | 로컬 Compose로 시연한다 |

- **AI API 호출 규모**: 하루 호출 수와 건당 호출 규칙의 기준은 → 4절(4.5)이다. 시연까지의 누적은 그 하루 추정 × 실서버 가동 일수에 개발·통합·리허설 호출과 10문항 평가 1회분(→ 4절(4.5))을 더한 값이다. 단가는 공식 가격표 확인 필요 [미확인].

## 6.6 기능별 담당과 완료 기준

완료 기준은 `docs/SPEC.md` §1의 검수 기준과 `docs/WBS.md`의 완료 기준을 옮겼다. 기능별 화면·API·데이터는 → 2절(2.1), Must 기능의 화면 수용 조건은 → 2절(2.2), 화면 값의 출처는 → 2절(2.6)이 기준이다. 등급은 P0 = Must, P1 = Should, P2와 O01~O05 = Could로 매겼다.

| FR | 기능 | 등급 | 담당 (WBS) | 완료 기준 | 상태 (12/10) [확인] |
| --- | --- | --- | --- | --- | --- |
| FR-01 | Google OAuth 로그인 | Should | 최수빈 T14, UI 김혜현 T17 | 비인가 보호 API를 401로 막고 로그인 후 진입을 확인. `DEV_BYPASS_AUTH=false`면 표준 에러 형식의 401 | 401 형식(T28)은 병합, T14는 미착수 |
| FR-02 | Notion 수집 | Must | 최수빈 T04·T05·T19 | 시연 Notion 5건 수집, 이미지·링크 누락 없음. 특수 블록은 평문 폴백, 만료 이미지는 `LOCAL_MEDIA_ROOT`에 보관 | 미병합 |
| FR-03 | 단건 입력·중복 방지 | Must | 최수빈 T05·T06 | 같은 URL·해시를 다시 수집해도 중복이 생기지 않고(`409 DUPLICATE_SOURCE`), 수정본은 새 `source_version`으로 저장 | 미병합 |
| FR-04 | 관심 토픽 자동 수집 | Should | 최수빈 T22, Dreaming 연결 홍석진 T23, UI 김혜현 T24 | 토픽 등록 후 신규 기사만 골라 적재. T22가 실제로 수집한 문서가 Dreaming에 연결됨(T25) | DAG는 PR #14, 수집 로직은 미병합. 채널 범위는 DR19 |
| FR-05 | 프리셋 스키마 선택 | Must | 홍석진 T08·T09, UI 김혜현 T12 | 고른 프리셋의 목차·분류 규칙대로 위키 생성 | `GET /api/schemas/`는 병합, 컴파일 반영은 PR #9 (DR13) |
| FR-06 | 대화형 스키마 설정 | Should | 홍석진 T18, UI 김혜현 T17 | 대화 결과를 새 `wiki_schema` revision으로 저장하고 다음 컴파일에 반영 | PR #11·#13 (DR14) |
| FR-07 | 비동기 컴파일·출처 검증 | Must | 홍석진 T09·T10·T28, UI 김혜현 T12 | `202` + `job_id`, 상태는 `queued → running → succeeded \| failed`. 없는 출처 ID나 틀린 인용문은 반영하지 않고 이전 승인본 유지 | Job은 병합, 컴파일은 PR #9·#10 (DR3~DR6, DR20) |
| FR-08 | 내부 링크 자동 연결 | Could | 홍석진 T09, UI 김혜현 T11 | 본문의 `[[slug\|표시제목]]`을 클릭하면 그 slug 문서로 이동 | 백엔드는 PR #9. 링크 이동 UI는 미구현이고 12/11에 가장 먼저 미룬다(6.3) |
| FR-09 | 3단 위키 워크스페이스 | Must | 김혜현 T11, API 홍석진 T10 | 3단 레이아웃에서 문서 전환·패널 동작에 오류 없음 | 프론트는 골격만, API는 PR #10 |
| FR-10 | 출처 인라인 스니펫 | Should (DR22) | API 최수빈 T07, UI 김혜현 T11 | `source_chunk_id`로 수집 당시 발췌 2~3줄, 날짜, 원본 링크를 확인 | 미병합 |
| FR-11 | 에디터·수정 보호 | Must | 홍석진 T10, UI 김혜현 T11 | 직접 수정하면 `user_edited`가 켜지고 자동 덮어쓰기를 막는다. 오래된 `base_version_no`면 `409` | API는 PR #10 |
| FR-12 | 야간 Dreaming | Must | 홍석진 T15 | 보강은 자동으로 새 버전, 충돌·보호 구간은 `Proposal(pending)`. 시드 03은 자동 반영, 04는 제안, 05는 무시 | PR #12 (DR12). 실제 LLM 녹화(PR #23)에서는 03이 자동 보강·새 문서·제안 1건, 04가 자동 보강·제안 2건, 05가 무시로 갈렸다 [확인]. 실경로는 `search_wiki` Mock 병합 뒤 |
| FR-13 | 모닝 브리핑 | Should (DR22) | 홍석진 T18, UI 김혜현 T17 | 배치가 끝난 뒤 접속하면 갱신 수·대기 건수가 정확하게 표시됨 | PR #13 (DR15) |
| FR-14 | 제안 수락·거절 | Must | 홍석진 T15·T18, UI 김혜현 T17 | 수락하면 새 버전이 생기고 ES 검색 결과가 바로 갱신됨. 대상 문장이 바뀌었으면 `409` | PR #12·#13 (DR11). ES 반영은 T21에서 확인 |
| FR-15 | Diff·롤백 | Must | 홍석진 T18, UI 김혜현 T17 | 버전 차이를 하이라이트하고, 이전 버전 복구는 새 버전으로 만든다 | PR #11 (DR21) |
| FR-16 | 이슈 타임라인 | Should | 홍석진 T23, UI 김혜현 T24 | 이슈 위키 하나의 날짜별 변화와 근거 원문을 열람 | PR #14 (DR16) |
| FR-17 | ES 섹션 재색인 | Must | 김혜현 T16 | 위키를 갱신하면 그 섹션의 텍스트·벡터가 바로 ES에 반영됨(구버전 섹션은 삭제) | 미병합(`contracts.py`가 `NotImplementedError`). 호출부는 PR #9 (DR9) |
| FR-18 | 하이브리드 검색 | Must | 김혜현 T16 (+Day 1 DB Mock) | Dreaming과 RAG가 같은 `search_wiki`로 상위 섹션을 조회 | 미병합 |
| FR-19 | 출처 기반 RAG 챗봇 | Must | 김혜현 T17 | 출처를 클릭하면 위키 섹션으로 이동하고, 근거가 부족한 질문에는 보류 안내 | 미병합 |
| FR-20 | 검색 평가·HTTPS 배포 | Must | 공동 T20·T26, 평가 김혜현 T24 | 실서버 HTTPS에서 전체 시연 통과, 10문항 비교표 실측, DB 백업 | 예정 (12/14~) |
| O01~O05 | 인박스·공유 링크·문단 보호·백링크·pgvector | Could | WBS 담당 그대로 | WBS 완료 기준 | 보류 |

## 6.7 현재 진행 현황 (2026-12-10)

| 구분 | 내용 | 근거 |
| --- | --- | --- |
| `main` 병합 | T01~T03, T08(프리셋 3종·`GET /api/schemas/`), T28(Job·인증 우회·에러 형식), WBS 선행관계 정리(PR #5) | PR #1~#8 [확인] |
| `main` 병합 (홍석진, 12/10) | PR #9 T09 컴파일·출처 검증 → #10 T10 위키 API → #11 T18 버전·롤백·스키마 생성 → #12 T15 Dreaming·DAG → #13 T18 제안·브리핑·대화형 스키마 → #14 T23 타임라인·토픽 DAG, 이어서 #16~#21(운영 settings·시연 리셋·배치 실패 알림·녹화 재생 Mock·인계 노트·503). 그 뒤 #15(이 기획서)·#22(키 분리)·#23(실제 LLM 녹화)·#25(문서 윤문)도 병합했다. 12/10에 다중 에이전트 리뷰와 독립 리뷰(`CHANGES_REQUIRED`)의 지적을 고친 커밋을 뒤 PR로 merge 전파했다(force-push 없음) | PR #9~#14 설명·댓글 [확인] |
| 미병합 (다른 파트) | 최수빈 T04~T07, 김혜현 T11·T12·`search_rag` DB Mock | `backend/collector/views.py`는 docstring 한 줄뿐이고, `contracts.py`는 `NotImplementedError`다 [확인] |
| 프론트엔드 | `WikiWorkspace.vue`·`Timeline.vue` 파일만 있고 `components/`·`mocks/` 등 나머지 폴더는 비어 있다 | [확인: `frontend/src/`] |
| LLM | 녹화용 실제 호출 4회 말고는 `USE_MOCK_LLM=true`의 Mock으로 개발 중이다. 녹화 재생 코드와 `record_llm` 명령(PR #19), 녹화 4건(PR #23)이 병합됐다 | [확인] |
| 검증 | PR마다 전체 pytest·ruff 통과가 기록돼 있다. `test_wiki_api.py`가 6.3의 앞부분을, `test_dreaming.py`가 시드 03·04·05 분기를 고정 LLM 응답으로 재현한다. 두 DAG는 Airflow 2.10.4 DagBag 파싱을 통과했다. 이 절을 쓰면서 테스트를 다시 실행하지는 않았다 | PR #9~#14 테스트 증빙 [확인] |
| 일정 대비 | 홍석진 작업은 WBS보다 4~7일 앞서 있다(T15·T18·T23). 반면 12/11 게이트인 T06·T07·T11·T12·Mock은 미병합이다 | [확인] |

## 6.8 결정 기록

| # | 결정일 · 근거 위치 | 결정 | 이유 | 영향 (화면 · API · 데이터) |
| --- | --- | --- | --- | --- |
| DR1 | 2026-12-07 [확인: PR #1, `AGENTS.md` §3] | Day 1 스택 잠금. Django+DRF 단일 서버(gunicorn 2w/4t)를 쓴다. 긴 작업은 Redis·Celery 없이 `ThreadPoolExecutor`와 `job` 테이블로 돌린다. Airflow DAG는 ORM·LangChain을 import하지 않고 내부 HTTP 엔드포인트만 호출한다 | 3인 2주 일정이다. Airflow 컨테이너가 Django 의존성을 공유하지 않아도 되고, 로직을 Airflow 없이 테스트할 수 있다 | API `POST /api/internal/dreaming/run/`, `POST /api/internal/topics/collect/` / 데이터 `job` / 화면 없음 |
| DR2 | 2026-12-10, 기획서 작성 시 [가정: 근거 문서 없음] | HDFS를 쓰지 않는다. 장기 보관은 불변 이력(`source_version`·`wiki_version`에 UPDATE·DELETE 없음), DB 일일 백업(T26), Notion 이미지 로컬 영구 저장(`LOCAL_MEDIA_ROOT`)으로 대신한다. ES는 PostgreSQL에서 다시 만들 수 있어 백업하지 않는다 [가정] | 8GB 단일 서버이고 3인 2주 일정이다. PostgreSQL이 SoT다 | 화면 S06·S09가 이 이력을 읽는다 / 데이터: 버전 테이블은 추가만 한다. 백업 주기와 `LOCAL_MEDIA_ROOT` 포함 여부는 미정(→ 3절(3.9), 6.10) |
| DR3 | 2026-12-10 [확인: PR #9 설명·댓글, `docs/SPEC.md` §8.1] | 출처 마커 규약. 본문 `[n]`과 `sentences_json`의 `s{n}`을 1:1로 대응시키고, `sentences`는 마커가 붙은 출처 단위로 둔다. 본문에 마커가 하나도 없거나, 소제목·빈 줄·코드·표 구분선이 아닌데 마커로 끝나지 않는 줄이 있으면 출처 없는 서술로 보고 검증 실패다. 내부 링크를 넣고 푼 최종 본문의 마커가 검증한 문장 ID와 다르면 그 문서는 `CITATION_VERIFICATION_FAILED`다. PUT은 LLM을 부르지 않고 번호도 다시 매기지 않는다 | 모든 문장을 분리할 때 생기는 오류를 피하고, 파서 하나(`backend/wiki/sentences.py`)로 컴파일·PUT·수락·Dreaming이 같은 결과를 낸다. 출처 없는 줄을 막아 `AGENTS.md` §7.3의 "모든 문장" 조건을 코드로 지킨다 | 화면 S03: `[n]`을 누르면 `s{n}` 팝오버, 에디터는 마크다운 원문 그대로 저장(→ 6.9) / API 상세 `sentences` / 데이터 `wiki_citation.sentence_id` |
| DR4 | 2026-12-10 [확인: PR #9 설명·댓글, `docs/SPEC.md` §8.1] | 인용 일치 정규화. NFC, 연속 공백 1칸, 둥근 따옴표를 곧은 따옴표로, `**`·`__`·백틱 제거. 정규화 후 10자 미만은 실패이고 퍼지 비교는 하지 않는다. 통과한 인용은 원문에서 잘라 낸 구간을 저장한다(원문이 NFD여도 원문 그대로의 구간) | 표기 차이로 생기는 재시도를 줄이면서, 숫자·부정어가 바뀐 환각은 막는다 | 데이터 `wiki_citation.quote_text`는 원문 구간 / 통과 0건이면 Job `CITATION_VERIFICATION_FAILED` / S03 팝오버에 원문 그대로 표시 |
| DR5 | 2026-12-10 [확인: PR #9 설명·댓글, `docs/SPEC.md` §8.1] | 문서 단위 부분 성공. 검증은 문서마다 하고, 실패한 문서만 수리 호출로 다시 쓰게 한다. 응답 안의 한 문서만 키가 빠지거나 자료형이 틀리면 그 문서만 `LLM_OUTPUT_INVALID`로 떼어 수리 대상으로 넘긴다. 수리 호출은 1번뿐이고, 수리가 실패해도 이미 통과한 문서는 저장한다. 통과한 문서가 0건일 때만 Job을 실패시킨다. LLM 호출은 문서 묶음당 최대 3회(첫 호출, 해석 실패 시 재호출 1회, 수리 1회)다 | 한 문서의 위반이 다른 문서를 막지 않게 한다. **`AGENTS.md` §7.3("검증에 실패하면 Job failed")과 어긋나므로 팀 합의가 필요하다** [미확인, → 6.10] | 데이터 `job.result_summary.failed_pages` `[{slug, error_code}]` / 화면 S02에 실패 문서 표시 / 합의되지 않으면 한 줄을 고쳐 되돌린다(→ 6.9) |
| DR6 | 2026-12-10 [확인: PR #9, `docs/SPEC.md` §8.1] | 재컴파일 upsert·no-op. 같은 slug면 새 버전(`author_type=llm`)을 만들고 제목은 유지한다. 본문·`category`·관계가 모두 같으면 버전을 만들지 않는다. 사용자가 요청한 컴파일은 `user_edited` 문서도 갱신한다. LLM을 기다리는 동안 새 버전이 생겼으면 `VERSION_CONFLICT`로 건너뛴다 | FR-06의 재컴파일 반영과 IT05의 "중복 없음"을 함께 지킨다 | 데이터 `wiki_version`, `result_summary.pages_updated` / 화면 S06 이력에 llm 버전 |
| DR7 | 2026-12-10 [확인: PR #9·#13 설명·댓글, `backend/wiki/llm.py`] | 컴파일·Dreaming·스키마 대화의 LLM은 LangChain `init_chat_model(LLM_MODEL, model_provider=LLM_PROVIDER)` 팩토리 하나와 구조화 출력으로 부른다. 응답 해석 실패, 응답 거부, 출력 잘림은 모두 `LLM_OUTPUT_INVALID`로 매핑한다. 세 LLM 출력 스키마는 모든 키를 필수로 두어 OpenAI strict 모드에서도 받아들여지게 한다 | 잠긴 스택을 따르고, 공급자를 환경변수만으로 바꿀 수 있다. 거부·잘림이 `INTERNAL_ERROR`로 묻히지 않는다 | 환경변수 `LLM_PROVIDER`·`LLM_MODEL` / Job 실패 사유와 `502`. 기본 모델 교체와 키 분리는 공동 합의 사항이다 [미확인, → 6.10] |
| DR8 | 2026-12-10 [확인: PR #9 설명, `backend/wiki/compiler/mock.py`] | Mock LLM 전략. 기계적 생성(입력 청크의 첫 문장을 인용, 구현됨)에 시드 시나리오의 실제 LLM 1회 녹화 재생(12/10 녹화 4건, PR #23)을 더한다. 시연의 주 경로는 실제 LLM이고 녹화는 비상용이다 [가정] | 테스트는 `USE_MOCK_LLM=true`에서 통과해야 한다(`AGENTS.md` §5). 녹화는 `quote_text`로 청크를 다시 찾아 환경마다 ID가 달라도 재생되게 한다 [가정: 설계안] | 시연 비상 경로(→ 1절(1.5)) / 녹화는 12/10 홍석진 승인으로 유료 호출 4회를 써서 만들었다 |
| DR9 | 2026-12-10 [확인: PR #9·#10 설명, `backend/wiki/versions.py`] | 재색인은 트랜잭션 커밋 직후(`on_commit`)에 best-effort로 한다. 실패하면 로그만 남기고 요청은 성공(`200`)으로 돌려준다 | PostgreSQL이 SoT이고 ES는 다시 만들 수 있는 색인이다. 김혜현 Mock이 병합되기 전에도 편집할 수 있다 | API: PUT·수락·롤백은 ES 상태와 관계없이 성공 / ES는 PostgreSQL보다 늦을 수 있고 복구 절차는 미정. `AGENTS.md` §6.1 재색인 시점 목록에 롤백·재컴파일을 넣는 것은 합의 필요 [미확인, → 6.10] |
| DR10 | 2026-12-10 [확인: PR #12, `docs/SPEC.md` §5] | 내부 토큰 permission. `InternalTokenRequired`는 토큰이 없거나 다르면 401 `UNAUTHORIZED`를 내고, `GET /api/jobs/{job_id}/`는 `IsAuthenticated \| HasInternalToken`으로 연다. 비교는 bytes `hmac.compare_digest`이고, `INTERNAL_API_TOKEN`이 비어 있으면 항상 거부한다 | DAG가 Job 결과를 3초 간격으로 폴링해야 한다(`backend/dags/internal_api.py`) | API: 내부 엔드포인트 2개와 jobs 조회 / 최수빈 T22가 재사용 |
| DR11 | 2026-12-10 [확인: PR #13 설명·댓글, `docs/SPEC.md` §7.2] | 제안 수락은 문장 단위 락으로 판단한다. 기준 버전이 달라도 대상 `s{n}` 텍스트가 같으면 수락하고, 바뀌었으면 `409 VERSION_CONFLICT`, 이미 처리된 제안이면 `409 PROPOSAL_NOT_PENDING`. `delete`를 수락할 때 같은 번호의 중복 마커가 있어도 지운 문장이 되살아나지 않는다 | 한 문서에 쌓인 여러 제안을 연속으로 수락할 수 있어야 한다 | 화면 S05에서 409를 안내 / 데이터 `proposal.candidate_json`에 `op`·`sentence_id`·`section_title`·`change_summary` 추가 |
| DR12 | 2026-12-10 [확인: PR #12 설명·댓글, `docs/SPEC.md` §8.2·§8.4] | Dreaming 처리 대상과 분기. 처리 대상은 문서별 최신 `source_version` 중 아직 처리하지 않은 것이다. 처리한 원문 버전은 ① 위키에 인용된 것, ② 그 원문으로 만든 `Proposal`이 있는 것(`candidate_json.source_version_id`, 원문별 트랜잭션 안에서 기록), ③ 성공한 Dreaming의 `source_version_ids`에 있는 것이다. 원문 v2는 **이미 처리한** 이전 버전과 같은 문단만 빼고 대조한다. 자동 반영은 `add`만 한다. 소제목의 마지막 줄이 마커로 끝나는 문장이면 그 줄에 이어 쓰고, 아니면 새 단락으로 쓴다. `replace`는 `Proposal(conflict)`, `delete`는 `Proposal(delete)`, `user_edited` 문서는 모든 변경을 `Proposal(user_edited)`로 보낸다. 붙인 문장이 마커로 다시 읽히지 않으면 그 원문을 실패로 둔다. 수리 요청은 오류 없는 항목까지 전체 응답을 다시 받는다. 원문 하나를 트랜잭션 하나로 처리한다 | 실패한 원문은 다음 밤에 자동으로 다시 시도된다. Job 도중 워커가 죽어도 제안이 중복되지 않고, 처리 전 v1의 문단도 대조에서 빠지지 않는다(이전 경계 사례를 고침). 분기를 LLM이 아니라 코드가 정하므로 테스트할 수 있다 | 데이터 Dreaming `result_summary` 8키, `proposal.candidate_json.source_version_id` / 화면 S04 수치, S05 제안함 / 원문당 LLM 호출 수 → 4절(4.5) |
| DR13 | 2026-12-10 [확인: PR #12 설명·댓글, `docs/SPEC.md` §8.2] | Dreaming이 만드는 새 문서의 스키마는 Job 시작 시 한 번 정한다. 최근 성공한 컴파일 Job의 `result_summary.schema_id`를 쓰고, 없으면 프리셋 `개념 위키`를 쓴다. 같은 이름의 개정판이 있어도 가장 낮은 revision(프리셋 원본)을 고른다 | PUT·롤백·Dreaming 때문에 스키마가 되돌아가지 않게 하고, 대화로 만든 같은 이름의 개정판이 프리셋을 가리지 않게 한다 | 데이터 `wiki_version.schema_id` / S07에서 고른 스키마로 한 번 컴파일해야 Dreaming에도 반영된다. 프리셋은 마이그레이션이 아니라 `loaddata demo`로만 들어가므로 fixture 적재가 전제다 [확인: `backend/wiki/migrations/`] |
| DR14 | 2026-12-10 [확인: PR #11·#13 설명·댓글, `docs/SPEC.md` §7.2] | 스키마 revision은 추가만 한다. `POST /api/schemas/`와 대화형 스키마는 같은 함수(`backend/wiki/schema/services.py`의 `create_schema`)로 이름별 advisory lock 안에서 revision(같은 이름의 최대값 + 1)을 정한다. 대화형 스키마는 턴마다 `mode=chat` 행을 새로 만들고 기준 스키마는 바꾸지 않는다. LLM 호출은 턴당 1~2회다. 해석 실패·규칙 위반이면 1회 다시 부르고, 2회 모두 실패하면 행을 만들지 않고 `502 LLM_OUTPUT_INVALID`를 돌려준다 | 미리보기를 되돌릴 수 있고 이전 컴파일의 스키마가 보존된다. 같은 이름을 동시에 만들어도 revision이 겹치지 않는다 | API `POST /api/schemas/`, `POST /api/schemas/chat/`(동기 `200`. 실제 LLM에서 3초를 넘기면 `202`로 바꿀지는 통합 때 정함 [확인: PR #13, → 6.10]) / 화면 S07에서 revision을 골라 다음 컴파일에 넘김 / 데이터 `wiki_schema` 행 증가 |
| DR15 | 2026-12-10 [확인: PR #13, `docs/SPEC.md` §7.2] | 브리핑 빈 상태는 `200`으로 돌려준다. `job_id`·`finished_at`·`result_summary`는 null, `updated_pages`는 `[]`, `pending_proposal_count`는 현재 대기 건수 | 프론트 카드가 에러 분기 없이 표시할 수 있다 | 화면 S04 빈 상태 문구 / API `GET /api/briefing/latest/` |
| DR16 | 2026-12-10 [확인: PR #14 설명, `docs/SPEC.md` §7.2] | 타임라인 `sources`는 delta로 준다. versions 응답의 각 버전에 그 버전에서 **새로** 인용된 원문 버전만 담는다(`collected_at`은 `source_version` 생성 시각). 날짜 범위 필터는 이번 범위에 넣지 않는다 | 엔드포인트 25개를 그대로 두고, 같은 원문이 반복해서 표시되지 않게 한다 | 화면 S09 각 시점의 근거 원문, 사용자 편집 버전은 `[]` / 이 `collected_at`은 S03 팝오버의 `version_collected_at`과 같은 기준(인용한 원문 버전의 수집 시각)이고, 문서 최초 수집 시각 `document.collected_at`과는 다르다(→ 3절(3.3)) |
| DR17 | 2026-12-10 [확인: PR #5·#11~#14, `docs/WBS.md` 선행작업 규칙] | 일정을 앞당긴다. WBS 날짜 대신 착수 조건(선행 병합)을 기준으로 시작하고, 통합 체크 3회만 날짜에 고정한다 | 선행 조건이 갖춰졌는데 기다릴 이유가 없다. `docs/WBS.md`는 선행작업 칸에 `main` 병합이 필요한 것만 적고, 다른 파트 기능은 Mock·테스트 대체물로 개발하게 한다 | PR #11~#14가 WBS(12/14~17)보다 4~7일 이른 12/10에 올라왔다 / 실제 경로는 통합일에 확인 |
| DR18 | 2026-12-10 [확인: PR #12·#14, `backend/dags/`] | DAG 시각. `topic_collect`는 UTC 17:00(KST 02:00), `wiki_dreaming`은 UTC 18:00(KST 03:00)에 돈다. DAG끼리 서로 트리거하지 않고 `retries=1`, `catchup=False`다. DAG는 Job을 3초 간격으로 폴링하고 1시간 안에 끝나지 않으면 예외를 낸다 | 새로 수집한 원문을 같은 밤 Dreaming이 반영해 아침 브리핑에 나온다 | 화면 S04·S09의 날짜 단위 / 6.4의 누적 일수 계산 근거 |
| DR19 | 미정 (2026-12-10 제안) [미확인] | `news` 채널을 빼고 FR-04를 `rss`(GeekNews)+`arxiv`로 운영하는 안. `docs/PLAN.md` §4의 Plan B(지연 시 "뉴스 API 또는 RSS 1종"으로 축소)와는 다른 범위 변경이므로 팀(최수빈)이 정한다 | 샘플 확인에서 Google News RSS·네이버 검색 API가 정기 수집·저장·AI 입력과 이용 조건이 충돌했다 [확인: 3절(3.1·3.2)] | 화면 S08은 결정 전까지 `news`를 미지원으로 안내(→ 2절(2.7)) / API #7 `channel`(news·rss·arxiv)과 `api_examples.json`의 `GET /api/topics/` 예시 `news` 행 / 데이터 `topic.channel`(DB 계약은 그대로) |
| DR20 | 2026-12-10 [확인: PR #10 댓글, `docs/SPEC.md` §5, `docs/DB_SPEC.md` §10] | Job 중복 시작 방지와 버려진 Job 정리. 컴파일·Dreaming은 `start_job_once`(`backend/wiki/jobs.py`)로 시작한다. advisory lock(`job:{job_type}:{input_hash}`) 안에서 대기·실행 중인 Job을 찾고, 없을 때만 만든다. 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job은 버려진 것으로 보고 `failed`(`INTERNAL_ERROR`)로 정리한 뒤 새 Job을 시작한다. 이를 위해 `job.created_at`을 추가했다(마이그레이션 wiki `0003_job_created_at`) | 연타·DAG 재시도·수동 실행이 겹쳐도 Job이 하나만 생긴다. 워커 재시작으로 버려진 Job이 같은 입력의 재시도를 막지 않는다 | API: 같은 입력의 `202`는 같은 `job_id` / 데이터 `job.created_at`(응답 형식은 그대로) / heartbeat 없이 시간으로만 판단한다(→ 6.9) |
| DR21 | 2026-12-10 [확인: PR #11 댓글, `docs/SPEC.md` §7.2] | 롤백은 대상 내용이 현재와 같아도 `author_type=rollback` 새 버전과 재색인을 남긴다. 컴파일·직접 편집의 no-op 규칙은 그대로다 | 롤백은 사용자가 명시적으로 한 동작이라 이력에 남아야 한다. 대상 버전 기준의 `user_edited` 값도 새 버전과 함께 저장된다 | 화면 S06 이력에 롤백이 항상 한 줄 생긴다 / 데이터 `wiki_version` 행 추가, 재색인 1회 |
| DR22 | 미정 (2026-12-10 제안) [미확인] | FR-10(출처 팝오버)·FR-13(모닝 브리핑)은 `docs/SPEC.md`의 등급 P1(Should)을 유지하되, 일정·컷라인에서는 Must처럼 다룬다(지연 시 먼저 미루는 대상에서 뺀다). 등급 자체를 P0로 올릴지는 팀이 정한다 | 두 기능이 12/11·12/16 통합 체크 시나리오(`docs/PLAN.md` §3)와 3분 시연(→ 1절(1.5))의 중심이다 [확인] | 6.6 등급 표기 / 등급을 바꾸면 `docs/SPEC.md` §1과 2절(2.1) MoSCoW를 함께 고친다 |

## 6.9 위험과 Plan B

Plan B 컷라인의 기준은 `docs/PLAN.md` §4다. Plan B는 팀이 적용을 결정했을 때만 따른다.

| 위험 | 판단 시점 | 대응 / Plan B |
| --- | --- | --- |
| 12/11 게이트(T06·T07·T11·T12·`search_wiki` Mock) 미병합, PR #9·#10 리뷰 대기 | 12/11 | demo fixture로 같은 ID 흐름을 시연한다(6.3). FR-08 링크 이동 확인을 먼저 미룬다 |
| `search_wiki` DB Mock이 병합되지 않아 Dreaming 실경로가 원문마다 실패 | 12/11 (Mock은 Day 1 계획) | Mock 병합을 2차 통합 전 게이트로 둔다. `wiki/`에 대체 경로는 만들지 않고, 테스트는 `search_wiki`를 바꿔 끼워 검증한다. Mock은 공백 단위 토큰 OR 매칭으로 요청했다. 질의 전체 `icontains`로는 원문 청크 같은 긴 질의가 거의 맞지 않기 때문이다 [확인: PR #12 설명] |
| Google OAuth 지연 | 12/13 (Day 7) | 사전 발급한 단일 데모 계정을 쓰고, `user_edited` 보호는 문서 단위로 유지한다 [확인: `docs/PLAN.md` §4] |
| 토픽 자동 수집 지연 또는 뉴스 소스 없음 | 12/16 (Day 10) | Plan B는 채널을 "뉴스 API 또는 RSS 1종"으로 줄이고 수집 인박스·제외 피드백(O01)을 생략하는 것이다 [확인: `docs/PLAN.md` §4]. 샘플 결과 뉴스 후보가 모두 불가라, Plan B와 별개로 `rss`+`arxiv` 범위 변경안(DR19)을 함께 올린다 |
| ES OOM 반복 (8GB, ES `mem_limit: 2g`) | T20 메모리 점검 (12/14~15) | ES를 내리고 `pgvector`(O05)로 바꾼다. `search_wiki`·`reindex_wiki_page`는 내부 구현만 교체한다 [확인] |
| 실제 LLM은 녹화용으로 4회만 불렀다. 시드 03·04·05의 분기는 녹화로 확인했지만(PR #23) 녹화 밖 입력의 인용 일치율, 응답 시간, 호출 한도는 모른다 | 12/11 통합 때 실호출 | 녹화 Mock을 비상용으로 둔다(DR8). 기계적 Mock(`USE_MOCK_LLM=true`)만으로는 충돌 제안을 만들지 못하므로, Mock으로 시나리오를 완주하려면 녹화 재생이 필요하다(→ 1절(1.5)). 응답 시간은 3분 시연(→ 1절(1.5))과 대화형 스키마 동기 응답(DR14)에 함께 걸린다 [미확인] |
| 에디터 직렬화기가 `[`를 `\[`로 바꿔 마커·`[[slug]]`가 사라짐 | T11 착수 시 | 마크다운 소스 모드로 저장해 달라고 김혜현에게 요청했고 아직 합의 전이다 [확인: PR #9·#10 설명] (DR3) |
| 시연 때 타임라인·브리핑 데이터가 부족함 | T22 병합일 (12/17 예정) | 시드로 두 시점을 보장하고, 서버에서 토픽 수집을 동결 뒤에도 돌린다(6.4) [가정] |
| 부분 성공(DR5) 합의 실패 | PR #9 리뷰 | `backend/wiki/compiler/service.py`의 `if not passed` 조건을 "수리 뒤에도 실패한 문서가 있으면 실패"로 바꾸는 한 줄 변경이다 [확인: PR #9 설명] |
| 버려진 Job을 시간으로만 판단함(DR20) | 실제 LLM 소요 시간을 잰 뒤 | 2시간 넘게 정상으로 도는 Job은 같은 입력을 다시 시작할 때 실패로 정리될 수 있다. 다른 입력의 버려진 Job은 그 입력을 다시 시작할 때까지 `running`으로 보인다(Dreaming은 고정 키라 다음 밤에 정리됨). 실측한 뒤 기준을 조정한다 [확인: `backend/wiki/jobs.py`의 `shortcut:` 주석]. Dreaming이 도중에 멈춰도 원문별 처리 기록이 남아 제안은 중복되지 않는다(DR12) |
| `.env.example`의 `replace-me` 기본값(`INTERNAL_API_TOKEN`, `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`) | T20 배포 | 배포 체크리스트에서 강한 값으로 바꾼다. `INTERNAL_API_TOKEN`이 비어 있으면 내부 엔드포인트는 항상 거부한다 [확인: `docs/SPEC.md` §5] |

## 6.10 팀이 정할 일

| # | 정할 일 | 관련 | 정할 사람 | 기한 |
| --- | --- | --- | --- | --- |
| 1 | `AGENTS.md` §7.3을 문서 단위 부분 성공 문구로 고칠지 | DR5 | 3인 합의(규칙 변경) | 12/11 (PR #9는 12/10 병합됨, 사후 합의) |
| 2 | `AGENTS.md` §6.1 재색인 시점에 롤백·재컴파일을 추가하고 `contracts.py` docstring을 맞출지 | DR9 | 3인 합의, docstring은 김혜현 | 12/11 (PR #9는 12/10 병합됨, 사후 합의) |
| 3 | FR-10·FR-13 등급 | DR22 | 3인 | 12/11 |
| 4 | 수집(T05~T07)이 늦으면 1차 통합을 demo fixture 원문으로 대신할지 | 6.3 | 3인 | 12/11 |
| 5 | `search_wiki` DB Mock 병합 시점(Dreaming 실경로의 게이트) | 6.9 | 김혜현 | 12/11 |
| 6 | 시드 원문 03~05를 텍스트로 입력해 시연할지, `backend/seeds/manifest.json`의 `url`을 고칠지 | 6.4, 1절(1.5) | 홍석진(시드)·최수빈(T04 검수) | 12/16 |
| 7 | AI API 호출 한도와 운영 키 관리(첫 실호출·녹화 생성·유료 호출 승인·기본 모델 교체·LLM/임베딩 키 분리는 12/10에 정함: PR #22·#23) | DR7·DR8, 6.5 | 3인 | 12/11 |
| 8 | 에디터를 마크다운 소스 모드로 저장할지 | DR3 | 김혜현 | T11 |
| 9 | 대화형 스키마를 동기 `200`으로 둘지 `202`로 바꿀지 | DR14 | 홍석진·김혜현 | 12/16 |
| 10 | `news` 채널 제외 여부와 뉴스 키 변수 | DR19 | 3인(최수빈 주관) | 12/16 |
| 11 | demo fixture 적재 뒤 ES 전체를 재색인하는 절차 | 6.4 | 김혜현·홍석진 | T16·T24 전 |
| 12 | 동결 뒤에도 서버에서 두 DAG를 돌릴지, 시연 토픽 키워드 | 6.4 | 3인 | T22 병합일 |
| 13 | DB 백업 주기·보관 기간, `LOCAL_MEDIA_ROOT` 포함 여부 | DR2 | 3인(T26 공동) | T26 |
| 14 | `api_examples.json` 예시 보정: 6번 예시의 `news` 행을 둘지(브리핑 `finished_at`과 `candidate_json.source_version_id`는 PR #27에서 맞춤). 형식 예시라 그대로 둬도 계약은 깨지지 않는다 | `docs/contracts/api_examples.json`, 5절(5.7) | 공동 | 선택 |
| 15 | 기본 오류 문구 한국어 통일(`backend/config/settings.py`의 `LANGUAGE_CODE`), 챗봇(24번)의 503 적용, RAG 임계값, 청크 API `version_collected_at` 구현 등 API 명세 후보 | 5절(5.7) | 홍석진(`config/`)·각 API 담당 | 12/16 |
| 16 | 인증키·서버 발급 담당 | 6.5 | 3인 | 6.5의 "늦어도" 날짜 |
