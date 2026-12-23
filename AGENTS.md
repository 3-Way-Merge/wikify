# AGENTS.md — Wikify 에이전트 규칙 (`CLAUDE.md`는 이 파일의 symlink)

이 저장소에서 작업하는 세션들이 같은 도메인 불변식과 계약으로 일관되게 개발하기 위한 규칙입니다.

## 1. 목적과 우선순위

- **서비스**: 흩어진 원문(Notion·URL·PDF·텍스트·로컬 Markdown)을 문장마다 원문 출처가 코드로 검증된 개념별 위키로 컴파일하고, 증분 갱신(Dreaming)·재구성(Compaction)을 거쳐 SQLite FTS5 + numpy 코사인(기본, 비교용 Elasticsearch Nori + `dense_vector`) 하이브리드 RAG 챗봇을 제공합니다.
- 필드명·엔드포인트·상태값은 [docs/SPEC.md](docs/SPEC.md)와 [docs/DB_SPEC.md](docs/DB_SPEC.md)가 기준입니다.

## 2. 세션 작업 원칙

1. **명세 먼저**: 모델·API·공용 함수·LLM 출력을 다루기 전에 해당 명세를 읽고 이름을 그대로 씁니다.
2. **계약 변경 동기화**: API JSON, `contracts.py`, DB 스키마를 바꾸면 같은 PR/작업에서 명세(`docs/SPEC.md`, `docs/DB_SPEC.md`)를 함께 고칩니다.
3. **모듈 가이드 확인**: `backend/collector/`, `backend/wiki/`, `backend/search_rag/`에서 작업할 때 각 디렉터리의 `README.md`를 먼저 확인합니다.
4. **단일 작업 단위·최소 변경(YAGNI)**: 요청된 작업 1개(`docs/PLAN.md`의 세부 항목 등)를 가장 작은 직접 수정으로 해결합니다. 기존 파일·함수 수정을 우선하고, 요청하지 않은 새 DB 모델·마이그레이션·설정 플래그·환경변수·추상화 계층(`Factory`/`Base` 등)·부가 문서(아카이브·핸드오프·새 로드맵)는 만들지 않습니다.
5. **실증 기반 방어만 작성**: 캐시·재시도·폴백·저빈도 엣지케이스 방어는 현재 작업에서 실제 실패를 막을 때만 넣습니다. 단, §6 도메인 불변식 가드(출처 4단 검증·링크 치환 후 마커 재검증·Proposal 격리·`409` 동시편집 보호)는 단순화 대상이 아니므로 유지합니다.
6. **구현 전 범위 합의**: 수정 파일이 3개 이상이거나 새 파일·DB 마이그레이션·외부 패키지를 추가할 때는 코드를 쓰기 전에 ① 수정/신규 파일 목록 ② 파일별 변경 1줄 요약 ③ 새 파일·패키지 필요 이유를 먼저 보고하고 확인을 받습니다.
7. **종료 전 군더더기 점검·설명 가능성**: 작업 완료 보고 전에 "삭제해도 완료 기준 테스트와 §6 불변식이 그대로 통과하는 추상화·옵션·헬퍼"를 한 번 걸러내고, 사용자가 30초 안에 설명할 수 있도록 핵심 변경 흐름을 3~5줄로 정리합니다.

## 3. 스택과 경계

- **스택**: Django 5.2 + DRF (로컬 `runserver`), Vue 3 (Vite·Pinia·Vue Router), SQLite 3 WAL (기본 단일 진실 공급원, `DB=sqlite`) + SQLite FTS5 BM25·numpy 코사인 검색 색인(`SEARCH_BACKEND=sqlite`), 비교·개발용 PostgreSQL 16 · Elasticsearch 8.15.3 단일 노드 (Nori + 768차원 `dense_vector`, Docker), LangChain + Pydantic v2. 데스크톱은 Docker 없이 실행합니다([ADR 0006](docs/adr/0006-sqlite-standalone-migration.md)). Airflow와 Nginx는 로컬 단독 실행 단순화에서 제거했습니다.
- **프론트엔드 라이브러리**: 마크다운 렌더는 markdown-it(`html: false`), 에디터는 CodeMirror 6, Diff는 diff2html을 씁니다.
- **비동기 작업**: 장시간 작업(수집·컴파일·Dreaming·Compaction)은 DRF 프로세스의 `ThreadPoolExecutor`에서 돌리고 상태는 `Job` 테이블에 둡니다. Redis·Celery는 쓰지 않습니다.

