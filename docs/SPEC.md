# 요구사항 · 기능 · 테스트 · 기술 명세 (`docs/SPEC.md`)

> 원본 산출물: `docs/LLM_Wiki_프로젝트산출물_12월20일계획_v2.xlsx` (`1. 요구사항정의서`, `4. 사용자 인터페이스`, `8. 기능구현`, `9. 단위테스트`, `10. 종합테스트` 기준)
> §1~4는 요구사항·기능 매핑·테스트, §5~8은 시스템 아키텍처·앱별 모델 배치·Elasticsearch 인덱스·REST API·LLM 입출력·Dreaming 정책의 기준입니다.
> 테이블 컬럼·타입·제약조건은 `docs/DB_SPEC.md`가 기준입니다. 여기에 없는 엔드포인트·필드가 필요하면 코드보다 이 문서를 먼저 고칩니다(`AGENTS.md` §2).

---

## 1. 기능 요구사항 (`FR-01` ~ `FR-21`)

| ID | 단계 | 우선순위 | 명칭 | 핵심 요구사항 & 해결방안 | 검수 기준 |
| --- | --- | --- | --- | --- | --- |
| **FR-01** | MVP 2 | P1 | Google OAuth 로그인 | Google 로그인 → 허용 이메일 확인 → 서명된 Bearer 토큰 발급(§5, D7 지연 시 Plan B: 데모 계정) | 비인가 보호 API 401 차단, 로그인 후 진입 확인 |
| **FR-02** | MVP 1 | P0 | Notion API 연동 및 수집 | 제목·문단·리스트·코드·토글·이미지 Markdown 변환(특수 블록 평문 폴백), 이미지 로컬 영구 저장 | 시연 Notion 5건 수집 및 이미지·링크 누락 없음 |
| **FR-03** | MVP 1 | P0 | 단건 입력 및 중복 방지 | URL·PDF·텍스트 직접 입력, `SourceDocument` + 불변 `SourceVersion`, `UNIQUE(document_id, content_hash)` | 동일 URL/해시 재수집 중복 미생성, 수정본은 새 버전 저장 |
| **FR-04** | MVP 3 | P1 | 관심 토픽 자동 수집 | 토픽 키워드로 뉴스·RSS·arXiv 정기 수집 + 기존 위키 대비 LLM 관련도·신규성 필터 (지연 시 1채널 축소) | 관심 토픽 등록 후 신규 기사만 선별 적재 |
| **FR-05** | MVP 1 | P0 | 프리셋 스키마 선택 | 기본 프리셋 3종(이슈 브리핑, 논문 리서치, 개념 위키) `WikiSchema` 시드 및 선택 API | 선택한 프리셋 목차·분류 규칙대로 위키 생성 |
| **FR-06** | MVP 2 | P1 | 대화형 스키마 설정 | LLM 대화로 분류 기준·카테고리·목차·질문 보존 규칙·문서 간 관계 유형(§8.3)을 커스텀 `WikiSchema` JSON으로 생성·수정 (대화 턴마다 새 revision으로 저장해 미리보기로 돌려주고, 사용자가 고른 revision을 다음 컴파일에 씀) | 대화 결과 새 `WikiSchema` 저장 및 다음 컴파일 반영 |
| **FR-07** | MVP 1 | P0 | 비동기 LLM 컴파일·출처 검증 | `202 Accepted` + `job_id`(2~3초 폴링), `source_chunk_id`·`quote_text` 코드 검증, 모의 LLM 스위치 | 없는 출처 ID나 틀린 인용문 반영 차단 및 이전 승인본 유지 |
| **FR-08** | MVP 1 | P2 | 내부 링크 자동 연결 | 기존 `WikiPage` 제목 사전 매칭 후 `[[slug\|표시제목]]` 내부 링크로 저장·렌더링 (표시제목 생략 시 `[[slug]]`) | 본문 `[[slug\|표시제목]]` 클릭 시 `slug`의 위키 문서 이동 |
| **FR-09** | MVP 1 | P0 | 3단 위키 워크스페이스 | 좌측(목록·승인대기 배지), 중앙(뷰어·편집기·Diff), 우측(출처 스니펫·챗봇) 3단 UI | 3단 레이아웃 문서 전환 및 패널 동작 오류 없음 |
| **FR-10** | MVP 1 | P1 | 출처 인라인 스니펫 미리보기 | 위키 문장 `[1]` 클릭 시 수집 당시 불변 `SourceChunk` 2~3줄 발췌문과 `original_url` 팝오버 표시 | 정확한 날짜의 발췌 스니펫과 원본 링크 확인 |
| **FR-11** | MVP 1 | P0 | 웹 마크다운 에디터·수정 보호 | 기성 마크다운 에디터(Toast UI/TipTap) 편집·저장, 새 `WikiVersion` 생성, `user_edited=True`, `base_version_no` 불일치 `409` | 직접 수정 후 `user_edited` 활성화 및 자동 덮어쓰기 차단 |
| **FR-12** | MVP 2 | P0 | 야간 Dreaming 배치 | 독립 Python 서비스 함수 → 내부 HTTP 엔드포인트(`/api/internal/dreaming/run/`) → Airflow(`LocalExecutor`) DAG가 호출, 보강 자동 반영 vs 충돌·삭제·보호 구간 Proposal 분리 | 보강은 자동 새 버전, 충돌·보호 구간은 `Proposal(pending)` 생성 |
| **FR-13** | MVP 2 | P1 | 모닝 브리핑 카드 | `Job.result_summary` JSON 집계 API + 상단 요약 카드(읽은 원문 수, 자동 보강 수, 승인 대기 제안 수) | 배치 완료 후 접속 시 갱신·대기 건수 정확 표시 |
| **FR-14** | MVP 2 | P0 | 변경 제안(Proposal) 수락·거절 | 기존 문장·변경안·근거 원문 3단 비교, 대상 문장이 제안 당시와 같은지 문장 단위로 검증 후 수락 → 새 버전 + `reindex_wiki_page()` | 제안 수락 시 새 버전 반영 및 ES 검색 결과 즉시 갱신 |
| **FR-15** | MVP 2 | P0 | 버전 Diff 비교 및 되돌리기 | `diff2html` 등 기성 Diff 뷰어로 전후 비교, 롤백 시 과거 버전 수정 없이 새 버전 생성(불변 이력) | 어제/오늘 버전 차이 하이라이트 및 이전 버전 복구 |
| **FR-16** | MVP 3 | P1 | 이슈 변천사 타임라인 뷰 | `WikiVersion.change_summary` + 연결 원문 날짜 목록 타임라인 API/UI | 특정 이슈 위키의 날짜별 변화 흐름과 근거 원문 열람 |
| **FR-17** | MVP 2 | P0 | ES 위키 섹션 단위 임베딩·재색인 | 위키 생성·Dreaming·제안 수락·편집 시 소제목(H2/H3) 단위 Nori + `dense_vector` 재색인 (`reindex_wiki_page`) | 위키 갱신 직후 해당 섹션 텍스트·벡터 ES 반영 |
| **FR-18** | MVP 2 | P0 | 하이브리드 검색 모듈 | Nori + kNN 결합 공용 함수 `search_wiki(query, top_k, mode)` (연동 전 DB `icontains` Mock 사용) | Dreaming과 RAG 챗봇이 동일 `search_wiki`로 상위 섹션 조회 |
| **FR-19** | MVP 2 | P0 | 출처 기반 RAG 챗봇 | 우측 패널 질문 답변 + 유사도 임계값 미만 보류 안내 + 위키 섹션/원문 출처 JSON 반환 | 출처 클릭 시 위키 섹션 이동 및 근거 부족 질문 보류 확인 |
| **FR-20** | MVP 3 | P0 | 검색 평가 및 HTTPS 실서버 배포 | 10문항 키워드·벡터·하이브리드 Hit@3/지연 비교 + 8GB HTTPS 배포·메모리 제한·DB 백업 | 실서버 HTTPS 전체 시연 통과 및 10문항 비교표 실측 기록 |
| **FR-21** | MVP 2 | P1 | LLM 공급자 연결(BYOK)·기본/라이트 모델 선택 | 사용자가 API 키를 공급자마다 하나씩 연결하면 공급자(OpenAI·Anthropic·Gemini·SSAFY GMS)를 키 접두사로 인식하고, 그 공급자의 모델 목록을 불러옴. 연결된 공급자들의 모델 가운데 기본·라이트 모델을 각각 고름. 임베딩이 되는 키가 있으면 그 키로 임베딩(없으면 키워드 검색). 키는 Fernet 암호문으로만 저장. 구독 요금제(Claude·Codex)는 서버의 공식 CLI를 감싸 연결(운영자가 켤 때만, 임베딩 없음) (§5, §7.2, ADR 0002·0003) | 키 연결 → 기본·라이트 모델 선택 → 컴파일이 기본 모델, 경량 호출이 라이트 모델로 실행. 키 원문은 응답·로그·Job·DB 평문 어디에도 없음. 설정 화면이 생기기 전까지 등록 경로는 `/api/docs/` |

---

## 2. 기능 구현 매핑 (`F01` ~ `F18`)

| ID | 기능명 | 담당 | 예정 경로 | 요구사항 | WBS |
| --- | --- | --- | --- | --- | --- |
| **F01** | Google OAuth 인증 | 최수빈 | `backend/collector/auth/` | FR-01 | T14 |
| **F02** | Notion·단건 수집기 | 최수빈 | `backend/collector/ingest/` | FR-02, FR-03 | T05, T06 |
| **F03** | 원문 조회·증분·이미지 | 최수빈 | `backend/collector/views.py` | FR-02, FR-10 | T07, T19 |
| **F04** | 토픽 자율 수집·필터링 | 최수빈 | `backend/collector/topic/` | FR-04 | T22 |
| **F05** | 스키마 관리(프리셋·대화) | 홍석진 | `backend/wiki/schema/` | FR-05, FR-06 | T08, T18 |
| **F06** | LLM 컴파일·내부 링크 | 홍석진 | `backend/wiki/compiler/` | FR-07, FR-08 | T09 |
| **F07** | 출처 검증·Job 폴링 | 홍석진 | `backend/wiki/validator/` | FR-07 | T10 |
| **F08** | 위키 CRUD·수정 보호 | 홍석진 | `backend/wiki/views.py` | FR-11 | T10 |
| **F09** | Dreaming 배치(Airflow) | 홍석진 | `backend/wiki/services.py`(로직), `backend/dags/dreaming_dag.py`(HTTP 래퍼) | FR-12 | T15 |
| **F10** | Proposal·Diff·브리핑·타임라인 | 홍석진 | `backend/wiki/review/` | FR-13~16 | T18, T23 |
| **F11** | ES 섹션 색인·하이브리드 검색 | 김혜현 | `backend/search_rag/es_client.py` | FR-17, FR-18 | T16 |
| **F12** | 출처 기반 RAG 챗봇 API | 김혜현 | `backend/search_rag/chatbot.py` | FR-19 | T17 |
| **F13** | 3단 위키·마크다운 에디터 UI | 김혜현 | `frontend/src/views/WikiWorkspace.vue` | FR-09~11 | T11, T12 |
| **F14** | 브리핑·Diff·Proposal·챗봇 UI | 김혜현 | `frontend/src/components/` | FR-13~15, FR-19 | T17 |
| **F15** | 토픽·타임라인 UI & 검색 평가 | 김혜현 | `frontend/src/views/Timeline.vue` | FR-04, FR-16, FR-20 | T24 |
| **F16** | 8GB 서버 HTTPS 배포·운영 | 공동 | `infra/docker-compose.prod.yml` | FR-20 | T20, T26 |
| **F17** | 선택 확장·Plan B 폴백 *(보류)* | 공동 | `backend/search_rag/pgvector.py` 등 | O01~O05 | O01~O05 |
| **F18** | LLM 키 등록(BYOK)·모델 선택 | 홍석진(백엔드)·김혜현(설정 화면) | `backend/wiki/credentials.py`, `backend/wiki/llm_settings.py` | FR-21 | O06 |

