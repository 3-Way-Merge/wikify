# AGENTS.md — 범용 LLM Wiki & Dreaming 협업 · 바이브코딩 규칙

이 문서는 3인 팀원과 각자의 AI 코딩 에이전트가 2주 바이브코딩 기간(2026-12-07 ~ 2026-12-20) 동안 서로 다른 세션에서 작업해도 같은 구조·같은 이름·같은 계약으로 구현하기 위한 단일 기준 규칙입니다. `CLAUDE.md`는 이 파일의 symlink입니다.

---

## 1. 프로젝트 요약과 문서 지도

- **주제**: Notion 필기와 관심 토픽 문서(뉴스·이슈·논문)를 개념별 위키로 자동 컴파일·갱신(Dreaming)하고 출처 기반 RAG 챗봇을 제공하는 웹 서비스
- **단계**: Day 1 계약 잠금(12/7) → MVP 1(~12/11) → MVP 2(~12/16) → MVP 3·기능 동결(~12/18) → 안정화(~12/20). 상세는 `docs/PLAN.md`에 있습니다.

이 파일에는 규칙만 둡니다. 세부 명세는 `docs/`의 아래 문서가 각 주제의 유일한 기준입니다. 필요한 절만 골라 읽습니다.

| 문서 · 절 | 들어 있는 내용 | 언제 읽는가 |
| --- | --- | --- |
| `docs/SPEC.md` §1 | 기능 요구사항 `FR-01~21`: 단계(MVP 1~3), 우선순위, 해결방안, 검수 기준 | 사용자가 FR ID를 언급하거나 기능의 범위·검수 기준을 확인할 때 |
| `docs/SPEC.md` §2 | 기능 `F01~17`: 담당자, 예정 경로(디렉터리), 연결된 FR·WBS ID | 새 모듈을 어느 경로에 만들지 정할 때 |
| `docs/SPEC.md` §3 | 단위테스트 체크포인트 16건: 기능별로 일어나면 안 되는 실패 동작 | 단위테스트를 작성할 때 |
| `docs/SPEC.md` §4 | 종합테스트 `IT01~09`, 10문항 검색 평가 기준(`Hit@3`, 할루시네이션 차단) | 통합 시나리오·검색 평가를 다룰 때 |
| `docs/SPEC.md` §5 | 시스템 아키텍처 그림, Notion 파싱 범위, 모델 환경변수(`LLM_MODEL` 등), 내부 엔드포인트 인증(`X-Internal-Token`) | 구성 요소 간 호출 방향이나 환경변수를 확인할 때 |
| `docs/SPEC.md` §6 | 앱별 모델 배치(§6.1), Elasticsearch `wiki_sections` 인덱스 필드(§6.2) | 모델을 어느 앱에 둘지, ES 문서 필드명을 확인할 때 |
| `docs/SPEC.md` §7 | REST API 엔드포인트 표: `collector`·토픽 수집 내부 엔드포인트(§7.1), `wiki`·Dreaming 내부 엔드포인트(§7.2), `search_rag`(§7.3) | API를 구현하거나 호출할 때 |
| `docs/SPEC.md` §8 | 컴파일 출력 JSON 포맷(§8.1), Dreaming 자동 반영 vs `Proposal` 분기 기준(§8.2), `WikiSchema.rules_json` 구조와 관계 유형(§8.3), Dreaming 출력 포맷(§8.4) | LLM 입출력·Dreaming을 구현할 때 |
| `docs/DB_SPEC.md` | 공통 DB 규칙(PK `UUID`, UTC, 불변 테이블)과 PostgreSQL 13개 테이블(§1~13)의 컬럼·타입·Null·Key·제약조건 | 모델·마이그레이션·쿼리를 작성할 때 |
| `docs/WBS.md` | 필수 작업 `T01~T28`, 선택·Plan B 작업 `O01~O06`의 담당자·기간·선행작업·완료 기준 | 사용자가 작업 ID를 언급하거나 브랜치명을 지을 때 |
| `docs/PLAN.md` | 전체 마일스톤(§1), 역할별 Day 1·MVP 1~3 계획(§2), 통합 체크포인트 시나리오 12/11·12/16·12/18(§3), Non-Goals와 Plan B 컷라인(§4), Post-MVP 확장 계획(§5) | 범위·일정·우선순위를 판단할 때 |
| `README.md` 1절 + `docs/proposal/` | 서비스 기획서(교육 과정 산출물): 서비스 개요·기능과 화면·데이터 설계·데이터 처리와 구성·API 명세·구현 계획과 결정 기록, 화면 와이어프레임. 데이터 소스 샘플 확인 결과 포함 | 기획 의도, 화면 값의 출처, 데이터 계보, 결정 기록을 확인할 때. 필드명·상태 코드·테이블은 위 명세가 우선합니다 |
| `docs/CONVENTIONS.md` | Git 브랜치·커밋·PR 리뷰 규칙(§1), Python·Vue 코드 스타일(§2), URL·JSON 네이밍, `202` 응답·에러 응답 포맷과 에러 코드(§3) | PR을 만들거나 응답·에러 형식을 설계할 때 |
| `docs/adr/` | 설계 결정 기록(ADR). `0001-wiki-retrieval-design.md`: 위키 검색을 컴파일된 위키 섹션 대상 하이브리드로 두고 임베딩은 보조로 쓰는 결정, 검토한 대안·근거·보류 판정 보완안·10문항 평가 설계 | `search_rag`(검색·재색인·RAG 챗봇·임베딩)나 검색 평가를 구현하거나 바꾸기 전에 |
| `docs/contracts/` | Day 1 계약 산출물: `api_examples.json`(API 요청/응답 예시), `es_wiki_sections_mapping.json`(ES 매핑), `function_signatures.md`(공용 함수 입출력). 목록은 `README.md` | 프론트 Mock·ES 매핑을 다룰 때. 필요한 파일이 없으면 `docs/SPEC.md` §6~7과 `backend/search_rag/contracts.py`를 기준으로 삼습니다 |
| `docs/LLM_Wiki_프로젝트산출물_12월20일계획_v2.xlsx` | 위 마크다운의 원본 엑셀 산출물 | 읽지 않습니다. 엑셀을 직접 파싱하지 말고 위 마크다운을 읽습니다 |

