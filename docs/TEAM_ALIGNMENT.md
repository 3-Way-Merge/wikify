# Wikify 기획·아키텍처 재점검 및 팀 공유 문서 (`docs/TEAM_ALIGNMENT.md`)

- **작성일**: 2026-12-14 (기능 동결 D-4)
- **작성자**: 홍석진 (팀원 2)
- **공유 대상**: 최수빈 (팀원 1 · `collector/`, `infra/`), 김혜현 (팀원 3 · `frontend/`, `search_rag/`)
- **목적**: 초안 기획서(`README.md`, `docs/PLAN.md`)에서 출발해 최근 확장된 기능·아키텍처 결정을 **시연 완성도와 AI/AX/Data 포트폴리오 기준**으로 다시 점검하고, **확정된 방향·바뀐 설계·현재 구현 상태·12/18까지 집중할 범위**를 항목별로 팀에 공유한다.
- **관련 기준 문서**: `docs/SPEC.md`, `docs/DB_SPEC.md`, `docs/PLAN.md` §6, `docs/adr/0001~0005`

---

## 1. 재점검 배경: 왜 초안으로 돌아가 다시 정리했는가

12/11~12/14 사이에 원래의 2주 핵심 루프 바깥에 여러 확장(구독 CLI 래퍼, 로컬 FS 엣지케이스 방어, Run 1~9 대규모 로드맵 등)이 한꺼번에 얹히면서 **핵심 정체성이 흐려지고, 정작 AI/Data 핵심 축(ES 하이브리드 검색, Hit@3 정량 평가, 토픽 자동 수집)이 뒤로 밀리는 현상**이 생겼다.

따라서 초안으로 돌아가 아래 두 기준으로 전체를 다시 정리했다.
1. **12/18 시연 합격**: 핵심 루프(수집 → 컴파일·출처 검증 → Dreaming/Compaction → Diff 검수·롤백 → ES 하이브리드 RAG 챗봇)가 실제로 동작할 것.
2. **포트폴리오 설명력**: AI/AX/Data 엔지니어 관점에서 *"왜 이 아키텍처와 스택을 골랐고, LLM의 비결정성을 어떤 데이터·코드 로직으로 통제했는가"*를 수치와 코드로 명확히 설명할 수 있을 것.

---

## 2. 프로젝트 핵심 개념 재정립

### 한 줄 정의
> 흩어진 개인 노트(Notion·로컬 Markdown)와 외부 기술 문서(URL·PDF·arXiv·RSS)를 **불변 버전 데이터 파이프라인**으로 수집·컴파일·증분 갱신(Dreaming/Compaction)해, 문장마다 원문 출처가 코드로 검증된 개인 위키를 만들고 그 승인본 위에서 근거 기반 하이브리드 RAG 챗봇을 제공하는 **로컬 AI 지식 엔진**.

### 핵심 설계 질문: "왜 원문을 전부 임베딩하지 않고, LLM 컴파일 후 DB에 적재해 RAG에 쓰는가?"

데이터 엔지니어링의 **Bronze(Raw 원문) → Gold(정제·승인 지식) → Serving(RAG)** 구조와 같다.

| 비교 항목 | 일반 원문 청크 RAG | Wikify (컴파일·승인 위키 RAG) |
| --- | --- | --- |
| **상충 정보** | 구버전 노트("500토큰")와 새 글("200토큰")이 벡터 DB에 공존해 답변이 흔들림 | Dreaming이 충돌을 `Proposal`로 격리 → **사람이 승인한 최신 기준 1개만** 현재 위키와 ES에 반영 |
| **노이즈 혼입** | 수집 중 섞인 무관한 글(예: 카페 후기)도 그대로 벡터화돼 검색 공간 오염 | Dreaming 단계에서 무관한 원문(`relevant=false`) 차단 → 정제된 색인 유지 |
| **사용자 편집 반영** | 원문 청크가 그대로라 사용자가 틀린 내용을 고쳐도 RAG 답변에 반영 불가 | 직접 편집(`user_edited=True`) 저장 시 즉시 재색인돼 RAG 답변에 반영 |
| **출처 검증 시점** | 매 질문마다 LLM 답변에 의존 | **쓰기 시점(Write-time)**에 문장↔원문 청크 일치(`quote_text`)를 코드로 사전 검증해 2단계 출처 추적 보장 |

