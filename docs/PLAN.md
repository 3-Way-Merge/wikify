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

## 5. Post-MVP 확장 및 아카이브 안내

> 2주 MVP(12/18 동결) 범위 밖의 확장 백로그(SilverBullet 벤치마킹, Wikify Run 2~9, 구독 CLI, 로컬 폴더 16단계 보안 방어 등)는 핵심 계획의 가독성을 위해 `docs/ARCHIVE_POST_MVP.md`로 아카이빙했습니다.
> - **Day 1 계약에 유지된 확장 슬롯**: `[[slug|표시제목]]` 내부 링크 규약, `wiki_version.metadata_json` JSONB 슬롯, 편집 충돌 `409` 응답의 최신 본문 반환.
> - **유지 원칙 (`docs/adr/0004-local-first-execution.md`)**: Local-first 실행(로컬 PostgreSQL SoT + Elasticsearch 파생 색인 + Azure 공용 서버 분리)을 채택하며, 파일시스템(Markdown 폴더)을 DB로 전환하지 않습니다.

---

## 6. 2026-12-14 재점검 기준 실행 계획 (12/18 MVP 컷라인 및 후속 전환)

> 기준 문서: `docs/TEAM_ALIGNMENT.md`, `docs/adr/0004-local-first-execution.md`(보완), `docs/adr/0005-dreaming-compaction-split.md`.
> 12/14 기준 핵심 백엔드(Compile·출처 검증·Dreaming 토큰 스코핑·Compaction 2단계 분리·제안 검수·Diff/롤백·UI)는 605개 백엔드 테스트 통과까지 구현을 마쳤다. 남은 기간은 비어 있는 AI/Data 핵심 축(ES 하이브리드 검색·실측 평가·토픽 수집)에 집중한다.

### 6.1 Phase 1 — 12/18 기능 동결 전 반드시 완료할 MVP (P0)

| 우선순위 | 작업 | 완료 기준 |
| --- | --- | --- |
| **P0-1** | **ES Nori + `dense_vector` 실제 색인·하이브리드 검색** | `backend/search_rag/es_client.py` 구현, `contracts.py`의 `search_wiki`·`reindex_wiki_page` 교체, `chatbot.py`의 `vector`/`hybrid` 보류 관문(`RAG_SCORE_THRESHOLD_VECTOR`) 연동 |
| **P0-2** | **10문항 검색 비교 평가 실측 (FR-20)** | `keyword` vs `vector` vs `hybrid` `Q01~Q08` Hit@3 수치와 `Q09~Q10` 근거 부족 보류율 실측 표 확보 (5+5 개발 세트로 임계값 결정) |
| **P0-3** | **토픽 자율 수집 최소 1종(`arXiv` + RSS) + 전체 E2E 시연 검증** | `POST /api/internal/topics/collect/`(arXiv·RSS 수집 + `light=True` 신규성 필터) 구현 후 Dreaming 연계, Docker 전체 스택에서 시연 대본 10행 + Compaction Diff 승인까지 실구동 확인(실제 BYOK LLM 키 1회 이상 검증) |

**12/18까지 건드리지 않는 범위 (Phase 2~3 이연)**
- Run 2~9 (로컬 폴더 증분 동기화·동의 정책, 로컬 데몬/CLI, MCP 서버, Desktop WebView 패키징)
- 구독 CLI(`claude -p` / `codex exec`) 실호출 검증 (BYOK API 키 단일 경로로 통일)
- Notion `last_edited` 증분 수집, SilverBullet 백로그(역링크·Transclusion 등)

### 6.2 Phase 2 — 12/19 이후 아키텍처 전환 및 포트폴리오 완성

1. **모노레포 내 로컬/서버 배포 분리**:
   - `infra/docker-compose.local.yml`: 로컬 PC 실행용 (`PG + ES + DRF + Vue`, **Airflow 제거**, 내장 경량 스케줄러 + 절전·종료 복귀 시 놓친 Dreaming 1회 병합 실행).
   - `infra/docker-compose.server.yml`: Azure VM 1대용 (인증 + **실제 멀티스텝 Airflow DAG**: `토픽 조회 → arXiv/RSS 병렬 수집 → 정규화·중복 제거 → 신규성 필터·저장 → 실패 알림`).
2. **문서·포트폴리오 다이어트**: `README.md`와 ADR을 *"AX/데이터 파이프라인 중심 LLM Wiki · Dreaming/Compaction · 하이브리드 RAG"* 스토리 하나로 정리하고 실측 수치(Hit@3, 보류율, 토큰 절감, 메모리)를 반영.

### 6.3 Phase 3 — 장기 제품화 확장

- Desktop WebView(Tauri/Electron) 패키징(기존 Vue 프론트엔드 재사용)
- 2단 RAG 드릴다운(위키 섹션 검색 부족 시 `wiki_citation` FK를 따라 원문 `source_chunk` 재조회)
- 로컬 폴더 증분 동기화·명시적 동의 정책(Run 2) 및 읽기 전용 MCP 서버(Run 7)