`docs/`에 문서를 추가·삭제하거나 절 번호를 바꾸면 같은 PR에서 이 표도 고칩니다.

---

## 2. 세션 작업 원칙 (세션이 달라도 같은 구현이 나오게 하는 규칙)

세 사람의 에이전트는 서로의 대화를 볼 수 없습니다. 저장소에 커밋된 명세만이 공유되는 기억이므로 아래 순서를 지킵니다.

1. **담당 확인**: 파일을 수정하는 작업을 시작하기 전에 이 세션의 사용자가 §4 표의 누구인지 확인합니다. 사용자가 밝히지 않았고 브랜치명(WBS ID)이나 요청 내용으로도 알 수 없으면 한 번 묻습니다. 소유권 규칙은 이 답을 기준으로 적용합니다. 읽기·설명만 하는 요청에는 묻지 않습니다.
2. **명세 먼저 읽기**: 모델·API·공용 함수·LLM 출력 포맷을 구현하거나 호출하기 전에 §1 표의 해당 문서를 읽고, 필드명·엔드포인트·상태값·시그니처를 명세에 적힌 그대로 씁니다. 기억이나 추측으로 이름을 짓지 않습니다.
3. **명세에 없으면 명세부터**: 필요한 필드·엔드포인트·환경변수가 명세에 없거나 명세와 다르게 구현해야 하면, 코드에서 임의로 정하지 않고 해당 명세 문서를 같은 PR에서 먼저 고칩니다. 다른 파트가 쓰는 계약(API JSON, `contracts.py` 시그니처, DB 스키마)이 바뀌면 PR 설명에 영향받는 파트를 적고 그 파트 팀원의 검토를 받습니다(§4). 코드와 명세가 어긋난 것을 발견하면 조용히 한쪽에 맞추지 말고 사용자에게 알립니다.
4. **다른 파트는 계약으로만 사용**: 다른 파트의 기능이 아직 없으면 그 디렉터리를 대신 구현하지 않고, 명세의 계약에 맞춘 Mock으로 개발합니다(§6).

---

## 3. 기술 스택 및 아키텍처 원칙

스택은 Day 1에 잠근 계약입니다. 아래와 다른 프레임워크·인프라를 도입하려면 먼저 팀 합의로 이 절을 고칩니다.

