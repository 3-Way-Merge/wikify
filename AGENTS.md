# AGENTS.md — Wikify 에이전트 규칙 (`CLAUDE.md`는 이 파일의 symlink)

세 팀원의 에이전트 세션은 서로의 대화를 볼 수 없고 저장소만 공유합니다. 이 파일은 세션이 달라도 같은 이름과 같은 계약으로 구현하게 하는 규칙만 둡니다. 기능 동결은 12/18, 시연은 12/21입니다(일정은 `docs/PLAN.md` §1).

## 1. 목적과 우선순위

- **서비스**: Notion 필기와 관심 토픽 문서를 문장마다 출처가 달린 개념별 위키로 컴파일하고, 밤마다 새 원문으로 갱신(Dreaming)하며, 출처 기반 RAG 챗봇을 제공합니다.
- **합격 기준**: `README.md` §1.5 시연 대본 10행이 실제로 동작하는 것입니다.
- 필드명·엔드포인트·상태값은 §10의 명세가 기준입니다. 코드와 명세가 어긋난 것을 발견하면 조용히 한쪽에 맞추지 말고 사용자에게 알립니다.

## 2. 세션 작업 원칙

1. **담당 확인**: 파일을 고치기 전에 사용자가 §10 표의 누구인지 확인합니다. 브랜치명(WBS ID)이나 요청으로 알 수 없으면 한 번 묻습니다. 읽기만 하는 요청은 묻지 않습니다.
2. **명세 먼저**: 모델·API·공용 함수·LLM 출력을 다루기 전에 해당 명세를 읽고 이름을 그대로 씁니다. 기억이나 추측으로 이름을 짓지 않습니다.
3. **명세에 없으면 명세부터**: 필요한 필드·엔드포인트·환경변수가 명세에 없으면 같은 PR에서 명세를 먼저 고칩니다. 다른 파트가 쓰는 계약(API JSON, `contracts.py`, DB 스키마)을 바꾸면 PR 설명에 영향받는 파트를 적습니다.
4. **인계 문서 먼저**: MVP 1 기간(12/14~)에는 홍석진이 일정을 맞추려고 다른 파트의 디렉터리도 구현했습니다. 그 디렉터리에서 일을 시작하기 전에 디렉터리의 `README.md`(구현된 것, 임시 구현과 교체 지점, 남은 일)를 먼저 읽고 그 구현과 계약에 맞춰 이어 갑니다.

## 3. 스택과 금지선

- 스택: Django + DRF(gunicorn 2 workers × 4 threads), Vue 3(Vite·Pinia·Vue Router), PostgreSQL 16(원본), Elasticsearch 단일 노드(Nori + `dense_vector`, 힙 1g), Airflow `LocalExecutor`, LangChain + Pydantic v2, 8GB 서버 한 대의 Docker Compose + Nginx. 바꾸려면 팀 합의가 먼저입니다.
- 프론트엔드 라이브러리: 마크다운 렌더는 markdown-it(`html: false`), 에디터는 CodeMirror 6, Diff는 diff2html. 직접 구현하지 않습니다.
- Airflow DAG는 Django ORM·LangChain을 import하지 않고 `POST /api/internal/...`(`X-Internal-Token`)만 부릅니다. 로직은 앱의 서비스 함수에 두고, `backend/dags/`는 얇은 래퍼로만 둡니다.
- 장시간 작업은 DRF 프로세스의 `ThreadPoolExecutor`에서 돌리고 상태는 `Job` 테이블에 둡니다. Redis·Celery·다른 웹 프레임워크는 쓰지 않습니다.

## 4. 소유권 규칙 (표는 §10)

- 다른 사람의 소유 디렉터리는 PR 설명으로 소유자와 합의한 뒤에만 고칩니다(MVP 1 예외는 §2.4).
- `docs/`는 자기 PR에서 고치고 PR 설명에 영향받는 파트를 적습니다. 이 파일의 규칙(§2~§9)과 그 밖의 공동 파일은 팀 합의가 먼저입니다. `backend/requirements.txt`에 자기 파트 의존성을 더하는 것만 예외입니다.
- `backend/config/settings.py`·`urls.py`와 마이그레이션 충돌은 홍석진이 고칩니다. 다른 파트는 연결할 한 줄을 PR 설명에 적습니다.