---

## 3. 핵심 단위테스트 체크포인트 (17건)

각 기능 담당자는 구현할 때 아래 실패 동작(Fail)이 절대 일어나지 않도록 `tests/`에 단위테스트를 작성합니다.

1. **F01 Google OAuth 접근 제어**: 비인가 401 차단, 화면/응답 토큰 노출 금지
2. **F02 Notion·URL 수집 정규화**: 지원 블록 순서 유지, 특수 블록 평문 폴백, 이미지 로컬 경로 보관
3. **F02 `content_hash` 중복 차단**: 동일 `(external_id, content_hash)` 2회 수집 시 `SourceVersion` 중복 미생성
4. **F03 원문 수정 불변 버전·증분**: v1 보존 + v2 신규 생성, `last_edited` 변경 페이지만 수집
5. **F04 토픽 LLM 신규성 필터링**: 관련 신규 기사만 통과, 중복·무관 노이즈 차단
6. **F06 LLM 컴파일 구조화 출력**: 파손 JSON 응답 시 실패 기록 및 기존 승인본 유지
7. **F07 없는 원문 ID 인용 차단**: 미존재 `source_chunk_id` 포함 시 반영 차단(1회 재시도 후 실패)
8. **F07 틀린 인용문(`quote_text`) 차단**: 해당 `source_chunk.body_text`와 불일치 시 반영 차단
9. **F08 직접 편집 보호·409 충돌**: 구버전 저장 요청 `409` 거절, `user_edited=True` 자동 덮어쓰기 차단
10. **F09 Dreaming 자동 보강 vs 제안**: 단순 보강은 자동 새 버전, 충돌·보호 구간은 `Proposal(pending)` 생성
11. **F10 Proposal 수락·롤백·브리핑**: 대상 문장이 제안 당시와 같으면 수락→새 버전+재색인(기준 버전 이후 다른 제안이 수락돼도 가능), 대상 문장이 바뀐 제안은 `409`로 거절, 브리핑 집계 일치
12. **F07 비동기 Job 상태 폴링**: `queued → running → succeeded | failed` 전이 및 실패 사유 정확 표시
13. **F11 ES 섹션 단위 재색인**: `reindex_wiki_page(id)` 호출 시 구버전 섹션 삭제 후 최신 H2/H3(Nori+벡터) 적재
14. **F11 하이브리드 검색(`search_wiki`)**: `keyword` / `vector` / `hybrid` 모드별 상위 섹션 및 `citations` 메타데이터 반환
15. **F12 RAG 답변 인용 검증·근거 부족**: 근거 있는 질문은 유효 위키·원문 출처 반환, 없는 질문은 근거 부족 보류 안내
16. **F13 스니펫 팝오버·출처 이동 UI**: `[1]` 클릭 시 원문 2~3줄·원본 링크 표시, 챗봇 출처 클릭 시 섹션 스크롤
17. **F18 등록 키 보호**: 키 원문이 응답·로그·Job·`repr`·DB 평문에 나오지 않음, 등록 키와 서버 env를 필드 단위로 섞지 않음(사용자 키를 서버 게이트웨이 주소로 보내지 않음), 형식으로 알 수 없는 키를 추측해 엉뚱한 공급자로 보내지 않음

---

## 4. 종합테스트(IT01~IT09) & 10문항 검색 평가 기준

- **IT01**: MVP 1 온보딩·컴파일·에디터 E2E (`FR-02,03,05,07,09~11`)
- **IT02**: 문장 출처 스니펫 & `[[내부 링크]]` 추적 (`FR-08,10`)
- **IT03**: MVP 2 야간 Dreaming·모닝 브리핑·Diff·롤백 (`FR-12,13,15`)
- **IT04**: 직접 편집 보호·Proposal 수락·ES 재색인 (`FR-11,14,17`)
- **IT05**: 대화형 스키마·실패 복구(승인본 보존·중복 없음) (`FR-06,07`)
- **IT06**: ES 하이브리드 RAG 챗봇·10문항 비교 평가 (`FR-17~20`)
- **IT07**: MVP 3 토픽 자율수집·이슈 타임라인 (`FR-04,16`)
- **IT08**: 8GB HTTPS 실서버 E2E 및 메모리(ES 1~2GB, OOM 없음) (`FR-01,20`)
- **IT09**: DB 백업·시연 5건 복구 재현 및 Plan B 점검 (`FR-20, O01~05`)
- **10문항 검색 평가**: 동일 스냅샷·모델 기준 `keyword(Nori)` vs `vector(kNN)` vs `hybrid` 비교 — **Q01~Q08**은 `Hit@3` 측정, **Q09~Q10**(근거 없는 질문)은 할루시네이션 차단(보류 안내) 판정

---

## 5. 시스템 아키텍처

이 절에는 지금 동작하는 "현행 구조"와 옮겨 갈 "목표 구조(로컬 실행)"가 함께 있습니다. §6~§8의 계약은 현행 구조 기준이고, 목표 구조로 옮기는 순서는 `docs/PLAN.md` §5 로드맵을 따릅니다.

### 현행 구조

```text
[Vue.js 3단 UI (김혜현)]
        │  HTTPS REST API (snake_case, Bearer 서명 토큰 / DEV_BYPASS_AUTH)
        ▼
[DRF 단일 백엔드 서버 — Gunicorn 2w/4t]
   ├── collector/  (최수빈): OAuth, Notion/URL/PDF/토픽 수집, 원문 조회
   ├── wiki/       (홍석진): 스키마, LLM 컴파일·출처 검증, Dreaming, Diff/Proposal
   └── search_rag/ (김혜현): ES 섹션 색인, 하이브리드 검색, RAG 챗봇 API
        │                              │
        ▼                              ▼
[PostgreSQL (13개 테이블)]     [Elasticsearch 단일 노드]
   (단일 진실 공급원 SoT)        (JVM 1~2GB, Nori + dense_vector)
        ▲
        │  내부 HTTP 호출 (POST /api/internal/..., X-Internal-Token)
[Airflow LocalExecutor] ── 야간 Dreaming DAG / 토픽 정기 수집 DAG
```