- **백엔드**: Django + Django REST Framework 단일 서버입니다. FastAPI 등 다른 웹 프레임워크를 섞지 않습니다.
  - 실행: `gunicorn --workers 2 --threads 4` (RAG 응답 대기 중에도 폴링 요청이 막히지 않게 하기 위함).
  - API 문서: `drf-spectacular`로 `/api/docs/`를 자동 생성합니다.
- **프론트엔드**: Vue 3 (Vite, Pinia, Vue Router). 마크다운 에디터(Toast UI 또는 TipTap)와 Diff 뷰어(`diff2html`)는 기성 라이브러리를 쓰고 직접 구현하지 않습니다.
- **데이터베이스**: PostgreSQL 16, 12개 테이블이 단일 진실 공급원(SoT)입니다. Elasticsearch는 PostgreSQL에서 다시 만들 수 있는 색인일 뿐입니다.
- **검색 엔진**: Elasticsearch 단일 노드, 한국어 Nori 분석기 + `dense_vector` kNN. JVM 힙은 `ES_JAVA_OPTS=-Xms1g -Xmx1g`(최대 2GB)로 고정합니다.
- **배치 스케줄러**: Airflow `LocalExecutor`.
  - Airflow DAG는 Django ORM이나 LangChain을 `import`하지 않고, DRF의 내부 전용 HTTP 엔드포인트(`POST /api/internal/...`, `X-Internal-Token` 헤더 검증)만 호출합니다. Airflow 컨테이너가 Django 설정과 의존성을 공유하지 않아도 되고, 로직을 Airflow 없이 테스트할 수 있기 때문입니다.
  - Dreaming·토픽 수집 로직은 앱의 서비스 함수로 구현·테스트하고, `backend/dags/`의 DAG 파일은 그 엔드포인트를 부르는 얇은 래퍼로만 둡니다.
- **AI / LLM**: LangChain + Pydantic v2. LLM의 구조화 출력은 Pydantic 모델로 파싱하고 출처를 코드로 검증합니다.
- **비동기 작업**: Redis와 Celery는 도입하지 않습니다. 사용자 요청으로 시작되는 장시간 작업은 DRF 프로세스의 `ThreadPoolExecutor` 워커 스레드에서 실행하고 진행 상태는 `Job` 테이블에 기록합니다. 워커 프로세스가 둘이므로 작업 상태를 메모리에 두지 않습니다.
- **인프라**: 단일 8GB RAM 서버에서 Docker Compose + Nginx(HTTPS)로 운영합니다. Compose 파일은 `infra/docker-compose.yml`(로컬)과 `infra/docker-compose.prod.yml`(운영)입니다.

---

## 4. 디렉터리 소유권 (Monorepo 3인 분리)

에이전트와 팀원은 다른 사람의 소유 디렉터리를 수정하지 않습니다. 바꿔야 하면 먼저 이슈나 PR 설명으로 소유자와 합의합니다. 세 세션이 같은 파일을 동시에 고치면 머지 충돌과 계약 불일치가 생기기 때문입니다.

공동 영역은 파일에 따라 절차가 다릅니다.

- **명세 문서(`docs/`)와 이 파일 §1의 문서 지도**: 사전 합의 없이 자기 PR에서 고칩니다(§2). PR 설명에 영향받는 파트를 적고, 그 파트의 팀원이 검토한 뒤 머지합니다. 명세를 고칠 때마다 합의를 기다리면 작업이 멈추기 때문입니다.
- **이 파일의 규칙(§2~§9)과 그 밖의 공동 파일**: 먼저 팀 합의가 필요합니다. `backend/requirements.txt`만 아래의 예외를 따릅니다.

| 역할 | 담당 영역 | 소유 디렉터리 |
| --- | --- | --- |
| **최수빈 (팀원 1)** | 문서 수집 · 인프라 · 인증 | `backend/collector/`, `infra/` |
| **홍석진 (팀원 2)** | 핵심 백엔드 · 컴파일 · Dreaming | `backend/wiki/`, `backend/dags/`, `backend/seeds/`, `backend/config/` |
| **김혜현 (팀원 3)** | 프론트엔드 · ES · RAG 챗봇 | `frontend/`, `backend/search_rag/` |
| **공동** | 계약 · 문서 · 저장소 설정 | `AGENTS.md`(`CLAUDE.md`), `README.md`, `docs/`, `.env.example`, `.github/`, `orca.yaml`, `.githooks/`, 저장소 루트 설정 파일, `backend/requirements.txt`, `backend/pyproject.toml` |