## 5. 코딩 규칙

1. `views.py`는 요청 검증과 응답만 맡고, 로직은 서비스 함수(`services.py`, 커지면 `docs/SPEC.md` §2의 경로)에 둡니다. 서비스 함수에서 ORM을 직접 쓰고 `repositories.py` 같은 계층은 만들지 않습니다.
2. 3초 이상 걸릴 수 있는 요청은 `202` + `job_id`를 돌려주고, 프론트엔드는 `GET /api/jobs/{job_id}/`를 폴링합니다. JSON 필드와 DB 컬럼은 `snake_case`이고 프론트엔드도 그대로 씁니다. 응답·에러 형식은 `docs/CONVENTIONS.md` §3입니다.
3. 시간은 UTC(ISO 8601)로 저장·전송하고, 화면에 보일 때만 KST로 바꿉니다.
4. 테스트는 `USE_MOCK_LLM=true`에서 통과해야 합니다. `.env.example`의 스위치 이름은 바꾸지 않습니다.
5. 개인 Notion 원문, 토큰, API 키, `.env`는 커밋하지 않습니다. 자격 정보는 `metadata_json`, `job.error_message`, 로그, API 응답에 넣지 않고, DB에 둘 때는 Fernet으로 암호화합니다.

## 6. 모듈 경계

1. `wiki/`는 검색 저장소를 직접 부르지 않고 `backend/search_rag/contracts.py`의 `search_wiki`·`reindex_wiki_page`만 부릅니다. 시그니처와 호출 시점은 그 파일이 기준이고, ES나 `pgvector`로 바꿔도 함수 안만 바꿉니다.
2. 프론트엔드는 `docs/SPEC.md` §7의 경로와 `docs/contracts/api_examples.json`의 예시를 따릅니다.
3. Airflow는 §3의 내부 엔드포인트만 씁니다.

## 7. 도메인 불변식 (일정이 밀려도 지킴)

1. **원문 불변**: `SourceVersion`은 `UPDATE`하지 않습니다. 원문이 바뀌면 새 `version_no`를 만들고, 같은 `(document_id, content_hash)`는 새 레코드를 만들지 않습니다.
2. **위키 이력 불변**: `WikiVersion`은 `UPDATE`·`DELETE`하지 않습니다. 직접 편집, 롤백, 제안 수락은 모두 새 `version_no`입니다.
3. **출처 무결성**: LLM이 쓴 문장마다 실제 `source_chunk_id`와, 그 `body_text`에 일치하는 `quote_text`가 있는지 코드로 검증합니다. 실패하면 1회 재프롬프트하고, 그래도 실패한 문서는 반영하지 않습니다(문서 단위, `docs/SPEC.md` §8.1).
4. **직접 편집 보호**: 기존 내용과의 충돌, 삭제, `user_edited=True` 문서의 변경은 자동 반영하지 않고 `Proposal(status="pending")`으로 만듭니다(`docs/SPEC.md` §8.2).
5. **동시 편집 보호**: 저장 요청의 `base_version_no`가 현재 버전과 다르면 `409 Conflict`입니다.
6. **근거 부족 보류**: 검색 근거가 임계값 미만이면 일반 상식으로 답하지 않고 "현재 위키에서 근거를 찾지 못했습니다."를 반환합니다(`docs/SPEC.md` §7.3).

## 8. 비목표와 Plan B

- 비목표(`docs/PLAN.md` §4)에 닿는 작업은 구현 전에 사용자에게 묻습니다.
- Plan B는 팀이 적용을 정했을 때만 따르고, 에이전트가 먼저 축소 구현을 고르지 않습니다.

## 9. Git

