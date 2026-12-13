# 2주 바이브코딩 실행 계획 (`docs/PLAN.md`, 2026-12-07 ~ 2026-12-20)

> 마일스톤·역할별 MVP 계획·통합 체크포인트·Plan B의 기준 문서입니다. 작업 ID(`T01~T28`)별 선행작업과 완료 기준은 `docs/WBS.md`를 봅니다.

> **목표**: 14일 안에 3인이 병렬 개발로 MVP 1~3 핵심 루프(수집 → 컴파일 → 편집 → Dreaming 검수 → ES 하이브리드 RAG 챗봇 → 자율 수집·타임라인)를 완성하고 12/21 발표 준비로 인계한다.

---

## 1. 전체 마일스톤

| 기간 | 단계 | 핵심 목표 및 체크포인트 |
| --- | --- | --- |
| **Day 1 (12/7)** | **계약 잠금** | Docker Compose 구동, 12개 DB 모델·`snake_case` 예시 JSON·시드 5건·`search_wiki`/`reindex_wiki_page` 계약·`AGENTS.md` 커밋 |
| **Day 2~5 (12/8~11)** | **MVP 1 (코어)** | Notion/URL 수집 → 프리셋 컴파일·출처 검증 → 3단 위키 뷰어·마크다운 에디터·출처 팝오버.<br>**12/11 저녁 1차 E2E 통합** |
| **Day 6~10 (12/12~16)** | **MVP 2 (Dreaming·RAG)** | Google OAuth, Notion 증분 수집, Dreaming Airflow DAG(자동 보강 vs `Proposal`), 모닝 브리핑·Diff·대화형 스키마, ES 하이브리드 색인·검색, RAG 챗봇.<br>**12/16 저녁 2차 E2E 통합** |
| **Day 11~12 (12/17~18)** | **MVP 3 (자율수집·배포)** | 토픽 자율 수집(뉴스/RSS/arXiv) + LLM 신규성 필터, 이슈 변천사 타임라인, 10문항 검색 평가(키워드 vs 벡터 vs 하이브리드), 8GB HTTPS 배포.<br>**12/18 저녁 기능 동결** |
| **Day 13~14 (12/19~20)** | **안정화 버퍼** | 기능 추가 중단, 8GB 메모리 점검, E2E 버그 수정, 3분 데모 리허설 후 12/21 인계 |

---

## 2. 역할별 MVP 세부 계획

### 최수빈 (팀원 1) · 문서 수집 · 인프라 · 인증 (`collector/`, `infra/`)
- **Day 1**: `infra/docker-compose.yml`(PG, ES JVM 1~2GB, Airflow `LocalExecutor`, DRF, Vue) 및 `.env.example` 구성.
- **MVP 1**: Notion Internal Token 단발 수집기(Markdown 변환), URL·PDF·텍스트 단건 입력, `content_hash` 중복 차단, 원문·스니펫 조회 API. *(MVP 1은 `DEV_BYPASS_AUTH`로 우회)*
- **MVP 2**: Google OAuth 로그인·JWT 발급, Notion `last_edited` 증분 수집, 만료 이미지 로컬 영구 저장.
- **MVP 3**: `Topic` CRUD API, 뉴스/RSS/arXiv 정기 수집 + LLM 관련도·신규성 필터, 8GB 실서버 HTTPS 배포·DB 백업·배치 실패 알림.

### 홍석진 (팀원 2) · 핵심 백엔드 · 컴파일 · Dreaming (`wiki/`, `dags/`, `seeds/`, `config/`)
- **Day 1**: `config/` 초기 세팅, 12개 모델 통합 마이그레이션, 가상 시드 원문 5건(초기 2·보강 1·충돌 1·노이즈 1) + 가상 위키 5건 + `api_examples.json` 커밋.
- **MVP 1**: 공용 백엔드 기반(T28, 12/8에 먼저 병합), 프리셋 스키마 3종(`이슈 브리핑`, `논문 리서치`, `개념 위키`), LLM 컴파일 파이프라인(`USE_MOCK_LLM` 스위치 포함), 출처 코드 검증, `[[slug|표시제목]]` 내부 링크, `job_id` 폴링 및 `WikiPage` CRUD·`user_edited`·`409 Conflict` API.
- **MVP 2**: Dreaming 증분 대조 로직(연동 전 `icontains` Mock 사용), Airflow HTTP 래퍼 DAG, `Proposal` 수락/거절·Diff·롤백·모닝 브리핑·대화형 스키마 API.
- **MVP 3**: `WikiVersion` 이슈 변천사 타임라인 API, 자율 수집 → Dreaming 자동 연결, 시연용 골든 데이터 정제.