- **앱별 모델 · 마이그레이션 분리** (컬럼 상세는 `docs/DB_SPEC.md`):
  - `backend/collector/models.py`: `Topic`, `SourceDocument`, `SourceVersion`, `SourceChunk`
  - `backend/wiki/models.py`: `WikiSchema`, `WikiPage`, `WikiVersion`, `WikiCitation`, `WikiRelation`, `Proposal`, `Job`
  - `backend/search_rag/models.py`: `ChatLog`
- Day 1의 11개 모델 최초 작성과 통합 마이그레이션은 홍석진이 세 앱에 걸쳐 수행하고, 이후 각 앱의 모델은 소유자가 관리합니다.
- `backend/config/settings.py`, `urls.py` 수정과 마이그레이션 충돌 해결은 홍석진이 전담합니다. 다른 파트는 자기 앱의 `urls.py`를 만들고 `config/urls.py`에 연결할 한 줄을 PR 설명에 적어 요청합니다.
- 공동 파일 중 `backend/requirements.txt`에 자기 파트 의존성을 추가하는 것은 합의 없이 할 수 있습니다. 기존 줄을 바꾸거나 지우는 것은 합의 대상입니다.

---

## 5. 코딩 컨벤션 및 레이어 규칙

1. **네이밍**: 모든 API 요청/응답 JSON 필드명과 DB 컬럼명은 `snake_case`입니다. 프론트엔드도 API 필드를 `camelCase`로 변환하지 않고 그대로 씁니다.
2. **뷰와 서비스 분리**:
   - DRF `views.py`는 요청 검증(Serializer)과 응답 반환만 담당합니다.
   - 수집·파싱·컴파일·출처 검증·Dreaming·RAG 체인은 서비스 계층의 순수 Python 함수로 작성합니다. 위치는 각 앱의 `services.py`이며, 기능이 커지면 `docs/SPEC.md` §2의 예정 경로에 있는 기능별 하위 패키지(`wiki/compiler/` 등)로 나눕니다. 내부 엔드포인트·DAG·테스트가 같은 함수를 재사용하기 위함입니다.
   - `repositories.py` 같은 추가 추상화 계층은 만들지 않고 서비스 함수에서 Django ORM을 직접 씁니다.
3. **비동기 응답 규격**:
   - 3초 이상 걸릴 수 있는 수집·컴파일·Dreaming·재색인 요청은 즉시 `202 Accepted`와 `job_id`를 반환합니다(본문 형식은 `docs/CONVENTIONS.md`).
   - 프론트엔드는 `GET /api/jobs/{job_id}/`를 2~3초 간격으로 폴링하며 상태는 `queued → running → succeeded | failed`입니다.
4. **개발용 스위치** (`.env.example`에 정의, 이름을 바꾸지 않습니다):
   - `USE_MOCK_LLM=true`: 개발·테스트 중 실제 LLM API를 호출하지 않고 고정 JSON을 반환합니다. 테스트는 이 스위치가 켜진 상태에서 통과해야 합니다.
   - `DEV_BYPASS_AUTH=true`: MVP 1 기간에 Google OAuth 없이 고정 시드 유저(`demo@local`)를 `request.user`에 주입합니다. 모든 View는 MVP 1부터 `request.user` 기준으로 작성해, MVP 2에서 OAuth를 붙일 때 View를 고치지 않게 합니다.
   - `VITE_USE_MOCK_API=true`: 프론트엔드가 `frontend/src/mocks/`의 예시 JSON으로 동작합니다.
5. **시간**: DB와 API는 UTC(`TIMESTAMPTZ`, ISO 8601)로 저장·전송하고, 프론트엔드 화면 표시에서만 KST(`Asia/Seoul`)로 변환합니다.
6. **자격 정보**:
   - 개인 Notion 원문, Notion Integration Token, LLM API 키, OAuth Secret, `.env`는 Git에 커밋하지 않습니다.
   - 자격 정보는 DB `metadata_json`, `job.error_message`, 로그, API 응답에 넣지 않습니다.
   - 사용자 Notion 토큰을 DB에 저장할 때는 `cryptography.Fernet`으로 암호화합니다.

---

## 6. 모듈 간 경계 및 공용 계약