- 브랜치·커밋 형식은 `docs/CONVENTIONS.md` §1이 기준이고 `.githooks/commit-msg`가 검사합니다. 거부되면 `--no-verify`로 넘기지 말고 이름을 고칩니다. 형식을 바꿀 때는 그 절과 훅, `.githooks/commit-msg.test.sh`를 함께 고칩니다.
- `main`에 직접 push하지 않고 PR로 머지합니다. PR 전에 `orca.yaml`의 `lint`·`test`를 돌립니다.

## 10. 소유권과 문서 지도

| 담당 | 영역 | 소유 디렉터리 |
| --- | --- | --- |
| 최수빈 (팀원 1) | 문서 수집 · 인프라 · 인증 | `backend/collector/`, `infra/` |
| 홍석진 (팀원 2) | 컴파일 · Dreaming · 공용 설정 | `backend/wiki/`, `backend/dags/`, `backend/seeds/`, `backend/config/` |
| 김혜현 (팀원 3) | 프론트엔드 · 검색 · RAG 챗봇 | `frontend/`, `backend/search_rag/` |
| 공동 | 계약 · 문서 · 저장소 설정 | 이 파일, `README.md`, `docs/`, `.env.example`, `.github/`, `.githooks/`, `orca.yaml`, 루트 설정 파일, `backend/requirements.txt`, `backend/pyproject.toml` |

| 문서 | 언제 읽는가 |
| --- | --- |
| `docs/SPEC.md` §1~4 | FR·기능별 예정 경로·단위/종합 테스트 기준을 볼 때 |
| `docs/SPEC.md` §5~8 | 아키텍처·환경변수·ES 필드·REST API·LLM 출력·Dreaming 분기를 구현할 때, 목표 구조(로컬 실행)를 볼 때 |
| `docs/DB_SPEC.md` | 모델·마이그레이션·쿼리를 쓸 때(테이블별 앱 배치 포함) |
| `docs/CONVENTIONS.md` | 브랜치·커밋·PR, 코드 스타일, 응답·에러 형식 |
| `docs/WBS.md` · `docs/PLAN.md` | 작업 ID·선행작업, 일정·통합 시나리오·Non-Goals·Plan B, Wikify 전환 로드맵(§5), 12/14 재점검 실행 계획(§6) |
| `docs/TEAM_ALIGNMENT.md` | 초안 대비 기획·아키텍처 재점검 결과, 핵심 로직 3축, 기능별 구현 현황, 12/18 MVP 범위와 팀 합의 체크리스트를 공유·확인할 때 |
| `docs/ARCHIVE_POST_MVP.md` | MVP 최적화 과정에서 덜어낸 확장·방어 설계(구독 CLI, 로컬 폴더 16단계, SSRF IP pinning, SilverBullet·Run 2~9 등)를 추후 재도입할 때 |
| `docs/WIKIFY_HANDOFF.md` | 로컬 실행 구조(Azure 역할, 워크스페이스, 실행 등급, 데몬·MCP)와 Post-MVP 리팩토링을 설계할 때, 현재 HEAD 상태(§3)를 볼 때. 현행 계약은 SPEC·DB_SPEC이 우선 |
| `docs/adr/` | 검색·임베딩(0001), BYOK 키(0002), 구독 CLI(0003), 로컬 실행·Airflow 역할 분리(0004), Dreaming·Compaction 2단계 분리(0005)를 바꾸기 전에 |
| `GLOSSARY.md` | Wikify 용어를 쓸 때 |
| `docs/contracts/` | API 요청·응답 예시 |
| `README.md` + `docs/proposal/` | 기획 의도·시연 대본·결정 기록(교육 과정 산출물). 명세와 다르면 명세가 우선 |
| 디렉터리별 `README.md` | 실행 명령, 인계 상태, 임시 구현과 남은 일 |
| `docs/*.xlsx` | 읽지 않습니다. 위 마크다운이 같은 내용입니다 |

`docs/`에 문서를 더하거나 절 번호를 바꾸면 같은 PR에서 이 표도 고칩니다.
