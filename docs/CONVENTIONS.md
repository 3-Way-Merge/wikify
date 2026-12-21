# 팀 개발 컨벤션 (`CONVENTIONS.md`)

2주 스프린트 동안 팀원 3명이 대기 없이 병렬 개발하고 안전하게 통합하기 위한 기본 규칙입니다.

---

## 1. Git & 협업 규칙

### 브랜치 전략
- `main`: 항상 시연/실행 가능한 안정 상태를 유지합니다. 직접 push하지 않고 PR로 머지합니다.
- 작업 브랜치 네이밍: `<type>/<WBS-ID>-<short-slug>`
  - 예: `feat/T05-notion-ingest`, `feat/T09-wiki-compiler`, `fix/T16-es-nori-mapping`, `chore/T03-docker-setup`
- Orca 워크트리 이름: 브랜치 이름에서 `/`를 `-`로 바꾼 것 (예: `feat-T05-notion-ingest`)
- `short-slug`는 영문 소문자·숫자·하이픈만 씁니다. Orca는 기본으로 브랜치 앞에 Git 사용자 이름을 붙이므로 브랜치를 명시해 만듭니다: `orca worktree create --name feat-T05-notion-ingest --branch feat/T05-notion-ingest`
- 브랜치 이름과 커밋 제목은 `.githooks/commit-msg` 훅이 커밋할 때 검사합니다. 거부되면 `--no-verify`로 넘기지 말고 이름을 고칩니다.