### 김혜현 (팀원 3) · 프론트엔드 · ES · RAG 챗봇 (`frontend/`, `search_rag/`)
- **Day 1**: Vue 프로젝트 세팅, `api_examples.json` 기반 Mock 레이어, `search_rag/contracts.py` 시그니처 및 Mock 커밋.
- **MVP 1**: 3단 위키 워크스페이스, REST API 연동 기성 마크다운 에디터, `[1]` 출처 스니펫 팝오버, Notion/URL 입력·프리셋 선택·`job_id` 진행률 UI. *(ES·RAG 미포함)*
- **MVP 2**: ES `wiki_sections` 매핑(Nori + `dense_vector`), `reindex_wiki_page`·`search_wiki` 실제 구현, RAG 챗봇 API + 우측 챗봇 패널·출처 이동, 모닝 브리핑·Diff·제안 대기함·대화형 스키마·Google 로그인 UI.
- **MVP 3**: 토픽 등록 UI, 이슈 변천사 타임라인 뷰, 10문항 검색 평가(키워드 vs 벡터 vs 하이브리드 Hit@3), 전체 UI 폴리싱.

---

## 3. 통합 체크포인트 검증 시나리오

1. **12/11 (MVP 1 통합)**: Notion·URL 입력(팀원 1) → 프리셋 컴파일 및 출처 코드 검증(팀원 2) → 3단 화면에서 위키 열람, `[1]` 원문 스니펫 확인, 마크다운 직접 수정 저장(팀원 3).
2. **12/16 (MVP 2 통합)**: Google 로그인·증분 수집(팀원 1) → 야간 Dreaming 실행 및 충돌 `Proposal` 생성(팀원 2) → 모닝 브리핑·Diff 롤백·제안 수락 후 ES 재색인 및 RAG 챗봇 답변 출처 클릭 이동(팀원 3).
3. **12/18 (MVP 3 동결)**: 토픽 등록 후 뉴스/논문 자율 수집·LLM 필터링(팀원 1) → Dreaming 자동 반영·타임라인 API(팀원 2) → 타임라인 UI 확인 및 10문항 검색 평가 완료(팀원 3), HTTPS 실서버 구동 확인.

---

## 4. Non-Goals 및 지연 시 Plan B 컷라인

### 2주 범위 제외 (Non-Goals)
- 회원가입 및 다중 사용자 권한 관리, 지식 그래프 시각화 UI, PDF 내보내기, 경력기술서 생성.

### 지연 시 즉시 적용할 컷라인 (Plan B)
- **Day 7 (12/13) 기준 지연 시**: Google OAuth(`FR-01`)를 사전 발급 단일 데모 계정으로 대체하고, `user_edited` 보호를 문서 단위로 유지한다.
- **Day 10 (12/16) 기준 지연 시**: 토픽 자율 수집(`FR-04`) 채널을 뉴스 API 또는 RSS 1종으로 축소하고, 수집 인박스·제외 피드백 기능은 생략한다.
- **서버 OOM 반복 시**: Elasticsearch 컨테이너를 내리고 PostgreSQL `pgvector`를 활성화해 `search_wiki`와 `reindex_wiki_page` 내부 구현만 교체한다.

---

## 5. Post-MVP 확장 계획 (SilverBullet.md 벤치마킹 기반)

> 2주 MVP 1~3 완료·동결(12/18) 이후 고도화 단계에서 검토·추진할 확장 계획입니다. §5.2의 백로그는 파트 분배 및 기존 DB/API 계약 변경을 포함하지 않으며 실제로 착수할 때 `docs/SPEC.md`·`docs/DB_SPEC.md` 등 명세를 먼저 갱신합니다. 예외로 §5.1의 확장 슬롯 3가지는 Day 1 계약 잠금(T02)에서 이미 명세에 반영했습니다.