## 4. 코딩 규칙

1. `views.py`는 요청 검증과 응답만 맡고, 로직은 서비스 함수(`services.py`, `compaction.py`, `review/services.py` 등)에 둡니다. 서비스 함수에서 ORM을 직접 쓰고 `repositories.py` 같은 계층은 만들지 않습니다.
2. 3초 이상 걸릴 수 있는 요청은 `202` + `job_id`를 돌려주고, 프론트엔드는 `GET /api/jobs/{job_id}/`를 폴링합니다. JSON 필드와 DB 컬럼은 `snake_case`입니다.
3. 시간은 UTC(ISO 8601)로 저장·전송하고, 화면 표시만 KST로 변환합니다.
4. 테스트는 `USE_MOCK_LLM=true` · `SEARCH_BACKEND=db`에서 외부 키/ES 없이 통과해야 합니다.
5. 개인 원문, 토큰, API 키, `.env`는 절대 커밋하거나 로그·`metadata_json`·`job.error_message`·API 응답에 노출하지 않습니다.

## 5. 모듈 경계

1. `wiki/`는 검색 엔진을 직접 부르지 않고 `backend/search_rag/contracts.py`의 `search_wiki`·`reindex_wiki_page`·`reset_index`만 호출합니다. SQLite FTS5·ES·`pgvector` 사이를 바꿔도 함수 내부만 바꿉니다.
2. 프론트엔드는 `docs/SPEC.md`의 API 경로와 `snake_case` 응답을 따릅니다.

## 6. 도메인 불변식

1. **원문 불변**: `SourceVersion`은 `UPDATE`하지 않습니다. 원문이 바뀌면 새 `version_no`를 만들고, 같은 `(document_id, content_hash)`는 새 레코드를 만들지 않습니다. 원문 삭제는 위키가 한 번도 인용하지 않은 원문만 행을 지우고, 인용된 원문과 토픽이 모은 글(행을 지우면 다음 수집에서 다시 들어옴)은 `SourceDocument.archived_at`으로 숨깁니다. 사용자가 완전 삭제(`orphans=purge`)를 고르면 그 원문만 인용한 문서를 이력째 지운 뒤 남은 인용이 없을 때 원문 행도 지웁니다(`docs/SPEC.md` §4.4).
2. **위키 이력 불변**: `WikiVersion`과 `WikiCitation`은 `UPDATE`하지 않습니다. 직접 편집, 롤백, 제안 수락은 모두 새 `version_no`입니다. 자동 경로(컴파일·Dreaming·Compaction)는 이력을 지우지 않고, 삭제는 사용자가 명시적으로 요청한 경우에만 합니다(원문 삭제에서 고른 완전 삭제 `wiki/compaction.py` `remove_orphan_pages`, 고아 정리 대화상자의 완전 삭제 `wiki/review/services.py` `decide_orphans`, 데스크톱 설정의 전체 초기화). `slug`는 바뀌지 않고 제목은 Compaction 제안 수락으로만 바뀌며, 새 버전마다 `metadata_json["title"]`에 당시 제목을 남겨 롤백이 되돌립니다.
3. **출처 무결성**: LLM이 쓴 문장마다 실제 `source_chunk_id`와 그 `body_text`에 일치하는 `quote_text`가 있는지 코드로 검증합니다(`wiki/validator/citations.py`). 실패 시 1회 수리 재프롬프트하고, 재실패한 문서는 반영하지 않습니다. 검증 대상은 `body_md`이고, `summary_depth=enriched`의 원문 밖 보충(`metadata_json["supplement_md"]`)은 분리 저장·표시하며 RAG 근거가 아닙니다.
4. **직접 편집·충돌 보호**: 기존 내용 교체(`replace`), 삭제(`delete`), Compaction 결과는 자동 반영하지 않고 `Proposal(status="pending")`으로 격리합니다. 사용자가 고친 문장(`sentences_json`의 `user_edited=True`)을 겨눈 교체·삭제는 `reason="user_edited"`이고, Compaction은 그 문장을 글자 그대로 보존해야 합니다. 기존 문장을 건드리지 않는 `add`만 `user_edited=True` 문서에도 자동 반영합니다. 사용자가 원문을 삭제해 인용할 원문이 하나도 남지 않은 문서(고아)를 비우거나 지우는 것은 LLM 결과가 아니라 사용자 요청이라 바로 반영합니다(`docs/SPEC.md` §4.4). 원문 새 버전에서 인용 근거가 모두 사라진 문서는 Dreaming이 이력을 남긴 채 바로 숨기되(`dreaming_orphan`), 삭제를 확인할 수 없거나 사용자가 만든 버전이 있는 문서는 제안으로 격리합니다. 숨긴 문서의 완전 삭제는 사용자가 확인 대화상자에서 고를 때만 합니다(`docs/SPEC.md` §4.2-6).
5. **동시 편집 보호**: 저장 요청의 `base_version_no`가 현재 버전과 다르면 `409 Conflict`입니다.
6. **근거 부족 보류**: 검색 1차 점수 또는 답변 LLM 2차 근거/인용 검증을 통과하지 못하면 `"현재 위키에서 근거를 찾지 못했습니다."`를 반환합니다.

