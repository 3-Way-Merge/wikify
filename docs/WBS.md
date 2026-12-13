# WBS 작업 목록 (`docs/WBS.md`)

> 원본 산출물: `docs/LLM_Wiki_프로젝트산출물_12월20일계획_v2.xlsx` (`3. WBS` 시트 기준)
> 에이전트가 `T01~T28`, `O01~O06` 작업 ID를 참조해 담당자·선행작업·완료 기준을 바로 확인하도록 만든 마크다운 스펙입니다.

- **일정**: 2026-12-07 ~ 2026-12-20 (12/7 계약 잠금 → 12/8~11 MVP 1 → 12/12~16 MVP 2 → 12/16~18 MVP 3·동결 → 12/19~20 안정화·인계)
- **담당 매핑**: 최수빈(팀원 1 · `collector/`, `infra/`) · 홍석진(팀원 2 · `wiki/`, `dags/`, `seeds/`, `config/`) · 김혜현(팀원 3 · `frontend/`, `search_rag/`)

---

## 필수 작업 (`T01` ~ `T28`)

> **선행작업 칸에는 시작 전에 `main`에 병합되어 있어야 하는 것만 적습니다.** 다른 파트의 것을 쓰는 작업은 계약(`docs/contracts/api_examples.json`, `contracts.py` 시그니처)에 맞춘 Mock이나 테스트 대체물로 개발하고, 실제 연동은 통합 작업(T13, T21, T25)에서 확인합니다.