### 커밋 메시지 (Conventional Commits)
```text
<type>(<scope>): <변경 요약>
```
- **type**: `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `style`, `infra`
- **scope**: 소유 디렉터리 기준 — `collector`, `wiki`, `search_rag`, `frontend`, `infra`, `docs`
  - 커밋 하나에는 scope 하나만 씁니다. 여러 영역에 걸친 저장소 공용 변경만 scope를 생략합니다(`chore: ...`).
- **변경 요약**: 영문 명령형 현재 시제(`add`, `fix`)로 쓰고 소문자로 시작하며 마침표를 붙이지 않습니다. 제목 줄 전체는 72자 이내입니다.
- **본문**(선택): 제목과 빈 줄 하나로 띄우고, 무엇이 아니라 왜 바꿨는지를 적습니다.
- **계약 파괴**: 공용 계약(API JSON, 함수 시그니처, DB 스키마)을 깨는 변경은 type 뒤에 `!`를 붙이고 본문 끝에 `BREAKING CHANGE: <영향과 대응>`을 적습니다.
- 예시:
  - `feat(wiki): add preset wiki_schema seed data`
  - `feat(collector): reject duplicate source_version via content_hash`
  - `chore(infra): pin elasticsearch jvm heap to 1g`

### 버전
- 앱 버전의 앞 두 자리(MAJOR.MINOR)는 사람이 `src-tauri/tauri.conf.json`·`src-tauri/Cargo.toml`·`frontend/package.json`·`backend/pyproject.toml`에서 함께 올리고, 마지막 자리(patch)는 0으로 둡니다.
- 마지막 자리는 CD(`cd-release.yml`)가 `main` 릴리스마다 기존 `v<MAJOR>.<MINOR>.<n>` 태그에서 1씩 올려 태그와 설치 파일 버전에 씁니다. 실제 배포 버전의 기준은 저장소 파일이 아니라 태그입니다.
- 문서만 바뀐 push(`docs/**`, `**/README.md`, `GLOSSARY.md`, `AGENTS.md`, `CLAUDE.md`, PR 템플릿)는 CD가 돌지 않아 버전도 오르지 않습니다. 그래도 릴리스가 필요하면 `workflow_dispatch`에서 `publish_release=true`로 실행합니다.

### PR & 코드 리뷰
- PR 1건당 WBS 작업 1~2개 범위로 작게 유지합니다.
- PR을 만들 때 `.github/PULL_REQUEST_TEMPLATE.md`를 채우고 타 파트 팀원 1명 이상이 확인한 뒤 머지합니다.
  - 최수빈(팀원 1) PR → 홍석진 / 김혜현 검토
  - 홍석진(팀원 2) PR → 최수빈 / 김혜현 검토
  - 김혜현(팀원 3) PR → 최수빈 / 홍석진 검토
- 통합일(MVP 1: 12/11, MVP 2: 12/16, MVP 3 동결: 12/18)에는 E2E 시나리오 통과 후 태그/백업을 남깁니다.

---

## 2. 코드 스타일

### Python (`backend/`)
- **포매터 / 린터**: `ruff check` & `ruff format` (`backend/pyproject.toml` 기준, 줄 길이 100자)
- **타입 힌트**: 서비스 계층과 공용 계약 함수(`search_wiki`, `reindex_wiki_page` 등)에는 타입 힌트를 반드시 씁니다.
- **테스트**: `pytest` 사용, 각 앱 하위 `tests/` 디렉터리에 `test_*.py`로 작성합니다.

### Vue / JavaScript (`frontend/`)
- **구성**: Vue 3 `<script setup>` (Composition API) 통일
- **포매터 / 린터**: ESLint (`frontend/eslint.config.js`) + Prettier (`frontend/.prettierrc.json`)
- **컴포넌트 명명**: 파일명은 `PascalCase.vue` (예: `WikiWorkspace.vue`, `CitationPopover.vue`)

---

## 3. API & 데이터 컨벤션

### URL & JSON 네이밍
- API Prefix: `/api/`
- 리소스 경로: `docs/SPEC.md` §7의 엔드포인트 표가 기준입니다 (예: `/api/wiki/pages/`, `/api/sources/`, `/api/proposals/`). 새 경로는 소문자 복수형으로 짓고 끝에 `/`를 붙이며, 표에 먼저 추가합니다.
- JSON 필드명: 요청·응답 모두 **`snake_case`** 통일

### 표준 응답 / 에러 포맷
- **비동기 작업 시작**: `202 Accepted`
  ```json
  {
    "job_id": "uuid",
    "job_type": "compile",
    "status": "queued"
  }
  ```
- **에러 응답** (4xx / 5xx 공통):
  ```json
  {
    "error_code": "VERSION_CONFLICT",
    "message": "기준 버전이 최신이 아닙니다. 새로고침 후 다시 시도하세요.",
    "detail": {}
  }
  ```
  - 위키 편집 저장(`PUT /api/wiki/pages/{page_id}/`)의 `VERSION_CONFLICT`는 `detail`에 현재 버전 번호(`current_version_no`), 최신 버전 ID(`latest_version_id`), 최신 본문(`latest_body_md`)을 싣습니다. 세 값은 응답 시점의 현재 `WikiVersion` 하나에서 나옵니다(그 버전의 `version_no`, `id`, `body_md`). 위 공통 예시는 형식만 보인 것이며, 정해진 필드가 없는 에러 코드의 `detail`은 빈 객체 `{}`입니다.
    ```json
    {
      "error_code": "VERSION_CONFLICT",
      "message": "기준 버전이 최신이 아닙니다. 새로고침 후 다시 시도하세요.",
      "detail": {
        "current_version_no": 3,
        "latest_version_id": "uuid-of-latest-wiki-version",
        "latest_body_md": "## 최신 서버 본문..."
      }
    }
    ```
  - 주요 에러 코드 예시: `UNAUTHORIZED` (401), `FORBIDDEN` (403, Google 로그인 허용 목록 밖 계정), `NOTION_AUTH_ERROR` (400), `NOTION_UPSTREAM_ERROR` (502), `DUPLICATE_SOURCE` (409), `SOURCE_ARCHIVED` (409, 삭제해 숨긴 원문의 재수집·그 원문을 인용한 버전으로의 롤백), `JOB_IN_PROGRESS` (409, 위키 작업 중의 원문 삭제), `DUPLICATE_TOPIC` (409), `VERSION_CONFLICT` (409), `PROPOSAL_NOT_PENDING` (409), `CITATION_VERIFICATION_FAILED` (422), `LLM_OUTPUT_INVALID` (502), `LLM_KEY_INVALID` (400, 등록한 LLM 키·모델을 공급자가 거부하거나 키를 복호화할 수 없음), `SERVICE_UNAVAILABLE` (503)
  - **구성요소 장애**: 검색 서버(Elasticsearch)나 외부 AI API에 연결할 수 없거나(연결 실패·시간 초과) 그쪽이 요청을 받지 못하면(요청 한도·서버 오류·과부하) 동기 API는 `503`, `error_code` `SERVICE_UNAVAILABLE`, `message` `검색 서버나 외부 AI 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.`, `detail` `{}`를 돌려줍니다. 이미 `202`를 돌려준 비동기 Job은 `failed`가 되고 `error_message`에 `SERVICE_UNAVAILABLE: <같은 문구>`를 남깁니다. 예외 클래스는 `config.exceptions.ServiceUnavailable`이며 세 앱이 함께 씁니다(LLM 호출은 `backend/wiki/llm.py`가 변환). 저장 직후 재색인처럼 응답과 분리된 best-effort 호출의 장애는 `503`으로 바꾸지 않고 로그만 남깁니다.
- **에러 응답 변환 규칙** (`backend/config/exceptions.py`의 `api_exception_handler`, `settings.py`가 연결): DRF가 처리하는 예외를 위 형식으로 바꿉니다.
  - 먼저 DRF와 같은 방식으로 Django의 `Http404`는 `NotFound`로, Django의 `PermissionDenied`는 DRF의 `PermissionDenied`로 바꿉니다. `get_object_or_404`가 내는 예외가 이 경로입니다.
  - `error_code`: 미인증(`NotAuthenticated`, `AuthenticationFailed`)은 `UNAUTHORIZED`, 그 밖에는 예외의 `default_code`를 대문자로 바꾼 것(예: `NOT_FOUND`, `INVALID`, `DUPLICATE_SOURCE`).
  - `message`: 예외의 `detail`이 문자열이면 그 문자열, 아니면 예외의 `default_detail`.
  - `detail`: 예외의 `detail`이 객체나 배열이면 그것, 그 밖에는(문자열이거나 비어 있으면) `{}`.
  - **도메인 에러**(`VERSION_CONFLICT`, `DUPLICATE_SOURCE` 등)는 `config.exceptions.ApiError`를 상속해 `status_code`, `default_code`, `default_detail`을 정하고, `detail`에 실을 값은 생성자에 dict로 넘깁니다. DRF의 `APIException`을 직접 상속하면 `detail`의 숫자가 문자열로 바뀝니다.
  - **처리되지 않은 예외**: DRF가 처리하지 않는 예외는 `500`, `error_code` `INTERNAL_ERROR`, `message` `서버 오류가 발생했습니다.`, `detail` `{}`로 바꿉니다. 예외 문구는 응답과 로그에 남기지 않고, 서버 로그에는 예외 종류와 스택 위치만 기록합니다.

### 시간 · 식별자 · DB 규칙
- **PK**: PostgreSQL 전 테이블 `UUID` 사용 (총 11개 테이블)
- **시간**: DB(`TIMESTAMPTZ`) 및 API(ISO 8601 UTC, 예: `2026-12-07T09:00:00Z`)는 UTC 기준, 프론트엔드 렌더링 시 KST로 변환
- **불변 테이블**: `source_version`, `wiki_version`은 수정(`UPDATE`) 금지, 변경 시 항상 새 `version_no` 레코드 생성