- **인지한 트레이드오프**: 컴파일 시 요약·생략된 원문의 세밀한 숫자·날짜 질문에는 보류할 수 있음 → `wiki_citation`이 `source_chunk`를 FK로 연결하고 있어 추후 **2단 드릴다운 검색(위키 섹션 → 연결 원문 청크)**으로 확장 가능 (`docs/adr/0001-wiki-retrieval-design.md`).

---

## 3. 실행 아키텍처 및 기술 스택 의사결정 (초안 대비 변경점)

### 3.1 실행 구조: 단일 서버(초안) → Local-first + Azure 경량 공용 서버(확정)
- **제약**: 가용 호스팅 자원이 Azure VM 1대뿐이므로, 사용자별 문서 컴파일·임베딩·RAG를 중앙 서버에서 돌리면 비용·메모리가 감당되지 않는다.
- **결정 (`docs/adr/0004-local-first-execution.md`)**:
  - **로컬 PC 엔진**: 개인 원문 수집·저장(PG)·검색(ES)·Compile·Dreaming·Compaction·RAG 챗봇 실행 + `localhost` Vue 웹 UI (추후 WebView 스탠드얼론 앱 전환).
  - **Azure VM 1대**: Google OAuth 인증·계정 관리, 공용 토픽 수집 파이프라인, 업데이트 배포 등 가벼운 공용 작업만 담당.
  - **저장소 구조**: 새 레포를 파지 않고 **모노레포(1개 레포) 유지** (`infra/docker-compose.local.yml` / `infra/docker-compose.server.yml`로 배포 설정만 분리해 `docs/contracts/` 동기화 비용 최소화).

### 3.2 스택별 초안 vs 재점검 확정안

| 항목 | 초안 (12/7~12/10) | 재점검 확정안 (12/14) | 결정 근거 및 트레이드오프 |
| --- | --- | --- | --- |
| **PostgreSQL 16** | 단일 서버 SoT | **로컬 PC SoT 유지** | 유휴 메모리 적음(~50~150MB). 불변 이력(`SourceVersion`/`WikiVersion`), 출처 FK, 동시 편집 `409`, `Job` 트랜잭션 정합성에 필수 |
| **Elasticsearch + Nori** | 단일 서버 검색 | **로컬 파생 색인 유지** (`contracts.py` 경계) | JVM 2GB로 로컬엔 무겁지만, 한국어 형태소 BM25 + `dense_vector` 하이브리드와 `keyword/vector/hybrid` Hit@3 비교가 핵심 포트폴리오 축. 추후 초경량 배포 시 `contracts.py` 내부만 교체 가능 |
| **Airflow** | 로컬·서버 모두 1-task HTTP 래퍼 DAG 실행 | **역할 분리: Azure 공용 수집에만 멀티스텝 DAG 유지, 로컬에서는 제거** | 개인 PC는 새벽에 꺼져 있고 1-task HTTP 래퍼에 컨테이너 3개(~1GB RAM)는 오버엔지니어링. **로컬**은 내장 경량 스케줄러 + `Job` 테이블(절전 복귀 시 놓친 Dreaming 1회 병합 실행), **Azure**는 다단계 공용 토픽 수집 DAG(`토픽조회→arXiv/RSS병렬수집→정규화·중복제거→신규성필터·저장→알림`)로 전환 (Phase 2) |
| **비동기 실행** | `ThreadPoolExecutor` + `Job` | **유지** | I/O 바운드 LLM 호출 + 로컬 단일 사용자 환경에 Redis/Celery는 과잉. advisory lock 중복 실행 방지 + 고아 Job 회수 구현 완료 |
| **LLM 연결** | 서버 공용 키 1개 → BYOK + 구독 CLI | **BYOK API 키 주 경로 유지, 구독 CLI는 비활성 보류** | BYOK(Fernet 암호화)는 로컬 실행과 정합. 구독 CLI(`0003`)는 미검증·약관 회색지대·복잡도 대비 실익 낮아 시연/포트폴리오 전면에서 제외 |

---

## 4. 핵심 로직 3축 재정의 (초안 대비 핵심 변경 포함)