| ID | 단계 · 담당 | 작업명 | 기간 | 선행작업 | 연계 산출물 | 완료 기준 |
| --- | --- | --- | --- | --- | --- | --- |
| **T01** | Day1 · 공동 | MVP 범위·Plan B·AGENTS.md 확정 | 12/07 | 없음 | 개요, 요구사항, AGENTS.md | MVP 1~3 범위, 디렉터리 소유권, 지연 컷라인 합의 및 커밋 |
| **T02** | Day1 · 공동 | DB 모델·API 예시 JSON·함수 계약 확정 | 12/07 | T01 | DB 설계, API 계약, 시드 5건 | `models.py`, `snake_case` JSON, `search_wiki`·`reindex_wiki_page` 시그니처 잠금 |
| **T03** | Day1 · 공동 | Docker Compose(PG·ES·Airflow)·Vue 골격 | 12/07~12/08 | T02 | 아키텍처, Docker 설정 | 단일 명령으로 PG·ES(1~2GB)·Airflow(Local)·DRF·Vue 구동 |
| **T04** | MVP1 · 최수빈 | 시연용 가상 원문 5건 검수 & Notion 접근 검증 | 12/08 | T01 | 시연 시드 데이터 | Day 1에 홍석진이 커밋한 가상 필기/기사 5건(초기 2·보강 1·충돌 1·노이즈 1, `docs/PLAN.md` §2)을 수집 파이프라인 입력으로 검수 및 Notion 연동 확인 |
| **T05** | MVP1 · 최수빈 | 2-a Notion API 수집·단건 URL/PDF 입력 | 12/08~12/09 | T02, T04, T28 | `collector/` 수집 API | 지원 블록 Markdown 변환(특수 블록 평문 폴백), 이미지 `bytes SHA-256` 로컬 영구 경로 저장, URL·PDF·텍스트 추출 |
| **T06** | MVP1 · 최수빈 | SourceVersion 불변 저장·content_hash 중복 차단 | 12/09~12/10 | T05 | DB 명세, 원문 적재 | 동일 URL/해시 재수집 차단, 수정 원문은 불변 새 버전과 `SourceChunk` 생성 |
| **T07** | MVP1 · 최수빈 | 원문 목록·스냅샷 조회 API 완성 | 12/10~12/11 | T06 | 원문 조회 API | `source_chunk_id`로 수집 당시 스냅샷 2~3줄 발췌와 원본 URL 반환 |
| **T08** | MVP1 · 홍석진 | 프리셋 WikiSchema 3종·구조화 출력 정의 | 12/08 | T02 | WikiSchema 시드, 출력 JSON | 이슈 브리핑·논문 리서치·개념 위키 프리셋 및 인용 포함 JSON 규격 확정; `GET /api/schemas/` |
| **T09** | MVP1 · 홍석진 | LLM 컴파일 파이프라인(모의 스위치)·내부 링크 | 12/09~12/10 | T08, T04, T28 | `wiki/` 컴파일 모듈 | 시드 데이터 기반 컴파일, `[[slug\|표시제목]]` 내부 링크 매칭, 개발용 모의 LLM 스위치 |
| **T10** | MVP1 · 홍석진 | 출처 코드 검증·job_id 폴링·WikiPage CRUD | 12/10~12/11 | T09, T06 | `wiki/` REST API | 인용 ID·인용문 코드 검증(실패 차단), `202 job_id`, 편집 저장(`user_edited`·`409`). Job 실행은 T28의 것을 쓰고, `reindex_wiki_page` 호출은 단위 테스트에서 대체한 뒤 실제 호출을 T13에서 확인 |
| **T11** | MVP1 · 김혜현 | 3단 위키 뷰어·마크다운 에디터·스니펫 팝오버 | 12/08~12/10 | T02 | `frontend/` 위키 화면 | 예시 JSON 선행 개발, 기성 마크다운 에디터, `[1]` 클릭 시 원문 발췌 팝오버 |
| **T12** | MVP1 · 김혜현 | Notion/URL 입력·프리셋 선택·Job 진행률 UI | 12/10~12/11 | T03 | `frontend/` 온보딩·폴링 UI | 문서 수집 요청 → 2~3초 `job_id` 폴링 → 완료 시 3단 위키 자동 진입 |
| **T13** | MVP1 · 통합(공동) | 1차 통합: 수집→컴파일→에디터·스니펫 E2E | 12/11 | T07, T10, T11, T12, `search_rag/contracts.py` DB Mock(김혜현, `docs/PLAN.md` §2 Day 1) | MVP 1 시연, 통합 체크 | Mock 제거 후 Notion/URL 수집→프리셋 컴파일→에디터 편집·출처 확인 통과 |
| **T14** | MVP2 · 최수빈 | Google OAuth 로그인·JWT 및 수집 오류 재시도 | 12/14 | T13 | 인증 API, 오류 로그 | Google 로그인 연동(지연 시 데모 계정 유지), `NOTION_AUTH_ERROR` 및 재시도 처리 |
| **T15** | MVP2 · 홍석진 | Dreaming 증분 대조·Airflow DAG(보강 vs Proposal) | 12/14~12/15 | T13, T03 | `wiki/` Dreaming 서비스, `dags/` 래퍼 DAG | 독립 함수 구현 후 내부 HTTP 엔드포인트를 호출하는 Airflow DAG 래핑, `user_edited` 보호 및 충돌 시 Proposal 생성 |
| **T16** | MVP2 · 김혜현 | ES Nori+dense_vector 색인·하이브리드 search_wiki | 12/11~12/14 | T10, T11, T03 | `search_rag/` ES 모듈 | 위키 소제목 단위 임베딩·`reindex_wiki_page` 및 `search_wiki(query, top_k, mode)` 완성 |
| **T17** | MVP2 · 김혜현 | RAG 챗봇 API·패널 및 브리핑·Diff·제안·스키마 UI | 12/14~12/15 | T16, T12 | `search_rag/` 챗봇, 검수 UI | 출처 기반 RAG 답변·출처 이동, 모닝 브리핑 카드, `diff2html` 롤백, 제안 수락 UI, Google 로그인 UI |
| **T18** | MVP2 · 홍석진 | Proposal 수락·거절, Diff·롤백, 브리핑, 대화형 스키마 API | 12/15~12/16 | T15 | `wiki/` 검수·스키마 API | 기준 버전 검증 후 제안 수락(재색인 호출), 롤백, 브리핑 집계, LLM 대화 스키마; `POST /api/schemas/` |
| **T19** | MVP2 · 최수빈 | Notion 증분 수집(last_edited)·이미지 재시도 보강 | 12/15 | T14 | 증분 수집 태스크 | 변경 페이지만 증분 수집해 Dreaming DAG에 공급, 만료 이미지 재조회·다운로드 재시도 보강 |
| **T20** | MVP2 · 공동 | 8GB 서버 시험 배포(HTTPS·ES 1~2GB·LocalExecutor) | 12/14~12/15 | T13 | HTTPS URL, 배포 가이드 | 원격 8GB 서버에서 로그인·수집·컴파일·ES 구동 및 메모리 점유율 1차 확인 |
| **T21** | MVP2 · 통합(공동) | 2차 통합: Dreaming·검수·ES RAG 챗봇 E2E | 12/16 | T17, T18, T19, T20 | MVP 2 시연, 실연동 완료 | Dreaming→브리핑·Diff·Proposal 수락→ES 재색인→RAG 출처 이동 전 과정 통과 |
| **T22** | MVP3 · 최수빈 | 2-b 토픽 자동 수집(뉴스·RSS·arXiv)·LLM 필터 & 단위테스트 | 12/16~12/17 | T19 | `collector/` 토픽 수집 서비스·내부 엔드포인트, 단위테스트 | Topic 등록 API, 뉴스/RSS/arXiv 정기 수집 + LLM 관련도·신규성 필터링 및 테스트 증빙 |
| **T23** | MVP3 · 홍석진 | 이슈 타임라인 API·자율수집 Dreaming 연결 & 단위테스트 | 12/16~12/17 | T18 | `wiki/` 타임라인 API, `dags/topic_collect_dag.py` 래퍼, 단위테스트 | `WikiVersion` 기반 타임라인 API, 토픽 통과 문서의 Dreaming 연결을 시드 원문으로 만든 테스트로 검증 |
| **T24** | MVP3 · 김혜현 | 토픽·타임라인 UI, 10문항 검색 비교 평가 & 화면 증빙 | 12/16~12/17 | T17 | 타임라인 UI, 검색 비교표 | 토픽 등록·이슈 변천사 타임라인 구현, 10문항 키워드 vs 벡터 vs 하이브리드 Hit@3 측정 |
| **T25** | MVP3 · 통합(공동) | 기능 동결·최종 E2E 통합 및 회귀 점검 | 12/18 | T21, T22, T23, T24 | 종합테스트 결과(IT01~09) | 12/18 기능 동결, HTTPS 실서버에서 MVP 1~3 전체 시연 시나리오 무오류 확인, T22가 실제로 수집한 문서가 Dreaming에 연결되는 것 확인 |
| **T26** | 마감 · 공동 | 11개 산출물·데모 데이터·DB 백업/알림 확정 | 12/18 | T25 | 11개 탭, 백업 스크립트 | 실제 커밋 링크·화면 증빙·평가 실측 기록, DB 백업 및 배치 실패 알림 점검 |
| **T27** | 안정화 · 공동 | 예비 버퍼(8GB 메모리 점검·결함 보완) 및 12/20 인계 | 12/19~12/20 | T26 | 최종 배포본, 발표 인계 | 19~20일 결함 보완 및 3분 데모 리허설 완료 후 12/21 발표 준비로 인계 |
| **T28** | MVP1 · 홍석진 | 공용 백엔드 기반(Job 실행·조회, 인증 우회, 에러 응답 형식) | 12/08 | T02 | `wiki/jobs.py`, `config/` 인증·에러 처리 | `start_job`으로 만든 Job이 `GET /api/jobs/{job_id}/`에서 `succeeded` 또는 `failed`로 조회되고, `DEV_BYPASS_AUTH=false`면 보호 API가 표준 에러 형식의 401을 반환 |