1. **`wiki/` ↔ `search_rag/` 경계**
   - `wiki/`는 Elasticsearch 클라이언트를 직접 호출하지 않고 `backend/search_rag/contracts.py`의 두 함수만 호출합니다. Plan B로 `pgvector`로 바꿔도 호출부를 고치지 않기 위함이며, 시그니처와 반환 형식의 기준은 그 파일입니다. `dags/`는 §3대로 내부 HTTP 엔드포인트만 호출하므로 이 함수도 호출하지 않습니다.
     - `search_wiki(query: str, top_k: int = 5, mode: RetrievalMode = "hybrid") -> list[dict[str, Any]]` — `RetrievalMode`는 `Literal["keyword", "vector", "hybrid"]`
     - `reindex_wiki_page(wiki_page_id: str) -> None` — 첫 컴파일 완료, Dreaming 자동 반영, Proposal 수락, 사용자 직접 편집 저장 직후에 호출
   - 김혜현이 Day 1에 `contracts.py`의 두 함수에 DB `icontains` 기반 Mock 구현을 넣고(`docs/PLAN.md` §2), `wiki/`는 처음부터 이 두 함수를 호출합니다. 2차 통합(12/16)까지 함수 내부만 Elasticsearch 구현으로 바꿉니다.
2. **`frontend/` ↔ `backend/` 경계**
   - 엔드포인트 경로·메서드는 `docs/SPEC.md` §7, 요청/응답 예시는 `docs/contracts/`가 기준입니다.
   - 프론트엔드는 `VITE_USE_MOCK_API=true`로 선행 개발하고 통합일에 실 API로 전환합니다.
3. **Airflow ↔ 백엔드 경계**: §3의 내부 엔드포인트만 사용합니다. `/api/internal/dreaming/run/`은 `wiki/`(홍석진)가, `/api/internal/topics/collect/`는 `collector/`(최수빈)가 로직과 함께 구현합니다. 두 엔드포인트를 호출하는 `backend/dags/`의 래퍼 DAG는 홍석진이 연결합니다.

---

## 7. 도메인 불변식 (Invariants)

아래는 서비스의 신뢰성을 이루는 규칙이라 일정이 밀려도 생략하지 않습니다.

1. **원문 불변성**: `SourceVersion` 레코드는 생성 후 `UPDATE`하지 않습니다. 원문이 바뀌면 새 `version_no`를 만들고, 같은 `(document_id, content_hash)` 재수집은 새 레코드를 만들지 않습니다.
2. **불변 위키 이력**: `WikiVersion`도 `UPDATE`·`DELETE`하지 않습니다. 직접 편집, 롤백, 제안 수락은 모두 새 `version_no`를 추가합니다.
3. **출처 무결성**: LLM이 생성한 모든 문장은 `WikiCitation`을 통해 실제 존재하는 `source_chunk_id`와, 그 `source_chunk.body_text`에 일치하는 `quote_text`를 가져야 하며 이를 코드로 검증합니다. 검증에 실패하면 1회 재프롬프트하고, 그래도 실패하면 위키에 반영하지 않고 `Job.status = "failed"`로 기록하며 이전 승인본을 유지합니다.
4. **직접 편집 보호**: 사용자가 웹 에디터로 저장한 문서는 `user_edited=True`가 됩니다. Dreaming은 기존 내용과의 충돌, 삭제, `user_edited=True` 문서의 변경을 자동 반영하지 않고 `Proposal(status="pending")`으로 만듭니다(분기 기준은 `docs/SPEC.md` §8.2).
5. **동시 편집 보호**: 직접 편집 저장 요청의 `base_version_no`가 현재 `WikiPage.current_version_no`와 다르면 `409 Conflict`를 반환합니다.
6. **RAG 할루시네이션 차단**: `search_wiki` 최고 점수가 임계값 미만이면 일반 상식으로 답하지 않고 "현재 위키에서 근거를 찾지 못했습니다."를 반환합니다.

---

## 8. 비목표와 Plan B

- **비목표 (구현하지 않음)**: 회원가입·다중 사용자 권한 관리, 지식 그래프 시각화 UI, PDF 내보내기, 경력기술서 생성. 요청받은 작업이 여기에 닿으면 구현 전에 사용자에게 확인합니다.
- **지연 시 Plan B**: 컷라인과 조건은 `docs/PLAN.md` §4가 기준입니다. Plan B는 팀이 적용을 결정했을 때만 따르고, 에이전트가 먼저 축소 구현을 선택하지 않습니다.
  - OOM 반복 시 Elasticsearch를 내리고 `backend/search_rag/` 내부만 PostgreSQL `pgvector`로 전환합니다. `search_wiki` / `reindex_wiki_page` 시그니처는 유지합니다.