초안의 기능 목록을 AI/AX/Data 파이프라인 관점의 **핵심 로직 3축**으로 압축하고, Dreaming의 구조적 한계를 해결하기 위해 **Compaction 분리**를 12/14 코드에 반영했다.

### 축 1. LLM Compile (원문 → 스키마 위키 + 코드 기반 출처 검증)
- 수집 원문을 사용자 정의 `WikiSchema`(분류·목차·관계)대로 개념별 위키로 컴파일.
- **코드 기반 출처 4단 검증**(`backend/wiki/validator/citations.py`): 모든 서술 줄 `[n]` 마커 확인 → `[n]`↔`s{n}` 1:1 일치 → 입력 `source_chunk_id` 실존 → 정규화 후 10자 이상 원문 부분문자열 일치 + 실제 원문 구간 치환.
- **문서 단위 부분 반영**: 실패한 문서만 오류 목록과 함께 1회 수리 재프롬프트, 재실패 시 그 문서만 제외. `[[slug|제목]]` 내부 링크 삽입 후 마커 재검증.

### 축 2. Dreaming & Compaction 2단계 분리 *(12/14 리팩토링 완료, `docs/adr/0005`)*
기존 문장 단위 JSON 패치 방식의 **두 가지 문제(① 방대한 문서에서 `body_md`+`sentences_json` 이중 전송으로 입력 토큰 폭증, ② 패치 누적으로 문서 일관성 약화)**를 해결하기 위해 역할을 분리했다.

1. **일상 증분 갱신 (Dreaming — 자동)**:
   - 이전 처리 버전 대비 **변경된 청크만 추출**(`_new_chunks`) → `search_wiki`로 관련 기존 위키 상위 3개와 **매칭 소제목** 조회(`_candidates`).
   - 후보 문맥은 소제목별 `s{n}: 문장` 단일 표현으로 중복을 제거하고, 본문이 2,000자를 넘으면 **전체 목차 + 매칭 섹션만** 전달해 토큰을 절감.
   - **결정론적 코드 분기**: 보호되지 않은 문서(`user_edited=False`)의 `add`만 자동 반영 / `replace`(충돌)·`delete`(삭제)·`user_edited=True` 문서의 모든 변경은 `Proposal`로 격리.
2. **문서 다듬기·재구성 (Re-compile / Compaction — 수동 또는 일정 버전 누적 시)**:
   - 수동 실행(`POST /api/wiki/pages/{page_id}/compact/`) 또는 Dreaming 갱신 후 누적 버전(기본 5회)/길이(기본 4,000자) 초과 시 자동 제안 생성.
   - 현재 버전에 **연결된 원문 청크(`WikiCitation`)만** 모아 문서를 한 번에 재구성 → 컴파일과 동일한 출처 코드 검증 + 1회 수리 → 자동 덮어쓰기 없이 `Proposal(reason="compaction", op="compact")` 생성.
   - 사용자가 제안 검수 화면에서 **`diff2html` 전체 Diff**와 근거 원문을 확인한 뒤 수락/거절(`base_version_id` 불일치 시 `409 VERSION_CONFLICT`, 수락 시 누적 카운터 리셋 + ES 재색인).

### 축 3. Wiki RAG (승인 위키 기반 하이브리드 검색 챗봇)
- Compile·Dreaming·Compaction을 거쳐 승인된 위키를 **H2/H3 섹션 단위**로 Nori BM25 + `dense_vector` 하이브리드 색인·검색.
- **2단계 근거 보류**(`backend/search_rag/chatbot.py`): ① 1차 검색 점수 임계값 미달 시 보류, ② 2차 답변 LLM `insufficient` 판정 또는 인용 미연결 시 `"현재 위키에서 근거를 찾지 못했습니다."` 반환.
- **2단계 출처 추적**: 답변 `[n]` → 위키 섹션 → 원문 `source_chunk`·`quote_text`·원본 URL.

*(공통 기반)*: `SourceVersion`/`WikiVersion`/`WikiCitation`/`WikiRelation` 모델·QuerySet 불변 가드, 단일 쓰기 경로 `create_version`, 동시 편집 `409`, `transaction.on_commit` 비동기 ES 재색인(파생 색인 장애가 원본 PG 커밋을 롤백하지 않도록 격리).