---

## 선택 · 확장 · Plan B 작업 (`O01` ~ `O06`, 초기 상태: 보류)

| ID | 분류 · 담당 | 작업명 | 선행작업 | 연계 산출물 | 완료 기준 |
| --- | --- | --- | --- | --- | --- |
| **O01** | 선택 · 최수빈 | 수집 인박스(Staging) 및 제외 사유 피드백 루프 | T22 | 인박스 API, 제외 프롬프트 | 자율 수집 기사 1차 검수(대기/채택/제외) 및 제외 사유를 다음 필터링 프롬프트에 반영 |
| **O02** | 선택 · 김혜현 | 위키 문서 외부 읽기 전용 공유 링크(`is_public`) | T24 | 공유 페이지 UI | 다중 사용자 권한 없이 고유 URL로 특정 이슈·논문 위키를 외부 읽기 전용 공유 |
| **O03** | 선택 · 홍석진 | 문단 단위 세밀 `user_edited` 보호 고도화 | T18 | 문단 잠금 로직 | 문서 단위 보호에서 섹션/문단 단위 선택적 보호로 확장(일정 여유 시) |
| **O04** | 선택 · 홍석진 | 위키 백링크(역참조) 목록 및 연결 추천 | T09 | 백링크 조회 API | `[[slug\|표시제목]]` 링크 기준으로 현재 문서를 참조하는 다른 위키 목록 표시 |
| **O05** | PlanB · 김혜현 | 8GB OOM 대비 PostgreSQL `pgvector` 폴백 모듈 | T20 | `pgvector` 대체 모듈 | 서버 OOM 반복 시 ES를 내리고 `search_wiki`·`reindex_wiki_page` 내부만 `pgvector`로 전환 |
| **O06** | 선택 · 홍석진(백엔드)·김혜현(설정 화면) | LLM 키 직접 등록(BYOK)·모델 선택 (FR-21), 이어서 구독 요금제 CLI 연동 | T10 | `/api/llm-settings/`, `llm_credential`, 설정 화면 | 키 하나를 등록하면 공급자를 인식해 채팅(그리고 가능하면 임베딩)에 쓰고 모델을 고를 수 있음. 키 원문은 응답·로그·DB 평문에 없음 (2026-12-11 사용자 결정으로 착수) |