### 5.1 Day 1 계약에 반영한 확장 슬롯
향후 Post-MVP 기능을 붙일 때 불변 이력(`wiki_version`) 재컴파일이나 대규모 리팩터링 비용을 줄이기 위해 Day 1 계약에 미리 반영한 자리입니다. 상세는 각 기준 문서를 따릅니다.
- **내부 링크 표기 규약**: `FR-08`의 내부 링크는 문서 제목 문자열 대신 `[[slug|표시제목]]`(표시제목 생략 시 `[[slug]]`)으로 저장한다. 제목 변경·역링크 추출·Transclusion 확장 시 기존 본문을 다시 컴파일하지 않아도 된다. 기준: `docs/SPEC.md` `FR-08`, §8.1.
- **구조화 메타데이터 슬롯**: `wiki_version.metadata_json`(`JSONB`, Null 불허, 기본 `{}`)에 태그, 추출 링크, 미해소 질문(`open_questions`) 등을 담는다. MVP 1~3에서 저장하는 값은 `category`뿐이며 자격 정보를 넣지 않는다. 기준: `docs/DB_SPEC.md` §7, `docs/SPEC.md` §8.1(컴파일 출력의 선택 필드 `metadata`).
- **편집 충돌 응답**: 편집 저장의 `409 VERSION_CONFLICT` 응답 `detail`에 `current_version_no`, `latest_version_id`, `latest_body_md`를 싣는다. 충돌 Diff 병합 UI를 붙일 때 응답 형식을 바꾸지 않아도 된다. 기준: `docs/CONVENTIONS.md` §3, `docs/SPEC.md` §7.2.
- **중앙 패널 구조 (프론트엔드 설계 참고, API 계약 아님)**: 3단 워크스페이스 중앙 패널을 가상 뷰(`page | briefing | proposals | timeline`) 전환 구조로 열어두면 통합 탐색 뷰 확장이 쉬워진다.

### 5.2 Post-MVP 기능 백로그 (파트 미배정)
1. **역링크(Backlinks / Linked Mentions)**: 현재 위키 문서를 `[[...]]`로 참조하는 다른 위키 문서 목록을 자동 집계해 문서 하단 또는 우측 패널에 표시한다(`docs/WBS.md` 보류 항목 `O04` 연계).
2. **가상 페이지(Virtual Pages) 스타일 통합 탐색**: 모닝 브리핑(`FR-13`), 승인 대기 제안함(`FR-14`), 이슈 타임라인(`FR-16`)을 별도 화면으로 분리하기보다 좌측 트리의 시스템 가상 문서처럼 3단 중앙 패널에서 일관된 흐름으로 탐색한다.
3. **인라인 상태 위젯 (Top-Hook 배너)**: 위키 문서 상단·섹션에 `user_edited` 보호 상태와 해당 문서에 대기 중인 Dreaming `Proposal` 건수 및 바로가기 배너를 노출해 열람→검수 동선을 단축한다.
4. **충돌 Diff 복구 흐름**: 편집 저장 `409 Conflict`(`FR-11`) 또는 제안 수락 기준 버전 불일치(`FR-14`) 발생 시 단순 에러 알림 대신 기성 `diff2html` 뷰어로 내 편집본과 최신 서버본을 비교·병합해 재저장하도록 유도한다.
5. **위키 구조화 메타데이터(Frontmatter 역할) 활용**: 컴파일·Dreaming 시 `tags`, `key_entities`, 미해소 질문(`open_questions`, `FR-06`) 등 구조화 속성을 함께 추출해 주제 필터링, Dreaming 매칭, 타임라인 요약 정밀도를 높인다.
6. **Markdown Space Export (외부 PKM 호환)**: PostgreSQL의 최신 `WikiPage`·`WikiVersion`·`WikiCitation`을 YAML Frontmatter(`wiki_page_id`, `version_no`, `user_edited`)와 출처 각주가 포함된 순수 `.md` 폴더로 내보내 SilverBullet·Obsidian·Git 환경에서도 열람·백업할 수 있게 한다.
7. **섹션 단위 Transclusion (`![[slug#section]]`)**: 여러 이슈·개념 위키가 동일 개념 정의를 중복 복제하지 않도록 원본 개념 섹션을 참조 렌더링한다.
8. **선언적 동적 쿼리 블록 (경량 MOC 위젯)**: 임의 스크립팅 대신 미리 정의된 안전한 위젯(예: `{{open_questions}}`, `{{recent_dreaming_updates}}`)을 위키 본문에 삽입해 자동 갱신되는 인덱스 페이지(Map of Content)를 구성한다.

### 5.3 Post-MVP에서도 도입하지 않는 방향
- **Local-First / 파일시스템 SoT 전환**: 불변 버전 이력(`source_version`, `wiki_version`), 문장-청크 출처 무결성 FK, 야간 Dreaming 배치, ES 하이브리드 색인 아키텍처와 상충하므로 유지하지 않는다.
- **임베디드 범용 스크립팅(Space Lua) · 자유 플러그인 · Federation**: 파워유저 중심 복잡도와 보안 부담이 크므로, 자연어 기반 대화형 `WikiSchema`(`FR-06`) 고도화 방향을 유지한다.