---

## 9. Git · 커밋 · 코드 컨벤션

상세 규칙은 `docs/CONVENTIONS.md`를 따릅니다. 모든 커밋과 브랜치 작업 시 아래 형식을 지킵니다.

- **작업 환경**: 팀원 모두 Orca로 작업합니다. 저장소 루트의 `orca.yaml`이 워크스페이스를 만들 때 의존성 설치와 아래 훅 설정을 실행하고, 린트·테스트·인프라 실행 명령을 공용으로 제공합니다.
- **명명 규칙 통일**: 브랜치, 워크트리, 커밋은 모두 아래 표의 `type` 8종으로 시작합니다.
- **브랜치 네이밍**: `<type>/<WBS-ID>-<short-slug>` (예: `feat/T05-notion-ingest`, `fix/T16-es-nori-mapping`). `short-slug`는 영문 소문자·숫자·하이픈만 씁니다.
- **워크트리 네이밍**: Orca 워크트리(워크스페이스) 이름은 브랜치 이름에서 `/`를 `-`로 바꾼 것입니다 (예: `feat-T05-notion-ingest`). Orca는 기본값으로 브랜치 앞에 Git 사용자 이름을 붙이므로, 워크트리를 만들 때 브랜치를 명시합니다: `orca worktree create --name feat-T05-notion-ingest --branch feat/T05-notion-ingest`.
- **훅으로 검사**: `.githooks/commit-msg`가 커밋할 때 브랜치 이름과 커밋 제목을 검사합니다. 거부되면 `--no-verify`로 넘기지 않고 안내에 따라 이름을 고칩니다. 규칙을 바꿀 때는 이 절과 훅, `.githooks/commit-msg.test.sh`를 함께 고칩니다.
  - `main`에는 직접 push하지 않습니다. 작업 브랜치에서 PR을 열고 타 파트 팀원 1명 이상이 검토한 뒤 머지합니다.
- **커밋 메시지 (Conventional Commits)**: `<type>(<scope>): <변경 요약>`
  - `type`은 아래 8종 중 하나를 씁니다.

    | type | 용도 |
    | --- | --- |
    | `feat` | 사용자에게 보이는 새 기능 |
    | `fix` | 버그 수정 |
    | `refactor` | 동작 변화 없는 구조 개선 |
    | `docs` | 문서만 변경 |
    | `test` | 테스트 추가·수정 |
    | `chore` | 의존성·설정 등 잡무 |
    | `style` | 포맷·공백 등 의미 없는 코드 변경 |
    | `infra` | Docker Compose · Nginx · 배포 · CI |

  - `scope`는 변경한 소유 디렉터리 기준으로 하나만 씁니다: `collector`, `wiki`, `dags`, `search_rag`, `frontend`, `infra`, `contracts`, `docs`. 여러 영역에 걸친 저장소 공용 변경만 scope를 생략합니다(`chore: ...`).
  - 변경 요약은 영문 명령형 현재 시제로 쓰고(`add`, `fix` — `added`, `fixes` 아님), 소문자로 시작하며 마침표를 붙이지 않습니다. 제목 줄 전체는 72자 이내로 맞춥니다.
  - 본문은 선택이며, 제목과 빈 줄 하나로 띄우고 *무엇*이 아니라 *왜* 바꿨는지를 적습니다.
  - 공용 계약(API JSON, 함수 시그니처, DB 스키마)을 깨는 변경은 type 뒤에 `!`를 붙이고 본문 끝에 `BREAKING CHANGE: <영향과 대응>`을 적습니다.
  - 커밋 하나에는 논리적 변경 하나만 담습니다. 서로 다른 scope의 변경은 커밋을 나눕니다.
  - 예:
    - `feat(collector): reject duplicate source_version via content_hash`
    - `fix(search_rag): return empty list when score is below threshold`
    - `feat(contracts)!: rename reindex_wiki_page argument to page_id`
- **코드 포맷 · 린트 · 테스트**: Python은 `ruff check` / `ruff format`(`backend/pyproject.toml`)과 `pytest`, Vue는 `eslint` / `prettier`(`frontend/`) 기준으로 맞추고, PR 전에 실행 결과를 확인합니다.