---

## 5. 세부 기능별 실제 구현 현황 (2026-12-14 기준)

> 백엔드 전체 테스트 **605개 통과**(`USE_MOCK_LLM=true`), `ruff`·`eslint` 통과 상태.

| 영역 | 세부 기능 | 상태 | 실제 코드 위치 & 비고 |
| --- | --- | --- | --- |
| **핵심 위키** | 프리셋 3종 · 대화형 스키마 · 컴파일 · 출처 코드 검증 · 내부 링크 | **완료** | `backend/wiki/compiler/`, `validator/citations.py`, `schema/` |
| **증분·재구성** | Dreaming 토큰 최적화 · Compaction 2단계 분리 · `POST .../compact/` | **완료** | `backend/wiki/services.py`, `compaction.py`, `migrations/0006_compaction_choices.py` |
| **검수·이력** | 제안 수락/거절(문장 패치 + Compaction Diff) · 롤백 · 타임라인 · 브리핑 | **완료** | `backend/wiki/review/`, `frontend/src/views/ProposalsView.vue`, `VersionsView.vue` |
| **에디터·UI** | 3단 워크스페이스 · CodeMirror 6 에디터 · 출처 팝오버 · `409` 충돌 복구 · 문서 다듬기 버튼 | **완료** | `frontend/src/views/WorkspaceView.vue`, `components/WikiEditor.vue` |
| **원문 수집** | Notion 단발 · URL/PDF/텍스트 · 로컬 폴더 `.md` (Run 1) | **부분 완료** | `backend/collector/ingest/`. *Notion `last_edited` 증분 수집 미구현* |
| **인증** | Google OAuth 코드 교환 · 허용 이메일 화이트리스트 · 12h Bearer 토큰 | **코드 완료** | `backend/collector/auth/`, `LoginView.vue`. *실제 Google 계정 E2E 미확인* |
| **BYOK 키** | 멀티 공급자(OpenAI/Anthropic/Gemini/GMS) Fernet 암호화 저장·모델 선택 | **완료** | `backend/wiki/credentials.py`, `llm_settings.py` |
| **ES 하이브리드** | ES Nori + `dense_vector` 색인·검색 (`es_client.py` + `contracts.py`) | **미구현 (임시 DB BM25)** | ES+Nori Docker 이미지는 준비됨. `es_client.py` 빈 파일 → **P0-1** |
| **검색 평가** | 10문항 검색 비교 평가 (`keyword` vs `vector` vs `hybrid` Hit@3 + 보류율) | **미구현** | 포트폴리오 핵심 실측 수치 → **P0-2** |
| **토픽 자율 수집** | `Topic` CRUD API·UI 완료 / `POST /api/internal/topics/collect/` 미구현 | **CRUD만 완료** | `topic_collect_dag.py`가 부르는 엔드포인트 404 → **P0-3** |
| **인프라 분리** | `docker-compose.local.yml`(내장 스케줄러) / `docker-compose.server.yml`(멀티스텝 Airflow) | **미분리** | 현재 통합 `infra/docker-compose.yml` 1개 → **Phase 2** |

---

## 6. 12/18 MVP 데모 마감 범위 & 파트별 전달·확인 사항

### 6.1 12/18 기능 동결 전 반드시 끝낼 P0 3가지
1. **P0-1. ES Nori + `dense_vector` 실제 색인·하이브리드 검색**: `backend/search_rag/es_client.py` 구현, `contracts.py` 내부 교체, `chatbot.py`의 `vector`/`hybrid` 보류 관문(`RAG_SCORE_THRESHOLD_VECTOR`) 연결.
2. **P0-2. 10문항 검색 비교 평가 실측 (FR-20)**: `keyword` / `vector` / `hybrid`의 `Q01~Q08` Hit@3 및 `Q09~Q10` 근거 부족 보류율 실측(5+5 개발 세트로 임계값 결정).
3. **P0-3. 토픽 자율 수집 최소 1종(`arXiv` + RSS) + 시연 E2E 실구동 검증**: `POST /api/internal/topics/collect/` 구현 후 Dreaming 연계, Docker 전체 스택에서 시연 대본 10행 + Compaction Diff 승인까지 실제 BYOK LLM 키로 1회 이상 검증.