## 7. Git

- 브랜치·커밋 형식은 `docs/CONVENTIONS.md` §1이 기준이고 `.githooks/commit-msg`가 검사합니다(`--no-verify` 금지).
- 작업 완료 후 백엔드 `ruff check .`·`ruff format --check .`·`pytest -q`, 프론트엔드 `npm run lint`·`npm run build`를 확인합니다.

## 8. 문서 지도

| 문서 | 언제 읽는가 |
| --- | --- |
| [README.md](README.md) | 프로젝트 전체 개요, 3축, 실측 평가, 로컬 실행 방법 |
| [docs/SPEC.md](docs/SPEC.md) | 활성 REST API, ES 매핑, 컴파일·Dreaming·Compaction·RAG 계약 |
| [docs/DB_SPEC.md](docs/DB_SPEC.md) | 11개 테이블 스키마(SQLite 기본 · PostgreSQL) 및 불변 제약 |
| [docs/PLAN.md](docs/PLAN.md) | MVP 1~3(M1~M11)의 작업 범위와 결과, 비목표 |
| [docs/VERIFICATION_REPORT.md](docs/VERIFICATION_REPORT.md) | 테스트·ES 검색 평가·실시간 RAG 챗봇 검증 결과 |
| [docs/DESKTOP_VERIFICATION.md](docs/DESKTOP_VERIFICATION.md) | 설치한 데스크톱 앱의 24개 항목 시험 방법·결과·캡처, 다른 OS에서 되풀이하는 프롬프트 |
| [docs/CONVENTIONS.md](docs/CONVENTIONS.md) | 브랜치·커밋 규칙, 코드 스타일, API 응답/에러 형식 |
| [docs/adr/](docs/adr/) | 검색 설계(0001), 로컬 실행(0004), Dreaming·Compaction 분리(0005), SQLite 단독 실행(0006) |
| [GLOSSARY.md](GLOSSARY.md) | 도메인 용어 정의 |
| 디렉터리별 `README.md` | 앱별 파일 역할 및 실행 명령 (`collector/`, `wiki/`, `search_rag/`, `seeds/`, `infra/`) |