### 외부 연동 및 파싱 범위
- **Notion 연동**: Internal Integration Token(`ntn_...`) 방식. URL은 `notion.so`, `*.notion.site`, `app.notion.com/p/{slug-ID}`의 마지막 path segment에서 32자리 소문자 hex 페이지 ID를 추출(`external_id`). 모든 부모 블록의 페이지네이션(`has_more`/`next_cursor`)과 `has_children=True` 재귀 순회(토글 제목 `heading_1~3` 포함)를 수행한다. 제목(`heading_1~3`)·문단·리스트·코드블록·토글·이미지만 정식 Markdown 변환, `heading_4` 및 특수 블록(표 `table_row.cells`·콜아웃·동기화 블록)은 평문 폴백. 만료 이미지 URL은 T05에서 로컬 스토리지(`LOCAL_MEDIA_ROOT`)에 `bytes SHA-256` 기반 안정 상대 경로로 다운로드·영구 경로 치환하고, T19에서 `last_edited` 증분 수집과 재시도/보강을 다룬다. T05 단발 수집에서는 요청 토큰을 메모리에서만 일시 사용하고 DB에 저장하지 않는다.
- **모델 설정** (키 하나로 정함. 모델 목록은 공급자에서 불러오고, `backend/wiki/credentials.py`의 카탈로그는 목록 API가 없거나 실패할 때의 대체값):
  - **사용자가 연결한 공급자(BYOK, FR-21)가 env보다 우선합니다.** 공급자마다 하나씩 여러 개를 연결할 수 있습니다(`llm_credential`, `docs/DB_SPEC.md` §13). 기본·라이트 모델은 연결된 공급자 가운데 한 연결씩이 맡고, 그 연결의 키·주소·헤더로 부릅니다(기본은 Anthropic 키의 Sonnet, 라이트는 GMS 키의 Haiku처럼 서로 다른 연결일 수 있음). 연결이 하나도 없을 때만 서버 키(env `LLM_API_KEY`)를 같은 규칙으로 씁니다. 두 출처를 필드 단위로 섞지 않습니다(사용자 키를 서버 GMS 주소로 보내거나 서버 키를 사용자 요청에 싣지 않음). 해석은 `backend/wiki/credentials.py` 한 곳에서 합니다.
    - **모델 목록**: 연결할 때 그 공급자의 모델 목록 API(OpenAI·Anthropic `GET /v1/models`, Gemini `GET /v1beta/models`, 5초)에서 채팅 모델을 불러와 저장합니다. OpenAI는 `gpt-` 채팅 모델만(음성·실시간·이미지·검색 전용 제외), Gemini는 `generateContent`를 지원하는 `gemini-` 모델만 남깁니다. 공급자가 키를 거부하면(401·403, Gemini는 잘못된 키에 400 `API_KEY_INVALID`) `400 LLM_KEY_INVALID`로 연결하지 않습니다. 다시 연결할 때 목록 API가 실패하면 전에 불러온 목록과 고른 모델을 그대로 둡니다. Gemini 목록에서는 음성·이미지·실시간 모델(`tts`·`image`·`live`·`computer-use`)도 뺍니다. 목록 API가 없거나(GMS) 공급자에 닿지 못하면 코드 카탈로그(`credentials.CHAT_MODELS`, 이름은 GMS 가이드 2026-12-11 목록)를 씁니다. 모델 이름을 코드에 두는 곳은 이 카탈로그와 기본값(`LIGHT_MODELS`·`EMBEDDINGS`)뿐입니다.
    - **기본값**: 처음 연결한 공급자가 기본·라이트를 맡습니다(기본 GMS·Anthropic `claude-haiku-5-5`, OpenAI `gpt-6-luna`, Gemini `gemini-3.8-flash`, 라이트 GMS·Anthropic `claude-haiku-5-5`, OpenAI `gpt-6-luna`, Gemini `gemini-3.5-flash-lite`. 불러온 목록에 없으면 목록 첫째). 기본·라이트를 맡은 연결을 끊으면 남은 연결 가운데 먼저 연결한 공급자의 기본값으로 넘깁니다.
    - **임베딩**: 연결 가운데 임베딩이 되는 공급자를 GMS → Gemini → OpenAI 순으로 고릅니다(`text-embedding-3-small`은 한국어 검색 품질이 낮다는 보고, ADR 0001 §5.2). 임베딩이 되는 연결이 없으면(Anthropic만) 키워드 검색입니다. 연결을 바꿔 임베딩 모델이 달라지면 `reindex` Job으로 전체를 다시 색인합니다.
    - **구독 요금제(CLI 래퍼, ADR 0003)**: 구독은 키 대신 `subscription`(`claude`·`codex`)을 보내 연결합니다(저장되는 공급자 값은 `claude_cli`·`codex_cli`). 다른 연결과 똑같이 기본·라이트 모델을 맡을 수 있고, 맡으면 백엔드가 서버에 설치·로그인된 공식 CLI(`claude -p`, `codex exec`)를 서브프로세스로 실행합니다. 운영자가 `LLM_SUBSCRIPTION_CLIS`에 적은 것만 켜지고 기본은 꺼짐입니다(운영 서버에서는 끔: 여러 사용자에게 한 사람의 구독을 중계하는 것은 Anthropic 약관과 충돌). 연결할 때 `claude auth status`·`codex login status`로 로그인만 확인합니다. 실행은 끌 수 있는 도구와 사용자 설정을 끄고(Claude는 `--tools ""`·`--safe-mode`로 내장 도구 없음, Codex는 읽기 전용 샌드박스와 `--disable=shell_tool` 등. Codex의 `exec` 코드 모드·하위 에이전트는 끌 수 없어 남음), 빈 임시 디렉터리에서, 허용 목록의 환경변수만 넘겨 합니다(서버 비밀과 `ANTHROPIC_API_KEY`를 넘기지 않음). Codex는 연결할 때 `codex debug prompt-input`으로 도구 목록을 확인해, 막아야 할 도구가 보이거나 확인하지 못하면 연결하지 않습니다(`400 INVALID`). 운영자가 끈 구독 연결은 기본·라이트로 고를 수 없습니다. 임베딩이 없으므로 구독만 연결하면 검색은 키워드 경로입니다. 로그인 문제는 `LLM_KEY_INVALID`, 사용량 한도·시간 초과(600초)는 `503`입니다. 모델은 카탈로그만 씁니다: `claude_cli`가 `claude-haiku-5-5`·`claude-sonnet-5-5`·`claude-opus-5-5`, `codex_cli`가 `gpt-6-luna`·`gpt-6-sol`([미확인]).
      - `openai`: `gpt-6-luna`·`gpt-6-sol`·`gpt-5.4-mini`, 임베딩 `text-embedding-3-small`(`dimensions=768`)
      - `anthropic`: `claude-haiku-5-5`·`claude-sonnet-5-5`·`claude-opus-5-5`, 임베딩 없음(키워드 검색)
      - `gemini`: `gemini-3.8-flash`·`gemini-3.5-flash-lite`, 임베딩 `gemini-embedding-2`(`output_dimensionality=768`)
      - `gms`: `claude-haiku-5-5`·`claude-sonnet-5-5`·`gpt-6-luna`·`gemini-3.8-flash`, 임베딩 `gemini-embedding-2`. 모델 계열(`claude-`·`gpt-`·`gemini-`)로 GMS의 Anthropic·OpenAI·Gemini 경로를 고릅니다. GMS를 거친 OpenAI·Gemini 채팅 경로는 실제 호출 전이라 [미확인]입니다.
    - **공급자 인식**: 사용자는 공급자를 고르지 않고, 키 접두사로 정합니다(`S16` → gms, `sk-ant-` → anthropic, `AIza` → gemini, `sk-proj-`·`sk-svcacct-` → openai). GMS 키는 항상 `S16`으로 시작합니다(팀 확인, 2026-12-11). 그 밖의 접두사는 `400`입니다. 예전 형식 `sk-` OpenAI 키도 받지 않습니다. DeepSeek 같은 다른 서비스 키와 구분되지 않아, 잘못 인식하면 키가 OpenAI로 전송되기 때문입니다(프로젝트 키 `sk-proj-`를 쓰면 됨). 요청에 `provider`가 있어도 무시합니다. 키 확인은 연결할 때 모델 목록 요청이 겸합니다(GMS는 목록 API가 없어 확인하지 않음).
    - **온보딩 입력은 공급자마다 키 하나입니다.** 설정 화면은 LLM 키와 임베딩 키를 따로 받지 않습니다. 연결한 키로 채팅하고, 그 공급자에 임베딩 모델이 있으면(GMS·Gemini·OpenAI) 임베딩도 같은 키로 합니다. 서버 env도 `LLM_API_KEY` 하나이고, 등록한 키가 없을 때 쓰는 운영자 기본값이라 사용자에게 보이지 않습니다.
    - 주소는 늘 명시합니다(공식 주소 또는 GMS 경로). 비우면 SDK가 `OPENAI_BASE_URL`·`ANTHROPIC_BASE_URL` 같은 env를 읽어 키가 다른 곳으로 갈 수 있습니다.
    - **실행 중 오류**: 공급자가 키·권한·모델을 거부하면(401·403·404, Gemini의 400 포함) `400 LLM_KEY_INVALID`로 바꿉니다(Job이면 실패 사유). 등록 키를 복호화하지 못하면(예: `FERNET_KEY` 교체) 서버 키로 넘어가지 않고 같은 오류를 내며, 사용자는 키를 다시 등록합니다. `FERNET_KEY`가 없거나 형식이 틀리면 등록이 `500`입니다. 연결 실패·요청 한도·5xx는 그대로 `503`입니다.
    - **구조화 출력**: 기본은 공급자 네이티브 구조화 출력(`method="json_schema"`)입니다. 모델 프로필이 구조화 출력을 지원하지 않는다고 하면(설치된 langchain-anthropic에서는 `claude-haiku-5-5`) 도구 호출(`function_calling`)로 받습니다. Haiku 5.5가 이 경로로 통과하는지는 첫 실제 호출로 확인합니다 [미확인].
    - 서버에서 LangSmith 추적(`LANGSMITH_TRACING` 등)을 켜지 않습니다. 모델 객체와 프롬프트(개인 필기)가 외부 서비스로 올라갑니다.
  - **서버 기본 키(env)도 `LLM_API_KEY` 하나입니다.** 등록한 키가 없을 때 이 키를 등록 키와 같은 규칙(접두사 → 공급자·주소·임베딩)으로 씁니다. 공급자·주소·임베딩 키를 따로 적는 env(`LLM_PROVIDER`, `LLM_BASE_URL`, `EMBEDDING_PROVIDER`·`EMBEDDING_API_KEY`·`EMBEDDING_BASE_URL`)는 없습니다. **다른 파트(토픽 신규성 필터 T22, `search_rag`의 임베딩·RAG 답변 T16·T17)도 키를 따로 두지 않고 같은 키를 씁니다.** 개발 단계에서는 모두 같은 GMS 키를 쓰므로 모델 이름만 고르면 됩니다. 접두사를 모르는 키는 서버 키가 없는 것으로 봅니다(`GET /api/llm-settings/`의 `source`가 `none`).
    - 모델 이름만 고르는 env 세 개(모두 선택). 비우거나 그 키로 부를 수 없는 계열이면(예: Anthropic 키에 `gpt-`) 무시하고 공급자 기본값을 씁니다. GMS 키는 `claude-`·`gpt-`·`gemini-` 계열을 모두 부를 수 있고, 모델 계열에 맞는 GMS 경로로 보냅니다.
      - `LLM_MODEL`: 컴파일·Dreaming·RAG 답변. 기본은 카탈로그 첫째(GMS·Anthropic `claude-haiku-5-5`, OpenAI `gpt-6-luna`, Gemini `gemini-3.8-flash`).
      - `LLM_LIGHT_MODEL`: 경량 호출(토픽 신규성 필터 등). 기본은 GMS·Anthropic `claude-haiku-5-5`, OpenAI `gpt-6-luna`, Gemini `gemini-3.5-flash-lite`. 호출은 `wiki.llm.invoke_structured(messages, schema, light=True)`입니다.
      - 세 env는 서버 키에만 적용합니다. 사용자가 공급자를 연결하면 화면에서 고른 기본·라이트 모델과 위 임베딩 규칙을 씁니다.
      - `EMBEDDING_MODEL`: ES 색인·질의 임베딩. 기본은 GMS·Gemini `gemini-embedding-2`, OpenAI `text-embedding-3-small`. GMS 키면 `text-embedding-3-small`·`text-embedding-3-large`도 됩니다(GMS OpenAI 경로). 바꾸면 `python manage.py reindex_wiki`로 전체를 다시 색인합니다.
    - **SSAFY GMS**: 키 하나로 OpenAI·Anthropic·Gemini를 함께 쓸 수 있습니다. GMS 키(`S16`)면 등록 키든 서버 키든 코드가 모델 계열로 GMS 경로를 고르므로, 주소를 따로 적지 않습니다. anthropic은 `https://gms.ssafy.io/gmsapi/api.anthropic.com`, openai는 `https://gms.ssafy.io/gmsapi/api.openai.com/v1`, google_genai는 `https://gms.ssafy.io/gmsapi/generativelanguage.googleapis.com`입니다(GMS 가이드 https://gms.ssafy.io/web/guide, 2026-12-11 확인).
    - GMS는 Anthropic 경로에서 키를 `x-api-key` 헤더로만 읽는데, anthropic SDK 2.x는 `Authorization: Bearer`로 보냅니다. 그래서 anthropic 공급자를 공식 주소가 아닌 곳으로 보낼 때는 같은 키를 `x-api-key` 헤더에도 싣습니다(`backend/wiki/llm.py`). 이 헤더는 `default_headers`가 아니라 http 클라이언트(`anthropic.DefaultHttpxClient`)의 기본 헤더로 넣습니다. `default_headers`는 `repr`과 LangChain 직렬화에 평문으로 남기 때문입니다. 임베딩 클라이언트도 Anthropic 경로를 쓰게 되면 같은 처리가 필요합니다.
    - GMS는 팀당 크레딧 예산(가이드 기준 30,000, 12/11~12/24)에서 "사용 토큰 수 × 모델별 비용"만큼 차감합니다. 예를 들어 `claude-sonnet-5-5`는 입력·출력 토큰당 0.02·0.1, `claude-haiku-5-5`는 0.001·0.005, `gemini-embedding-2`는 입력 0.002입니다. 단위 해석은 [미확인]이므로 첫 실제 호출 뒤 `GET https://gms.ssafy.io/gmsapi/key-info`의 `usedCredit`으로 확인합니다.
    - 가이드에는 호출 메타데이터(상태·모델·크레딧·시간) 조회만 있고, 프롬프트·응답 내용의 보관 정책은 나와 있지 않습니다. 개인 Notion 필기를 보내기 전에 운영 담당자에게 확인합니다.
  - 임베딩: 연결이 있으면 위 우선순위로 고른 연결의 기본 임베딩을, 서버 키일 때만 `EMBEDDING_MODEL`을 씁니다. 벡터 차원수는 `EMBEDDING_DIM`(기본 `768`)입니다. 차원수는 ES 매핑과 일치해야 하므로 바꾸면 인덱스를 다시 만들고 전체를 재색인합니다.
    - `gemini-embedding-2`: 기본 3072차원이고 `output_dimensionality`로 128~3072 중 고릅니다(768·1536 권장, 줄인 벡터도 정규화되어 나옴). 입력 한도는 8,192토큰입니다. `task_type`을 받지 않으므로 질의는 `task: search result | query: {질문}`, 문서(위키 섹션)는 `title: {페이지 제목} > {소제목} | text: {본문}` 형식으로(§6.2) 텍스트에 넣고, 색인과 질의에 같은 형식을 씁니다(Google AI Studio 문서 기준). LangChain `GoogleGenerativeAIEmbeddings.embed_documents`는 기본으로 `task_type=RETRIEVAL_DOCUMENT`를 보내므로, 실제 키로 이 조합이 오류 없이 동작하는지 먼저 확인합니다 [미확인]. 문제가 되면 `google-genai` SDK의 `client.models.embed_content`를 직접 씁니다.
    - 무료 등급은 입력이 Google 제품 개선에 쓰입니다. 개인 필기를 보내지 않으려면 결제를 연결한 유료 등급을 씁니다(입력 100만 토큰당 $0.20).
    - 로컬 임베딩(Plan B)은 지금 설정으로 고를 수 없습니다. 팀이 Plan B를 적용하기로 하면 `credentials.embedding_config()`에 로컬 공급자를 더합니다. 호출부(`search_wiki`·`reindex_wiki_page`)는 바뀌지 않습니다.
    - 임베딩 클라이언트는 `wiki.credentials.embedding_config()`가 돌려준 `ModelConfig`의 `embedding_kwargs()`를 `init_embeddings(**kwargs)`에 그대로 넘겨 만듭니다. 키·주소와 공급자별 차원 인자(openai `dimensions`, google_genai `output_dimensionality`)가 맞춰져 있습니다. google_genai에 `dimensions`를 주면 오류 없이 버려져 3072차원이 나옵니다. 키는 늘 직접 넘기므로 환경의 `GOOGLE_API_KEY`를 몰래 쓰지 않습니다. GMS 가이드는 임베딩 차원 지정(`output_dimensionality`·`dimensions`)이 그대로 전달되는지 적지 않았으므로, 첫 호출에서 벡터 길이가 `EMBEDDING_DIM`과 같은지 확인합니다 [미확인].
    - **임베딩을 만들 수 없을 때**(`embedding_config()`가 `None`이거나 호출이 실패할 때) `search_rag`는 예외를 올리지 않고 키워드 검색으로 내려갑니다. `reindex_wiki_page`는 `embedding` 없이 텍스트 필드만 색인하고, `search_wiki(mode="hybrid")`는 `keyword` 결과를 돌려주며 경고 로그를 남깁니다. `mode="vector"`만 오류를 냅니다(평가용 모드라 조용히 바꾸지 않음). `embedding_config()`는 연결 가운데 임베딩이 되는 공급자(GMS·Gemini·OpenAI)가 없을 때(예: Anthropic만 연결)와, 연결도 서버 키도 없을 때 `None`입니다. 연결로 임베딩을 못 만들 때 서버 키로 넘어가지 않습니다. 자기 키를 등록한 사용자의 노트를 서버 공급자로 보내지 않기 위해서입니다. 그래서 Anthropic 키를 등록한 구성에서는 키워드 검색이 장애 대응이 아니라 정상 구성입니다. 10문항 평가(§4)는 임베딩이 되는 구성(GMS·Gemini·OpenAI 키)을 고정한 채 돌리고, 평가 전에 `embedding`이 있는 섹션 수가 전체 섹션 수와 같은지 확인합니다. 임베딩 모델이 바뀌면(키 등록·해제) 백엔드가 `reindex` Job으로 전체를 다시 색인합니다.
- **배치 실패 알림**: DAG task가 재시도까지 실패하면 `on_failure_callback`이 `ALERT_WEBHOOK_URL`(Slack·Discord incoming webhook)로 DAG·task 이름, 실행 ID, 예외 요약을 보냅니다. URL이 비어 있으면 보내지 않고, 알림 전송 실패는 DAG 결과를 바꾸지 않습니다.
- **내부 엔드포인트 인증**: Airflow는 `X-Internal-Token` 헤더에 `INTERNAL_API_TOKEN` 값을 실어 호출하고, 백엔드는 값이 다르거나 `INTERNAL_API_TOKEN`이 비어 있으면 `401`(`UNAUTHORIZED`, `유효한 내부 인증 토큰이 필요합니다.`)을 반환합니다. 사용자 인증(`DEV_BYPASS_AUTH`, Bearer 토큰)과 상관없이 토큰을 요구합니다. DAG가 Job 결과를 확인할 수 있도록 `GET /api/jobs/{job_id}/`는 사용자 인증 또는 이 토큰을 받습니다. `DJANGO_DEBUG`가 꺼진 운영에서 `INTERNAL_API_TOKEN`이나 `DJANGO_SECRET_KEY`가 `.env.example`의 자리표시자(`replace-me`, `replace-me-with-a-secure-secret-key`) 그대로면 서버가 기동하지 않습니다(`ImproperlyConfigured`). 누구나 아는 값이라 내부 API와 세션 서명이 열리기 때문입니다. 같은 이유로 `DJANGO_DEBUG`가 꺼져 있는데 `DEV_BYPASS_AUTH=true`여도 기동하지 않습니다.
- **사용자 인증(Google OAuth, T14)**: 프론트엔드가 Google 인가 화면(`response_type=code`, `scope=openid email profile`)으로 보내고, 돌아온 `code`와 `redirect_uri`를 `POST /api/auth/google/`로 넘깁니다. 백엔드는 `GOOGLE_OAUTH_CLIENT_ID`·`GOOGLE_OAUTH_CLIENT_SECRET`으로 Google 토큰 엔드포인트에서 코드를 교환하고(10초), ID 토큰의 `iss`·`aud`·`exp`·`email_verified`를 확인합니다. 이메일이 `AUTH_ALLOWED_EMAILS`(쉼표 구분, 대소문자 무시)에 없으면 `403 FORBIDDEN`이고, 목록이 비면 아무도 로그인하지 못합니다. Google 장애·시간 초과·클라이언트 미설정은 `503 SERVICE_UNAVAILABLE`이고, 문구는 `Google 로그인 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.`입니다. 발급 토큰은 JWT가 아니라 `django.core.signing`으로 서명한 토큰이고 12시간(`expires_in: 43200`) 유효합니다. API는 `Authorization: Bearer <access_token>`으로 부릅니다. 요청마다 서명·만료와 허용 목록을 다시 확인하므로, 목록에서 이메일을 지우면 발급한 토큰도 바로 `401`입니다. Google 토큰은 저장하지 않고, 코드·토큰·보안 비밀은 로그에 남기지 않습니다. `DEV_BYPASS_AUTH=true`면 토큰 없이 `demo@local`로 인증됩니다.

### 공용 백엔드 기반
세 앱(`collector`, `wiki`, `search_rag`)이 함께 쓰는 기반입니다. 관리자는 홍석진입니다.

| 경로 | 내용 | 부르는 쪽 |
| --- | --- | --- |
| `backend/config/authentication.py` | `DevBypassAuthentication`: `DEV_BYPASS_AUTH=true`면 `demo@local` 사용자를 인증(없으면 생성), 아니면 아무도 인증하지 않음. `authenticate_header`는 `Bearer`라 미인증은 `401` | `config/settings.py`의 `DEFAULT_AUTHENTICATION_CLASSES` (기본 권한 `IsAuthenticated`) |
| `backend/config/exceptions.py` | `api_exception_handler`: 모든 에러 응답을 `{"error_code", "message", "detail"}`로 변환. `ApiError`: 도메인 에러가 상속하는 기반 클래스 (`docs/CONVENTIONS.md` §3) | `config/settings.py`의 `EXCEPTION_HANDLER` |
| `backend/config/authentication.py` | `InternalTokenRequired`: 내부 엔드포인트 permission (토큰이 없으면 위 `401`). `HasInternalToken`: `IsAuthenticated \| HasInternalToken`처럼 사용자 인증의 대안으로 쓰는 permission | `/api/internal/...` 뷰의 `permission_classes` (T15, T22) |
| `backend/wiki/jobs.py` | `start_job`: 비동기 Job 실행. `start_job_once`: 같은 `job_type`·`input_hash`의 대기·실행 중 Job이 있으면 그것을, 없으면 새 Job을 돌려줌(advisory lock으로 동시 요청도 하나만 생성, 10분 넘게 `queued`이거나 2시간 넘게 `running`인 Job은 버려진 것으로 보고 `failed`로 정리) | `202`로 응답하는 엔드포인트 (T05, T09, T15, T22) |
| `GET /api/jobs/{job_id}/` | Job 상태 조회 (§7.2) | 프론트엔드 폴링 |
| `backend/wiki/credentials.py` | `chat_config(light=False)`·`embedding_config()`: 사용자가 연결한 공급자가 있으면 기본·라이트·임베딩을 맡은 연결로, 없으면 서버 키(env)로 `ModelConfig`(공급자·모델·키·주소·차원)를 만듦. `embedding_config()`가 `None`이면 키워드 검색. `ModelConfig.embedding_kwargs()`는 `init_embeddings(**kwargs)`에 그대로 넘길 값. 이 모듈은 `search_rag.contracts`를 import하지 않음(순환 방지) | `wiki/llm.py`, `search_rag`(임베딩 생성, T16). RAG 답변 LLM은 `wiki.llm.invoke_structured`를 재사용 |
| `backend/wiki/llm.py` | `invoke_structured(messages, schema, *, light=False)`: 같은 키(등록 키, 없으면 `LLM_API_KEY`)로 구조화 출력을 부름. `light=True`면 `LLM_LIGHT_MODEL`. GMS 헤더 처리와 오류 변환(`LLM_KEY_INVALID`·`503`·`LLM_OUTPUT_INVALID`)을 포함하므로 다른 파트는 LLM 클라이언트를 따로 만들지 않음 | 컴파일·Dreaming·스키마 대화, 토픽 신규성 필터(T22, `light=True`), RAG 답변(T17) |

```python
# wiki/jobs.py
def start_job(job_type: str, input_hash: str, func: Callable[[], dict | None]) -> Job: ...
```

- `start_job`은 `Job(status="queued")`을 만들어 돌려주고, 트랜잭션 커밋 뒤 `ThreadPoolExecutor` 스레드에서 `func`를 실행합니다. 시작하면 `running`·`started_at`, 끝나면 `succeeded`·`result_summary`(=`func`의 반환값) 또는 `failed`·`error_message`, 그리고 `finished_at`을 기록합니다.
- `func`가 예외를 내면 `error_message`에는 `INTERNAL_ERROR: 작업 중 오류가 발생했습니다.`만 기록하고 예외 문구는 남기지 않습니다. 단, `ApiError`를 상속한 도메인 에러(예: `CITATION_VERIFICATION_FAILED`, `NOTION_AUTH_ERROR`)는 그 클래스에 고정된 `<DEFAULT_CODE 대문자>: <default_detail>`을 기록합니다. 예외 인스턴스에 넘긴 문구·`detail`은 쓰지 않으므로 자격 정보가 섞이지 않습니다.
- `input_hash`는 호출하는 쪽이 만든 64자 이하의 문자열입니다(`docs/DB_SPEC.md` §10). 토큰 같은 자격 정보를 재료로 쓰지 않습니다.
- 인증 클래스와 에러 응답 변환은 `settings.py`가 연결하므로 View가 따로 부르지 않습니다.
- MVP 2(T14)의 인증 클래스 `collector.auth.authentication.BearerTokenAuthentication`은 `collector/auth/`에 있고, `config/settings.py`의 `DEFAULT_AUTHENTICATION_CLASSES`에서 `DevBypassAuthentication` 다음에 둡니다(`AGENTS.md` §4).

### 목표 구조(로컬 실행)

개인 원문의 수집·저장·검색·Compile·Dreaming은 사용자 PC의 로컬 엔진에서 돌립니다(Local-first 실행). Azure에는 공용 토픽 수집, 사용자 계정 인증·관리, 업데이트 배포만 둡니다. 개인 문서를 Azure로 올려 작업을 대신 실행하는 경로는 만들지 않습니다. 결정 근거는 `docs/adr/0004-local-first-execution.md`, 용어는 `GLOSSARY.md`입니다.

```text
                 Azure Cloud
        ┌─────────────────────────┐
        │ 공용 토픽 수집           │
        │ 사용자 계정 인증 및 관리 │
        │ 업데이트 배포           │
        └────────────┬────────────┘
                     │
        ┌────────────▼────────────┐
        │ Local Wikify Engine     │
        │                         │
        │ 원문 수집 모듈          │
        │ ├─ Notion               │
        │ ├─ 뉴스 및 논문         │
        │ └─ Local Folder         │
        │          ↓              │
        │ LLM API Backend         │
        │ ├─ Compile              │
        │ ├─ Dreaming             │
        │ └─ Citation Validation  │
        │          ↓              │
        │ PostgreSQL + ES         │
        │          ↓              │
        │ ├─ RAG Chatbot          │
        │ └─ Markdown Editor      │
        └────────────┬────────────┘
                     │
              Vue Web Frontend
                     │
              Desktop WebView
                 (향후)
```

**Local-first의 뜻**

| 항목 | 기준 |
| --- | --- |
| 실행 위치 | 사용자 PC |
| 데이터 기준 | PostgreSQL (단일 진실 공급원) |
| 검색 색인 | Elasticsearch (언제든 다시 만들 수 있는 파생 색인) |
| 배치 실행 | Airflow |
| 사용자 인터페이스 | Vue 웹 |
| 원문 입력 | Markdown과 외부 수집 모듈 |

SQLite로 바꾸거나 Markdown 파일을 DB로 쓰는 방향은 포함하지 않습니다. Markdown 파일은 입력과 선택적 출력 형식으로만 씁니다. 원문 버전과 위키 승인본의 기준은 로컬 PostgreSQL입니다.

**실행 등급**: 사용자 PC의 하드웨어에 맞춰 `Lite`, `Standard`, `Advance` 세 등급을 둡니다. 세 등급 모두 같은 위키·출처 정책을 씁니다. 등급별 하드웨어 기준과 모델은 성능 측정 뒤 확정합니다.

**Dreaming**: Dreaming은 모든 실행 등급에서 Local 단일 모드입니다. 로컬 문서(`local_file`)를 Dreaming 대상으로 고르는 규칙은 §8.2에 있습니다.

---

## 6. 데이터 모델 (PostgreSQL 13개 테이블 + ES 1개 인덱스)

### 6.1 앱별 모델 배치

컬럼·타입·제약조건은 `docs/DB_SPEC.md`가 기준이며 여기서는 어느 앱에 두는지만 정합니다.

| 앱 (소유) | 모델 → 테이블 |
| --- | --- |
| `collector` (최수빈) | `Topic` → `topic`, `SourceDocument` → `source_document`, `SourceVersion` → `source_version` *(불변)*, `SourceChunk` → `source_chunk` |
| `wiki` (홍석진) | `WikiSchema` → `wiki_schema`, `WikiPage` → `wiki_page`, `WikiVersion` → `wiki_version` *(불변)*, `WikiCitation` → `wiki_citation`, `WikiRelation` → `wiki_relation`, `Proposal` → `proposal`, `Job` → `job`, `LlmCredential` → `llm_credential` |
| `search_rag` (김혜현) | `ChatLog` → `chat_log` |

- 테이블명은 Django 기본값(`<app>_<model>`)이 아니라 위 이름을 `Meta.db_table`로 지정합니다.
- 앱 사이 FK(`wiki_citation.source_chunk_id` → `collector.SourceChunk` 등)는 문자열 참조(`"collector.SourceChunk"`)로 선언해 순환 import를 피합니다.

### 6.2 Elasticsearch 인덱스: `wiki_sections`
- 문서 단위: 최신 `WikiPage`의 소제목(H2/H3) 섹션 1개 = ES 문서 1건
- 매핑 필드:
  - `wiki_page_id` (`keyword`)
  - `version_id` (`keyword`)
  - `section_title` (`text`, Nori 분석기)
  - `content` (`text`, Nori 분석기)
  - `embedding` (`dense_vector`, dims=`EMBEDDING_DIM`, similarity=`cosine`)
  - `citations` (`object` 배열: `source_chunk_id`, `quote_text`, `original_url`, `collected_at`)
- 선택 필드 `page_title`(`text`, Nori): BM25에서 페이지 제목에 가중치를 줄 때만 둡니다. 반환 필드는 바뀌지 않습니다.
- `search_wiki`의 반환 항목은 이 필드명을 그대로 씁니다(`backend/search_rag/contracts.py`).
- **색인 텍스트 정리**: `content`와 임베딩 입력에서는 본문의 출처 마커 `[n]`을 지우고, 내부 링크 `[[slug|표시제목]]`은 표시제목만 남깁니다. 반환 `citations`는 그대로 둡니다. 임베딩 입력은 `title: {페이지 제목} > {소제목} | text: {정리한 본문}`이고, 질의는 `task: search result | query: {질문}`입니다(§5 `gemini-embedding-2`).
- **반환 `score`의 의미**: `keyword`는 BM25 `_score`, `vector`는 cosine `_score`, `hybrid`는 결합 점수입니다. 결합 점수는 순서를 정하는 데만 쓰고 보류 판정에는 쓰지 않습니다(§7.3). RRF 점수는 순위에서 나오므로 질문과 상관없이 1위 점수가 같기 때문입니다.
- **결합 방식**: 자체 관리형 ES의 Basic 라이선스에서 되는 방법을 씁니다. (a) 한 요청에 `query`와 `knn`을 함께 넣고 boost로 가중하거나, (b) BM25 top-N과 kNN top-N을 따로 질의해 앱에서 RRF(k=60)로 합칩니다. `rrf` retriever가 8.15.3 Basic에서 막히는지는 [미확인]입니다.
- 이 설계(위키 섹션 대상 하이브리드, 임베딩은 보조)를 고른 이유, 검토한 대안, 보류 판정 보완안과 평가 설계는 `docs/adr/0001-wiki-retrieval-design.md`에 있습니다.

---

## 7. 핵심 REST API 명세 (`snake_case`)

경로·메서드는 이 표가 기준입니다. 에러 응답 포맷과 에러 코드는 `docs/CONVENTIONS.md` §3, 요청/응답 예시 JSON은 `docs/contracts/`에 둡니다.

### 7.1 인증 및 수집 (`collector/`)
| Method | Endpoint | 설명 | 비고 |
| --- | --- | --- | --- |
| `POST` | `/api/auth/google/` | Google OAuth 코드 검증 및 접근 토큰(Bearer, 12시간) 발급 | MVP 2 (MVP 1은 `DEV_BYPASS_AUTH`). 잘못된 코드·Google 4xx·ID 토큰 클레임 불일치는 `401 UNAUTHORIZED`, 허용 목록 밖 이메일은 `403 FORBIDDEN`, Google 장애·시간 초과·클라이언트 미설정은 `503` |
| `POST` | `/api/sources/notion/` | Notion 토큰·페이지 등록 및 수집 시작 | 동기 preflight(`GET /v1/pages/{page_id}`) 후 `401/403/404`는 `400 NOTION_AUTH_ERROR`, 상위 장애·타임아웃·429는 `502 NOTION_UPSTREAM_ERROR`, 통과 시 `202` + `job_id` |
| `POST` | `/api/sources/upload/` | URL·PDF·텍스트 단건 입력 | 요청 시점 제한 추출·LF `content_hash` precheck로 기존 중복은 `409 DUPLICATE_SOURCE`(`detail.document_id`), 신규/수정본은 `202` + `job_id`(동시 레이스 중복 Job은 `succeeded` + `versions_created: 0`으로 멱등 종료). PDF는 `multipart/form-data`로 보내고 폼 필드는 `source_type="pdf"`, `title`, `file` |
| `GET` | `/api/sources/` | 수집된 원문 목록 조회 | |
| `GET` | `/api/sources/local-folders/` | 서버에 등록된 허용 폴더 목록 조회 | 요청 없음. `200 {"results": [{"id": "inbox", "name": "inbox"}]}`. 꺼져 있으면 `{"results": []}`. 페이지네이션 없음. 경로는 싣지 않음 |
| `POST` | `/api/sources/local/` | 허용 폴더 한 개의 Markdown 가져오기 시작 | 요청 `{"folder_id": "inbox"}`. `202` + `job_id`(`job_id`, `job_type`, `status`). 같은 폴더의 가져오기가 대기·실행 중이면 새 Job을 만들지 않고 그 Job을 돌려줌(`start_job_once`). 등록되지 않은 ID, 경로 문자열, 꺼진 상태는 `400 INVALID_SOURCE_INPUT`(`등록되지 않은 로컬 폴더입니다.`, `detail: {}`)이고 입력값을 응답에 되싣지 않음. `folder_id`가 없거나 64자를 넘으면 DRF 검증 오류 `400` |
| `GET` | `/api/chunks/{chunk_id}/` | 출처 `[1]` 팝오버용 원문 스니펫·원본 URL 조회 | `version_collected_at`은 청크가 속한 원문 버전의 수집 시각(`source_version.created_at`, FR-10 "수집 당시 날짜"), `document.collected_at`은 문서 최초 수집 시각. `version_no`는 청크가 속한 원문 버전 번호(`source_version.version_no`, 정수) |
| `GET/POST` | `/api/topics/` | 관심 토픽 목록 조회·등록 | MVP 3. 목록은 등록순(`created_at`, `id`). 같은 `(keyword, channel)`은 `409 DUPLICATE_TOPIC` |
| `DELETE` | `/api/topics/{topic_id}/` | 관심 토픽 삭제 | MVP 3 |
| `POST` | `/api/internal/topics/collect/` | Airflow 전용 토픽 자율 수집 트리거 | `X-Internal-Token` 필수 |

#### 로컬 폴더 수집 (`local_file`)

허용 폴더의 Markdown 파일을 원문으로 가져옵니다. 사용자와 클라이언트는 경로가 아니라 폴더 ID로만 가리킵니다. 두 엔드포인트의 인증은 기본값(`DEFAULT_PERMISSION_CLASSES`)을 따르고 `AllowAny`를 붙이지 않습니다. 새 오류 코드는 없습니다.

- **설정** (`backend/config/settings.py`):

  ```python
  # 로컬 폴더 수집 (docs/SPEC.md §7.1). "<폴더ID>=<컨테이너 안 절대 경로>"를 쉼표로 잇는다. 비우면 꺼짐
  LOCAL_SOURCE_ROOTS: dict[str, str]          # 예: {"inbox": "/data/wikify/inbox"}. 입력 순서 유지
  LOCAL_SOURCE_MAX_FILES = 100                # 한 번의 가져오기에서 읽을 파일 수 상한
  LOCAL_SOURCE_MAX_TOTAL_BYTES = 20 * 1024 * 1024  # 한 번의 가져오기에서 읽을 합계 바이트 상한
  ```

  - 환경 변수 형식은 `LOCAL_SOURCE_ROOTS=inbox=/data/wikify/inbox`입니다. 폴더 ID는 `^[a-z0-9][a-z0-9_-]{0,31}$`이고 경로는 절대 경로입니다.
  - 형식이 틀리면 기동할 때 `ImproperlyConfigured`를 냅니다. 메시지에는 경로 값을 넣지 않고 몇 번째 항목이 틀렸는지만 적습니다.
  - 파일당 상한은 `collector.ingest.extractors.MAX_TEXT_BYTES`(1MiB)를 씁니다.
  - 기능을 켜는 것은 `.env`의 `LOCAL_SOURCE_ROOTS`입니다. 호스트 폴더는 `infra/docker-compose.yml`이 `backend`의 `/data/wikify/inbox`에 읽기 전용으로 마운트합니다(호스트 경로 `WIKIFY_INBOX_DIR`, 기본 `../wikify/inbox`). 마운트만으로는 켜지지 않습니다.
- **수집 엔진** (`backend/collector/ingest/local_folder.py`):

  ```python
  @dataclass(frozen=True)
  class LocalFolder:
      id: str      # 폴더 ID. API에 나가는 유일한 식별자
      name: str    # 표시 이름. 지금은 id와 같다
      root: str    # 절대 경로. API 응답·Job·로그에 절대 싣지 않는다

  def allowed_folders() -> list[LocalFolder]: ...
      # settings.LOCAL_SOURCE_ROOTS 순서. 비어 있으면 []

  def get_folder(folder_id: str) -> LocalFolder: ...
      # 없으면 InvalidSourceInputError("등록되지 않은 로컬 폴더입니다.")

  def collect_local_folder(folder: LocalFolder) -> dict: ...
      # 폴더를 한 번 훑어 수집하고 result_summary(docs/DB_SPEC.md §10)를 돌려준다. Job 함수로 쓰인다
  ```

  서비스 `collector.services.start_local_folder_collect(*, folder_id: str) -> Job`은 `get_folder`로 폴더를 찾고(없으면 `400 INVALID_SOURCE_INPUT`), `compute_job_input_hash(SourceDocument.SourceType.LOCAL_FILE, folder.id)`를 키로 `start_job_once(Job.JobType.COLLECT, ...)`를 부릅니다. 같은 폴더의 가져오기가 대기·실행 중이면 그 Job을 돌려줘 같은 파일의 동시 저장을 막습니다.
- **파일 정체성**:
  - `relative_path`는 허용 루트 기준 상대 경로를 POSIX 구분자(`/`)로 쓰고 Unicode NFC로 정규화한 문자열입니다(macOS는 파일 이름을 NFD로 줍니다).
  - `external_id = "local:" + sha256(f"{folder.id}/{relative_path}".encode("utf-8")).hexdigest()`. 길이는 70자로 고정입니다(`docs/DB_SPEC.md` §2).
  - `title = relative_path`(최상위 파일이면 파일명, 하위 폴더면 `notes/a.md`), `original_url = None`.
  - `metadata_json = {"folder_id": ..., "relative_path": ..., "chunk_count": n}`. 절대 경로는 넣지 않습니다.
  - 본문은 `normalize_newlines`·`compute_content_hash`·`split_paragraphs_to_chunks`로 만듭니다(`extract_text_source`와 같은 규칙). `source_type`만 `local_file`입니다.
- **분류 규칙**: 탐색 항목 하나는 정확히 한 결과를 받고, 위에서부터 처음 맞는 규칙을 씁니다.

  | 순서 | 판정 | 결과 | 사유 코드 |
  |---|---|---|---|
  | 1 | 심볼릭 링크(파일이든 디렉터리든, 가리키는 곳과 상관없이) | 제외 | `symlink` |
  | 2 | 이름(파일·디렉터리)이 UTF-8로 디코딩되지 않음(디렉터리면 안으로 내려가지 않는다) | 제외 | `invalid_name` |
  | 3 | 이름이 `.`으로 시작(파일, 디렉터리. 숨김 디렉터리 안으로는 내려가지 않는다) | 제외 | `hidden` |
  | 4 | 일반 파일도 디렉터리도 아님 | 제외 | `not_regular_file` |
  | 5 | 확장자가 `.md`가 아님(대소문자 무시) | 제외 | `not_markdown` |
  | 6 | 크기(`lstat`)가 1MiB 초과 | 제외 | `too_large` |
  | 7 | 1~6을 통과한 파일 가운데 `relative_path`(NFC)가 같은 파일이 둘 이상임. 그 파일 모두를 내용을 읽기 전에, 정렬·상한(8)보다 먼저 판정한다 | 제외 | `name_conflict` |
  | 8 | 1~7을 통과한 파일을 `relative_path` 오름차순으로 정렬해, 앞에서부터 개수 100개와 합계 20MiB 안에 드는 동안 받는다. 처음으로 넘는 파일부터 뒤는 모두 | 제외 | `scan_limit` |
  | 9 | `os.open(..., O_RDONLY \| O_NOFOLLOW)`로 열고 읽는 중 오류. 열린 파일이 일반 파일이 아니거나 1MiB를 넘거나, 실제 경로가 허용 루트 밖인 경우도 포함 | 실패 | `read_error` |
  | 10 | `utf-8-sig` strict로 디코딩되지 않음 | 실패 | `not_utf8` |
  | 11 | 줄바꿈 정규화 뒤 공백뿐임 | 실패 | `empty` |
  | 12 | 같은 `(local_file, external_id)` 문서가 없음 → 저장 | 신규 | |
  | 13 | 문서의 최신 버전 `content_hash`와 같음 | 변경 없음 | |
  | 14 | 최신이 아닌 과거 버전 중 같은 `content_hash`가 있음. 저장하지 않는다 | 복원(미지원) | `restored_unsupported` |
  | 15 | 그 밖 → 저장(새 `version_no`) | 변경 | |
  | 16 | 12·15의 저장에서 예외 | 실패 | `save_error` |

  - "탐색 항목"은 허용 루트 아래에서 만난 파일 항목, 그리고 내려가지 않은 디렉터리(심볼릭 링크·UTF-8이 아닌 이름·숨김) 하나하나입니다. 일반 디렉터리는 항목으로 세지 않고 안으로 내려갑니다.
  - 이름 충돌(규칙 7)로 제외된 경로에 이미 수집된 문서가 있어도 그 문서와 버전은 바꾸지 않습니다.
  - 이름이 UTF-8로 디코딩되지 않는 항목(규칙 2)은 `issues`의 `relative_path`에 깨진 바이트를 대체 문자(U+FFFD)로 바꿔 싣습니다.
  - 저장은 `save_source_version(draft)`가 파일마다 자기 트랜잭션으로 합니다. 한 파일이 실패해도 다른 파일은 계속합니다.
  - 이 모듈은 파일마다 로그를 남기지 않습니다. 예외가 나면 `type(exc).__name__`과 사유 코드만 남기고, 경로·본문·예외 문구는 남기지 않습니다(예외 문구에 경로가 들어 있을 수 있음, 예: `OSError`).

### 7.2 스키마 · 컴파일 · 위키 · Dreaming (`wiki/`)
| Method | Endpoint | 설명 | 비고 |
| --- | --- | --- | --- |
| `GET` | `/api/schemas/` | 스키마 목록 조회 | `created_at`, `id` 오름차순 |
| `POST` | `/api/schemas/` | 새 스키마 생성 | `201` · MVP 2 (T18). `revision`은 같은 `name`의 최대값 + 1(처음이면 1, 같은 이름의 동시 생성은 이름별 advisory lock으로 직렬화). `rules_json`이 §8.3 규칙을 어기면 `400` |
| `POST` | `/api/schemas/chat/` | LLM 대화형 커스텀 스키마 생성·수정 | MVP 2. 요청 `{schema_id?, message}`. 턴마다 `mode=chat` 행을 새로 만들고 기준 스키마는 바꾸지 않음. `schema_id`가 있으면 그 이름으로 revision + 1, 없으면 LLM이 지은 이름. LLM 규칙이 2회 연속 §8.3을 어기면 `502 LLM_OUTPUT_INVALID` |
| `POST` | `/api/wiki/compile/` | 선택 원문 + 스키마 기반 비동기 컴파일 시작 | `202` + `job_id`. 같은 입력(스키마·원문 최신 버전·모델)의 Job이 대기·실행 중이면 그 `job_id`를 돌려줌. 없는 스키마·청크 없는 원문은 `400` |
| `GET` | `/api/jobs/{job_id}/` | 비동기 작업 상태 및 `result_summary` 폴링 | 2~3초 간격. 사용자 인증 또는 `X-Internal-Token`(DAG용) |
| `GET/PATCH` | `/api/llm-settings/` | 연결한 공급자 목록과 기본·라이트·임베딩 선택 / 기본·라이트 모델 고르기 (FR-21) | 사용자 인증만(내부 토큰 불가, 아래 둘도 같음). 응답은 `source`(`user`·`server`·`none`)·`providers`(`provider`·`key_hint`·`models`·`embedding_model`)·`main`·`light`·`embedding`(`{provider, model}` 또는 `null`)·`reindex_job_id`이고 키 원문·암호문은 없음. `key_hint`는 16자 이상 키의 끝 4자. `PATCH {main?: {provider, model}, light?: {provider, model}}`는 연결한 공급자의 모델 목록 안에서만 고름(아니면 `400 INVALID`, 연결이 없으면 `404`) |
| `POST` | `/api/llm-settings/providers/` | 공급자 연결(BYOK·구독 CLI) | `{api_key}` 또는 구독 요금제 `{subscription: "claude" | "codex"}` 중 하나(둘 다 보내면 `400`). 구독은 로그인 상태만 확인(15초)하고, 켜지 않은 구독이나 도구를 끌 수 없는 Codex는 `400 INVALID`, 로그인이 안 됐으면 `400 LLM_KEY_INVALID`. API 키는 공급자는 키 접두사로 정하고, 같은 공급자는 키만 교체. 그 공급자의 모델 목록 API를 한 번 부름(5초, 리다이렉트 안 따름) 뒤 동기 `200`(응답은 위 `GET`과 같은 모양). 지원하지 않는 키 형식은 `400 INVALID`, 공급자가 키를 거부하면(401·403, Gemini 400) `400 LLM_KEY_INVALID`. 임베딩 모델이 바뀌면 `reindex` Job을 시작하고 그 id를 `reindex_job_id`에 담음 |
| `DELETE` | `/api/llm-settings/providers/{provider}/` | 공급자 연결 해제 | 그 연결이 맡던 기본·라이트는 남은 연결로 넘김(응답은 `GET`과 같은 모양, 재색인 규칙 같음). 연결하지 않은 공급자는 `404` |
| `GET` | `/api/wiki/pages/` | 위키 문서 목록 및 승인 대기 `proposal` 건수 | `title`, `id` 오름차순 |
| `GET/PUT` | `/api/wiki/pages/{page_id}/` | 위키 상세 조회(출처 포함) / 직접 편집 저장 | `base_version_no` 불일치 시 `409`(`detail`은 `current_version_no`, `latest_version_id`, `latest_body_md`), 저장 시 `user_edited=True` + 재색인 |
| `GET` | `/api/wiki/pages/{page_id}/versions/` | 버전 목록, Diff 비교, 이슈 변천사 타임라인 | MVP 2~3. `version_no` 내림차순. Diff는 서버가 계산하지 않고 프론트엔드가 두 버전의 `body_md`로 만듦. 타임라인용 `sources`는 그 버전에서 **새로** 인용된 원문 버전 목록(`document_id`, `title`, `original_url`, `collected_at`=인용한 `SourceVersion`의 생성 시각, 날짜순)이며, 직전 버전에도 있던 원문은 넣지 않음 |
| `POST` | `/api/wiki/pages/{page_id}/rollback/` | 특정 `version_no`로 되돌리기 | 새 버전 생성 + 재색인(대상 내용이 현재와 같아도 `rollback` 버전을 남김). 대상 버전의 본문·문장·출처·관계·`category`를 복사하고 `change_summary`는 `버전 N(으)로 되돌리기`(숫자 끝자리 0·3·6이면 으로). `user_edited`는 대상 버전이 `author_type=user`이거나 `user_edited` 문장이 있으면 `true`, 아니면 `false`. 없는 버전은 `404` |
| `GET` | `/api/proposals/` | 승인 대기 제안 목록 | `pending`만, 기준 버전이 최근인 순서 |
| `POST` | `/api/proposals/{proposal_id}/decision/` | 제안 `accept` 또는 `reject` | `accept` 시 새 버전(`author_type=proposal_accept`, `change_summary`는 `candidate_json.change_summary`) + 재색인. `candidate_json.op`대로 문장을 바꾸거나(`replace`) 지우거나(`delete`) 소제목 끝에 붙임(`add`). 대상 문장이 제안 당시와 다르면(공백 하나라도) `409 VERSION_CONFLICT`, 이미 처리된 제안은 `409 PROPOSAL_NOT_PENDING`. `reject` 응답의 `new_version_no`는 `null` |
| `GET` | `/api/briefing/latest/` | 최근 야간 Dreaming 모닝 브리핑 요약 | 최근 성공한 Dreaming Job의 `result_summary`(3키만)와 `wiki_version_ids`로 만든 `updated_pages`. `pending_proposal_count`는 현재 전체 대기 건수. Dreaming 이력이 없으면 `200`에 `job_id`·`finished_at`·`result_summary`는 `null`, `updated_pages`는 `[]` |
| `POST` | `/api/internal/dreaming/run/` | Airflow 전용 Dreaming 실행 트리거 | `X-Internal-Token` 필수. 대기·실행 중인 Dreaming Job이 있으면 그 `job_id`를 돌려줌 |

### 7.3 검색 및 RAG 챗봇 (`search_rag/`)
| Method | Endpoint | 설명 | 비고 |
| --- | --- | --- | --- |
| `POST` | `/api/chat/` | 하이브리드 검색 기반 RAG 질문·답변 생성 | `retrieval_mode` 파라미터 지원(평가용). 보류 판정은 아래 두 관문을 따름 |
| `GET` | `/api/chat/logs/` | 최근 대화 이력 조회 | 답변·보류한 질문 모두, `created_at` 내림차순 |

**근거 부족 보류** (`AGENTS.md` §7.6, 근거는 `docs/adr/0001-wiki-retrieval-design.md` §6.1)
- 1차 관문(검색 점수): `keyword`는 결과가 0건이거나 최상위 BM25 `_score`가 `RAG_SCORE_THRESHOLD_KEYWORD` 미만이면 보류합니다. `vector`는 최상위 cosine `_score`가 `RAG_SCORE_THRESHOLD_VECTOR` 미만이면 보류합니다. `hybrid`는 순서는 결합으로 정하되 판정은 vector 점수로 하고, 임베딩이 없어 keyword로 내려갔으면 keyword 기준을 씁니다.
- 2차 관문(답변 LLM): 답변 출력 스키마에 "근거 부족" 판정을 둡니다. 답변의 인용이 이번에 반환된 섹션의 `citations`로 이어지지 않으면 보류합니다.
- 보류하면 `answer`는 "현재 위키에서 근거를 찾지 못했습니다.", `citations`는 `[]`입니다.
- 답변의 출처 마커 `[n]`은 응답 `citations[n-1]`을 가리킵니다. 인용한 섹션마다 그 섹션 `citations`의 첫 항목 하나를 처음 인용한 순서대로 싣고, 반환된 섹션에 없는 번호의 마커는 지웁니다.
- 임계값은 10문항 평가 세트로 정하지 않습니다. 답이 있는 질문 5개와 근거 없는 질문 5개로 만든 별도 개발용 세트로 정해 `.env`에 적습니다. 값이 비어 있으면(`None`) 챗봇은 모든 질문을 보류합니다. 정하지 않은 임계값으로 일반 상식 답변이 나가지 않게 하기 위함입니다.

---

## 8. AI 입출력 및 Dreaming 정책

### 8.1 컴파일 출력 포맷 (Pydantic v2 검증)
```json
{
  "title": "SQL JOIN 정리",
  "slug": "sql-join",
  "change_summary": "LEFT JOIN 개념과 NULL 처리 예제 추가",
  "body_md": "## LEFT JOIN\n왼쪽 테이블의 모든 행을 유지하고, 매칭되지 않은 값은 [[sql-null|NULL 처리]] 규칙을 따릅니다.[1]",
  "sentences": [
    {
      "sentence_id": "s1",
      "text": "왼쪽 테이블의 모든 행을 유지하고, 매칭되지 않은 값은 [[sql-null|NULL 처리]] 규칙을 따릅니다.",
      "citations": [
        {
          "source_chunk_id": "uuid-of-source-chunk",
          "quote_text": "LEFT JOIN은 왼쪽 테이블 기준으로 매칭되지 않으면 NULL"
        }
      ]
    }
  ],
  "category": "데이터베이스",
  "relations": [
    {"target_slug": "sql-null", "relation_type": "prerequisite"}
  ],
  "metadata": {}
}
```
- **내부 링크 표기**: `body_md`와 문장 안의 내부 링크는 제목 문자열이 아니라 `[[slug|표시제목]]`으로 저장하고, 표시제목을 생략하면 `[[slug]]`입니다. `wiki_version.body_md`는 불변이므로 이렇게 해야 문서 제목이 바뀌어도 링크가 깨지지 않습니다. slug는 영문 소문자·숫자 묶음을 하이픈 하나씩으로 이은 문자열입니다(`^[a-z0-9]+(-[a-z0-9]+)*$`, 예: `rag`, `hybrid-search`). 표시제목은 비어 있지 않아야 하며 `[`, `]`, `|`, 줄바꿈을 쓰지 않습니다.
- **slug 불변**: `wiki_page.slug`는 문서를 만들 때만 정하고 이후 바꾸지 않습니다. 불변인 `body_md` 안의 `[[slug]]`가 끊기면 고칠 수 없기 때문입니다. 그래서 제목을 크게 고쳐도 URL과 `[[slug]]`는 처음 이름으로 남습니다. 의도한 트레이드오프입니다. 수정 요청(`PUT /api/wiki/pages/{page_id}/`)에서 `slug`는 읽기 전용이고 요청에 들어 있어도 무시합니다.
- **구조 검증 모델**: 이 JSON은 `backend/wiki/compiler/output.py`의 `CompileOutput`(Pydantic v2)으로 파싱합니다. 모든 문장에는 인용이 1개 이상 있어야 합니다. `category`와 `relation_type`은 파싱 단계에서 거르지 않고 스키마와 대조하는 저장 단계에서 거릅니다.
- **LLM 응답 형식**: LLM은 위 문서 여러 개를 `{"pages": [...]}`로 한 번에 돌려줍니다. 응답은 제약 없는 느슨한 스키마(`LlmCompileResult`)로 받고, 문서마다 `CompileOutput`으로 다시 검증합니다. 그래야 한 문서의 위반이 다른 문서를 막지 않습니다. 응답 자체를 해석하지 못하면 1회 다시 호출하고, 그래도 실패하면 Job을 `LLM_OUTPUT_INVALID`로 실패시킵니다. 응답 안의 한 문서만 키가 빠지거나 자료형이 틀리면(공급자가 스키마를 강제하지 않는 경우) 그 문서만 `LLM_OUTPUT_INVALID` 실패 문서로 떼어 수리 대상으로 넘깁니다.
- **출처 마커 규약**: 본문의 출처 마커 `[n]`과 `sentences[].sentence_id` `s{n}`은 1:1로 대응합니다. `sentences`는 본문의 모든 문장이 아니라 "마커가 붙은 출처 단위" 목록입니다. 문장 텍스트는 같은 줄의 직전 마커 끝(없으면 줄 시작, 목록·제목·인용 기호 제외)부터 그 마커 앞까지입니다. 저장하는 `sentences_json.text`는 항상 최종 `body_md`에서 이 규칙(`backend/wiki/sentences.py`)으로 다시 만듭니다.
  - 마커로 보지 않는 것: 코드 블록·인라인 코드 안, `[1](url)`, `[1]: url`, `[[2024]]`, `[t][1]`, `\[1]`. 그래서 마커는 `]` 바로 뒤에 올 수 없습니다(`[1][2]`, `[[slug]][1]` 금지). 근거가 여럿이면 마커 하나에 `citations`를 여러 개 답니다. 같은 번호가 다시 나오면 첫 번째만 씁니다.
  - `[n]`을 클릭하면 프론트엔드는 상세 응답의 `sentences`에서 `s{n}`을 찾아 출처 팝오버·패널을 엽니다.
  - 직접 편집 저장(`PUT /api/wiki/pages/{page_id}/`)은 LLM을 부르지 않고 번호도 다시 매기지 않습니다. 직전 버전에 `s{n}`이 있던 마커만 문장으로 남기고 그 출처를 이어받으며, 텍스트가 바뀐 문장은 `user_edited=true`가 됩니다. 마커를 지우면 그 문장과 출처도 빠지고, 직전 버전에 없던 번호의 마커는 문장으로 만들지 않습니다. 본문이 직전 버전과 같으면 새 버전을 만들지 않고 현재 상태를 돌려줍니다.
  - 웹 에디터는 마크다운 원문 그대로 저장해야 합니다. `[`를 `\[`로 바꾸는 직렬화기를 거치면 마커와 `[[slug]]` 링크가 모두 사라집니다.
- **인용 일치 규칙** (`backend/wiki/validator/citations.py`): `source_chunk_id`는 이번 컴파일 입력 원문의 청크여야 하고, `quote_text`는 정규화 후 그 청크 `body_text`의 부분 문자열이어야 합니다. 정규화는 NFC, 연속 공백을 공백 하나로, 둥근 따옴표를 곧은 따옴표로, `**`·`__`·백틱 제거입니다. 정규화 후 10자 미만인 인용은 실패로 봅니다. 유사도(퍼지) 비교는 하지 않습니다. 통과한 인용은 LLM이 쓴 문자열이 아니라 원문에서 잘라 낸 해당 구간을 저장합니다(원문이 NFD여도 원문 그대로의 구간). 본문에 출처 마커가 하나도 없거나, 소제목·빈 줄·코드·표 구분선이 아닌데 출처 마커로 끝나지 않는 줄이 있으면 출처 없는 서술로 보고 검증 실패로 처리합니다.
- **문서 단위 부분 성공**: 검증은 문서마다 합니다. 실패한 문서만 오류 목록과 함께 1회 다시 쓰게 하고(수리 호출은 한 번뿐이며, 그 응답에서 실패 목록에 없는 slug는 무시), 그래도 실패한 문서는 반영하지 않고 `result_summary.failed_pages`에 남깁니다. 수리 응답을 해석하지 못하거나 모델이 거부해도 이미 통과한 문서는 저장합니다. 통과한 문서가 하나도 없을 때만 Job을 `CITATION_VERIFICATION_FAILED`로 실패시키며, 이때 위키는 바뀌지 않습니다. 같은 응답에 같은 slug가 둘 이상이면 둘째부터 실패로 봅니다.
- **재컴파일(upsert)**: 이미 있는 slug면 그 `wiki_page`에 새 버전(`author_type=llm`)을 추가하고, 문서 제목은 바꾸지 않습니다. 최종 본문·인용(문장별 `source_chunk_id`·`quote_text`)·`category`·관계가 현재 버전과 모두 같으면 새 버전을 만들지 않습니다(no-op). 이 규칙은 모든 버전 쓰기(직접 편집·제안 수락·Dreaming 자동 반영)에 똑같이 적용되고 출처만 바뀐 변경도 새 버전입니다. 사용자가 직접 요청한 컴파일이므로 `user_edited=True` 문서도 갱신하며(자동 덮어쓰기가 아님, 이전 버전은 롤백으로 복구), `user_edited` 값은 바꾸지 않습니다. LLM을 기다리는 동안 그 문서에 새 버전이 생겼으면 덮어쓰지 않고 `failed_pages`에 `VERSION_CONFLICT`로 남깁니다.
- **내부 링크 자동 연결** (FR-08, `backend/wiki/compiler/links.py`): 저장 직전에 기존 문서와 같은 Job에서 통과한 문서의 제목(“X (Y)” 형식이면 X도)을 본문에서 찾아, 문서마다 첫 등장 1회만 `[[slug|표시제목]]`으로 바꿉니다. 긴 제목을 먼저 찾고, 제목줄·코드·기존 링크·자기 자신·마커 바로 앞은 건너뜁니다. 존재하지 않는 slug를 가리키는 링크는 표시제목(없으면 slug)만 남깁니다. 링크를 넣고 푼 최종 본문의 마커가 검증한 문장 ID와 달라지면(예: `[[[ghost|7]]]`을 풀어 `[7]`이 생김) 그 문서는 `CITATION_VERIFICATION_FAILED`로 반영하지 않습니다.
- **`metadata`**: 선택 필드이며 `wiki_version.metadata_json`으로 저장됩니다. 컴파일 출력에서 `metadata` 키는 생략할 수 있고, 생략하면 `{}`로 저장합니다. MVP 1~3에서 저장하는 값은 아래 `category`뿐입니다. API 토큰 등 자격 정보는 넣지 않습니다.
- **`category`**: 선택 필드입니다. 스키마의 `categories[].name`(§8.3) 중 하나이며 `wiki_version.metadata_json`의 `category` 키로 저장합니다. 생략했거나 스키마에 없는 이름이면 저장하지 않습니다.
- **`relations`**: 선택 필드이며 항목마다 `wiki_relation` 행 하나로 저장합니다(`docs/DB_SPEC.md` §12). `relation_type`이 스키마의 `relation_types`(§8.3)에 없거나, `target_slug`의 `WikiPage`가 없거나(같은 Job에서 만드는 문서는 있는 것으로 봅니다), 자기 자신을 가리키는 항목은 저장하지 않고 버립니다. 출처와 달리 이 때문에 Job을 실패시키지 않습니다.
  - 직접 편집과 제안 수락으로 만드는 새 버전은 직전 버전의 관계를, 롤백으로 만드는 새 버전은 되돌리는 대상 버전의 관계를 복사합니다. `category`도 같은 방식으로 이어받습니다.
  - 관계와 `category`만 달라진 경우는 `Proposal` 사유(§8.2)가 아닙니다.
  - 두 필드가 선택이라는 말은 저장 여부를 가리키며, LLM 응답(`LlmPage`)의 문서에는 `category`(`null` 허용)와 `relations`(빈 목록 허용) 키가 늘 있어야 하므로 키가 빠진 문서는 위 LLM 응답 형식대로 `LLM_OUTPUT_INVALID` 실패 문서로 떼어 냅니다.

### 8.2 Dreaming 자동 반영 vs Proposal 분기 기준
- **자동 반영 (새 `WikiVersion` 생성 + `reindex_wiki_page`)**:
  - 기존 위키에 없던 새 개념 페이지 생성
  - 기존 설명과 모순되지 않는 단순 보강·예제·최신 사실 추가 (`user_edited=False`인 경우)
- **`Proposal` 생성 (사람 검수 대기)**:
  - 기존 위키의 핵심 정의·수치·결론과 **충돌(conflict)**하는 새 원문 발견
  - 기존 섹션이나 문장의 **삭제(delete)**가 필요한 경우
  - 사용자가 직접 수정해 보호 표시된 **`user_edited=True`** 문서를 변경하려는 경우
- **처리 대상 원문**: 문서마다 최신 `SourceVersion` 중 아직 처리하지 않은 것입니다. 처리한 원문 버전은 ① 어느 위키 버전에 인용됐거나 ② 그 원문으로 만든 `Proposal`이 있거나(`candidate_json.source_version_id`, 원문별 트랜잭션 안에서 기록되므로 Job이 끝나기 전에 워커가 죽어도 남음) ③ 성공한 Dreaming Job의 `result_summary.source_version_ids`에 있는 버전입니다. 원문 v2라면 이미 처리한 이전 버전과 같은 문단(공백 정규화 후 같은 청크)은 빼고 대조합니다.
- **로컬 문서(`local_file`)**: 예약 Dreaming(`backend/wiki/services.py: select_sources`)은 `source_type == "local_file"`인 문서를 컴파일 여부와 상관없이 고르지 않습니다. 다른 유형은 위 규칙 그대로입니다. 로컬 파일은 사용자의 명시적 동의 없이 외부 LLM으로 전송하지 않는데, 동의 관리를 아직 구현하지 않았기 때문입니다. 그래서 로컬 문서는 사용자가 골라 시작한 컴파일(`POST /api/wiki/compile/`)로만 LLM에 전송됩니다. 로컬 문서로 만든 위키 문서는 다른 원문을 대조할 때 후보 문서로 LLM 문맥에 들어갈 수 있습니다(사용자가 시작한 컴파일에서 이미 한 번 전송된 내용). 이 범위는 Run 2에서 동의 범위를 정할 때 함께 다룹니다.
  - **동의 정책(2026-12-14 사용자 결정, 로드맵 Run 2에서 구현, `docs/adr/0004-local-first-execution.md`)**:
    - 동의는 원문 문서(`SourceDocument`) 단위로 받고, 같은 문서의 이후 버전에도 적용합니다. 철회할 수 있고, 새 문서에는 기존 동의를 자동으로 적용하지 않습니다.
    - 최초 컴파일을 이후 자동 전송에 대한 묵시적 동의로 보지 않습니다.
    - 컴파일할 때 "이후 수정본을 Dreaming에 자동 반영" 옵션을 따로 주고, 기본값은 꺼짐입니다. 켤 때 수정본이 설정한 외부 LLM으로 전송될 수 있다고 안내합니다.
- **대조 방법**: 원문마다 제목과 앞 청크 3개로 `search_wiki`를 불러 후보 위키 문서 3개를 고르고, LLM에 후보 문서의 문장 목록(`s{n}`)과 원문 청크를 함께 줍니다. 출력은 §8.4 형식이며, 분기는 LLM이 아니라 코드가 `op`로 정합니다.
  - `add` → 자동 반영(그 소제목 끝에 `문장[n]`을 붙인 새 버전, `author_type=llm`). 소제목의 마지막 줄이 출처 마커로 끝나는 문장이면 그 줄에 이어 쓰고, 코드 블록·하위 소제목·출처 없는 글로 끝나면 새 단락으로 씁니다. 소제목이 없으면 본문 끝에 새 `##` 소제목을 만듭니다. 새 번호는 본문 마커와 문장 ID 중 가장 큰 번호 + 1입니다. 붙인 문장이 마커로 다시 읽히지 않으면 그 원문을 실패로 처리합니다.
  - `replace` → `Proposal(reason="conflict")`, `delete` → `Proposal(reason="delete")`
  - `user_edited=True` 문서(LLM 응답을 기다리는 동안 켜진 경우 포함)는 `add`를 포함한 모든 변경을 `Proposal(reason="user_edited")`로 만듭니다.
  - 한 문서에 자동 반영과 제안이 함께 있으면 자동 버전을 먼저 만들고, 제안의 `base_version_id`는 그 새 버전입니다.
  - `new_pages`는 이미 있는 slug가 아니면 컴파일과 같은 규칙(§8.1)으로 새 문서를 만듭니다. 새 문서의 스키마는 Job을 시작할 때 한 번 정합니다: 최근 성공한 컴파일 Job의 `result_summary.schema_id`, 없으면 프리셋 `개념 위키`.
- **실패 처리**: 원문 하나를 트랜잭션 하나로 처리합니다. 출처 검증에 실패하면 오류 목록으로 1회 다시 쓰게 하고, 그래도 실패한 원문은 반영하지 않고 `failed_source_version_ids`에 남겨 다음 실행에서 다시 고릅니다. 처리할 원문이 있었는데 성공이 0건이면 Job을 실패로 기록합니다. 다음 경우도 그 원문을 실패로 보고 트랜잭션을 되돌려 다음 실행에서 다시 고릅니다: LLM을 기다리는 동안 직접 편집으로 `replace`·`delete`의 대상 문장이 사라진 경우, 새 문서가 최종 마커 검증이나 버전 충돌로 저장되지 못한 경우.

### 8.3 `WikiSchema.rules_json` 구조
사용자가 정하는 정리 규칙입니다. 프리셋 선택(`FR-05`)이나 LLM과의 대화(`FR-06`)로 만들고, 컴파일·Dreaming 프롬프트에 넣습니다.
```json
{
  "classification_criteria": "핵심 기술 개념 단위로 문서 분리",
  "categories": [
    {"name": "데이터베이스", "description": "SQL·인덱스·트랜잭션 등 저장소 개념"}
  ],
  "sections": ["개요", "핵심 원리", "활용 사례", "관련 개념"],
  "preserve_questions": true,
  "relation_types": [
    {"type": "broader", "criteria": "대상 문서가 이 문서를 포함하는 더 넓은 개념일 때"},
    {"type": "prerequisite", "criteria": "대상 문서를 모르면 이 문서를 이해하기 어려울 때"},
    {"type": "contrasts", "criteria": "같은 문제를 다른 방식으로 풀어 자주 비교되는 개념일 때"}
  ]
}
```
| 키 | 정하는 것 |
| --- | --- |
| `classification_criteria` | 원문을 어떤 단위로 나눠 문서 하나로 만들지 |
| `categories` | 문서를 묶는 분류 체계. `name`은 한 스키마 안에서 겹치지 않습니다 |
| `sections` | 문서 하나의 목차 |
| `preserve_questions` | 원문의 미해소 질문을 위키에 남길지 |
| `relation_types` | 추출할 문서 간 관계 유형과 유형별 판단 기준. `type`은 아래 3종 중 하나이고 겹치지 않습니다 |

- `categories`와 `relation_types`는 생략할 수 있고, 생략하면 `[]`입니다. 빈 배열이면 컴파일은 `category`와 `relations`(§8.1)를 만들지 않습니다.
- 저장 전 검증은 `backend/wiki/schema/rules.py`의 `RulesJson`이 합니다. `classification_criteria`는 필수, `sections`는 1개 이상, `preserve_questions`는 생략 시 `false`이며, 정의되지 않은 키는 저장하지 않습니다.
- 관계 유형은 아래 3종으로 고정하고, 스키마는 그중 무엇을 쓸지와 판단 기준(`criteria`)만 정합니다. "이 문서"는 관계를 가진 문서(`wiki_relation.wiki_version_id`), "대상 문서"는 `target_page_id`입니다.

| `type` | 의미 |
| --- | --- |
| `broader` | 대상 문서가 이 문서의 상위 개념 |
| `prerequisite` | 대상 문서가 이 문서의 선행지식 |
| `contrasts` | 이 문서와 대상 문서가 대조되는 개념. 방향이 없으므로 조회할 때는 양쪽에서 모두 찾습니다 |

### 8.4 Dreaming 출력 포맷

LLM은 원문 하나에 대해 아래 JSON을 돌려줍니다. 응답은 느슨하게 받고(`backend/wiki/compiler/output.py`의 `LlmDreamingResult`) 코드로 검증합니다.

```json
{
  "relevant": true,
  "updates": [
    {
      "slug": "hybrid-search",
      "change_summary": "RRF 순위 결합 원리 보강",
      "ops": [
        {
          "op": "add",
          "sentence_id": null,
          "section_title": "핵심 원리",
          "text": "RRF는 순위만으로 두 검색 결과를 결합한다.",
          "citations": [{"source_chunk_id": "uuid", "quote_text": "원문에서 그대로 복사한 10자 이상"}]
        }
      ]
    }
  ],
  "new_pages": []
}
```
- `relevant=false`면 그 원문은 무시합니다(노이즈).
- `op`는 `add`·`replace`·`delete` 중 하나입니다. `replace`·`delete`의 `sentence_id`는 후보 문서 현재 버전의 문장 ID여야 하고, `add`·`replace`는 `text`와 인용 1개 이상이 필요합니다. 인용은 §8.1의 인용 일치 규칙으로 검증합니다.
- `text`는 한 줄 한 문장으로 정리합니다(줄바꿈·`[n]` 마커·앞쪽 `#` 제거). `]`나 `\`로 끝나는 `text`는 뒤에 붙일 마커가 인식되지 않으므로 오류로 보고 다시 쓰게 합니다. `slug`는 후보 문서여야 합니다. 다시 쓰게 할 때는 오류가 없는 항목까지 포함한 전체 응답을 다시 받습니다.
- `new_pages` 항목은 §8.1 컴파일 출력과 같은 형식입니다.