### 6.2 12/18까지 건드리지 않는 범위 (Phase 2~3 이연)
- Run 2~9 (로컬 폴더 증분 동기화·동의 정책, 로컬 데몬/CLI, MCP 서버, Desktop WebView 패키징)
- 구독 CLI(`claude -p` / `codex exec`) 실호출 검증
- Notion `last_edited` 증분 수집, SilverBullet 백로그(역링크·Transclusion 등)

### 6.3 파트별 확인·합의 요청 체크리스트
- **공통 (전원 합의 필요)**
  - [ ] `AGENTS.md` §3의 "8GB 서버 한 대 + Nginx" 운영 전제를 Local-first + Azure 경량 공용 서버 분리(`docs/adr/0004`)로 공식 전환하는 데 동의하는지
  - [ ] 12/18 시연 전까지 구독 CLI를 비활성 보류하고 BYOK API 키 단일 경로로 통일하는지
  - [ ] `news` 채널 제외 여부(`arxiv` + `rss` 집중)
- **팀원 1 (최수빈 · `collector/`, `infra/`)**
  - [ ] P0-3: `POST /api/internal/topics/collect/`(arXiv·RSS 수집 + `wiki.llm.invoke_structured(..., light=True)` 신규성 필터) 범위·일정 확인
  - [ ] Phase 2: `infra/docker-compose.local.yml`(로컬 Airflow 제거) / `infra/docker-compose.server.yml`(Azure 멀티스텝 Airflow DAG + HTTPS) 분리 구조 검토
  - [ ] 실제 Google OAuth 키 발급 및 로그인 E2E 확인 여부 (지연 시 Plan B 데모 계정 사용)
- **팀원 3 (김혜현 · `frontend/`, `search_rag/`)**
  - [ ] P0-1: `backend/search_rag/es_client.py` 및 `contracts.py` ES Nori + `dense_vector` 하이브리드 구현 확인
  - [ ] P0-2: 10문항 검색 평가(`keyword`/`vector`/`hybrid` Hit@3) 실행 및 5+5 보류 임계값 산출
  - [ ] 12/14 추가된 프론트엔드 UI(`WorkspaceView.vue` 문서 다듬기 버튼·권장 배지, `ProposalsView.vue` Compaction `diff2html` 카드) 디자인·동작 확인
- **팀원 2 (홍석진 · `wiki/`, `dags/`, `seeds/`, `config/`)**
  - [x] Dreaming 후보 문맥 토큰 최적화 + Compaction 2단계 분리 백엔드·API·프론트·테스트 반영 완료 (605개 통과)
  - [ ] P0-1~P0-3 통합 및 12/18 전 시연 대본 전체 E2E(실제 LLM 포함) 최종 리허설 주관

---

## 7. 12/19 이후 향후 구현 로드맵

| 단계 | 목표 | 핵심 작업 |
| --- | --- | --- |
| **Phase 2 (12/19~ 포트폴리오 완성)** | 확정한 아키텍처로 구조 정리 & 정량 수치화 | ① `docker-compose.local.yml`(로컬 Airflow 제거 + 내장 경량 스케줄러·절전 복귀 병합 실행) / `docker-compose.server.yml`(Azure 공용 토픽 수집 **멀티스텝 Airflow DAG**) 분리<br>② `README.md`·ADR을 *"AX/데이터 파이프라인 중심 LLM Wiki · Dreaming/Compaction · 하이브리드 RAG"* 스토리 하나로 다이어트하고 실측 지표(Hit@3, 보류율, 토큰 절감, 메모리) 수록 |
| **Phase 3 (장기 제품화)** | 로컬 스탠드얼론 제품 & 에이전트 생태계 확장 | ① Desktop WebView(Tauri/Electron) 패키징(기존 Vue UI 재사용)<br>② 2단 RAG 드릴다운(위키 섹션 검색 부족 시 `wiki_citation` FK로 원문 `source_chunk` 재조회)<br>③ 로컬 폴더 증분 동기화·명시적 동의 정책(Run 2) 및 읽기 전용 MCP 서버(Run 7) |
