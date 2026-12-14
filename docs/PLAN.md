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
- **파일시스템을 단일 진실 공급원으로 전환(미채택) 및 Local-first 실행 경계** (`docs/adr/0004-local-first-execution.md`, accepted): Local-first 실행(개인 원문 수집·저장·검색·Compile·Dreaming을 사용자 PC에서 실행)은 채택한다. 파일시스템(Markdown 폴더)을 단일 진실 공급원으로 전환하는 방향은 불변 버전 이력(`source_version`, `wiki_version`), 문장-청크 출처 무결성 FK, 동시 편집 `409`, 로컬 Dreaming 배치와 상충하므로 미채택한다. 로컬 PostgreSQL을 단일 진실 공급원으로 유지하는 방향은 채택한다. Markdown 파일을 허용 폴더 입력과 선택적 출력 형식으로 활용하는 방향은 채택한다.
- **임베디드 범용 스크립팅(Space Lua) · 자유 플러그인 · Federation**: 파워유저 중심 복잡도와 보안 부담이 크므로, 자연어 기반 대화형 `WikiSchema`(`FR-06`) 고도화 방향을 유지한다.

### 5.4 Wikify 전환 로드맵

> 근거: `docs/adr/0004-local-first-execution.md`(accepted), `docs/WIKIFY_HANDOFF.md` §1·§4~§7, `docs/SPEC.md` §5(목표 구조)·§7.1·§8.2. 도메인 용어는 루트 `GLOSSARY.md`를 따르며, 각 Run의 WBS 작업 ID(`T29`~`T37`)는 `docs/WBS.md`에 정의한다.
>
> **Run 1 (`T29`, 현재 진행 중 — 로컬 Markdown 수집 및 웹 검증)**: 기존 웹 기반 MVP와 스택(DRF·PostgreSQL 16·ES+Nori·Airflow LocalExecutor·Vue 3)을 유지하면서, 허용 폴더 `inbox/`의 `.md` 파일을 수집(`local_file`)하고 Compile → 위키 → 수집 당시 청크 기반 출처 확인까지 검증한다. 아래 Run 2~9는 Run 1 이후의 후속 전환 단계다.

#### 후속 Run 목록 (Run 2 ~ Run 9)

| Run (WBS) | 목표 | 핵심 결과 | 선행 조건 | 완료 기준 |
| --- | --- | --- | --- | --- |
| **Run 2** (`T30`) | 워크스페이스 및 증분 동기화 | 자동 스캔(초기 전체 스캔·주기적 변경 대조), 변경·삭제·이동 감지, 복원 구조, 로컬 문서의 명시적 자동 반영 동의, 상한 누락 및 목록 50건 제한 해소 | Run 1(`T29`) 완료; 복원 구조(현재 원문 참조·원문 변경 이벤트), 삭제 정책, 자동 반영 동의 스키마·API를 `docs/DB_SPEC.md`·`docs/SPEC.md`에 먼저 확정(`docs/WIKIFY_HANDOFF.md` §4·§7) | ① 허용 폴더 최초 수집·수정 시 새 버전·동일 파일 재스캔 0건·경로 이탈 차단 유지, 임시 파일·부분 저장 안정화 후 읽기 및 중단 후 재스캔 동작. ② **복원 구조**: A → B → A 복원 시 불변 원문 버전(`SourceVersion`)을 중복 생성하지 않고 재사용하되, 현재 원문이 가리키는 버전을 `SourceDocument`에 별도로 가리키고 복원 시점 이력을 원문 변경 이벤트로 기록. ③ **상한 누락 해소**: Run 1의 단일 스캔 상한(파일 100개·합계 20MiB)에서 재스캔해도 상한 뒤의 파일이 계속 빠지는 문제를 증분 동기화로 해소. ④ **명시적 자동 반영 동의**: 아래 Run 2 동의 정책 4원칙과 로컬 문서 기반 위키 본문의 Dreaming 후보 문맥 전송 범위를 구현·검증. ⑤ 삭제 시 기존 위키·인용을 지우지 않고 검토 대상으로 표시하며, `GET /api/sources/` 첫 페이지 50건 제한으로 새 로컬 문서가 자리표시 제목으로 남는 문제를 해소 |
| **Run 3** (`T31`) | 로컬 Dreaming 안정화 | 절전·강제 종료 복구, 놓친 예약 병합 실행, 중단 Job 판별 및 미완료 원문 재개, 중복 실행 방지 강화 | Run 2(`T30`) 완료; 기존 로컬 Airflow `LocalExecutor` 및 `wiki/jobs.py` 중복 방지 구조(`docs/WIKIFY_HANDOFF.md` §5·§7) | ① 절전·종료 중 놓친 예약은 복귀 시 마지막 성공과 미처리 원문을 확인해 한 번으로 합쳐 실행(`docs/adr/0004-local-first-execution.md` Consequences). ② 중단된 Job을 판별하고 작업 유형·입력을 다시 구성해 완료한 원문은 건너뛰고 미완료 원문만 재개. ③ 동일 원문에 대해 `WikiVersion`·`Proposal` 중복 생성 0건, Azure로 개인 Dreaming 요청 0건. ④ 워크스페이스마다 스케줄 소유자는 Airflow 하나로 유지하고 DAG는 내부 HTTP(`X-Internal-Token`)만 호출 |
| **Run 4** (`T32`) | 하드웨어별 실행 등급 | `Lite` / `Standard` / `Advance` 실행 등급 구현, 등급과 검색 모드(`keyword`·`vector`·`hybrid`) 분리, 하드웨어 기준·모델 성능 실측표 | ES 하이브리드 색인·검색(`T16`) 및 Run 3(`T31`) 완료; `docs/adr/0001-wiki-retrieval-design.md`·`0002`·`0003` 확인(`docs/WIKIFY_HANDOFF.md` §5·§7) | ① `Lite`(ES Nori/BM25, 임베딩 생략, 작은 직렬 배치)·`Standard`(BM25+벡터·가능 시 hybrid, 사용자 요청 우선 제한 배치)·`Advance`(hybrid 기반·선택적 재정렬 실험, 병렬도 상향) 세 등급이 모두 동일한 위키·출처 정책과 로컬 Dreaming 단일 모드로 동작. ② 임베딩 불가 시 `hybrid`는 `keyword`로 폴백하고 평가용 `vector`는 명시적으로 실패하며, 모델·차원 변경 시 섞어 검색하지 않도록 재색인 완료를 확인. ③ 동일 문서로 등급별 메모리·CPU·색인 시간·검색 지연·LLM 호출량과 `docs/SPEC.md` §4 Q01~Q08 Hit@3·Q09~Q10 근거 부족 보류 여부를 실측해 하드웨어 기준과 모델을 확정 |
| **Run 5** (`T33`) | 로컬 Markdown 출력 | 수집 문서(`wikify/collected/`) 및 승인 위키(`wikify/exports/`) 선택적 Markdown 내보내기 | Run 2(`T30`) 완료(워크스페이스 구조 `wikify/{inbox,collected,exports,.wikify}`와 제외 규칙); §5.2 항목 6 연계(`docs/WIKIFY_HANDOFF.md` §4·§7) | ① 전용 출력 하위 폴더(`collected/`·`exports/`)에만 쓰고 사용자 입력 파일(`inbox/`)을 덮어쓰지 않음. ② 외부 원본 ID 및 위키 메타데이터(`wiki_page_id`, `version_no`, `user_edited`)·출처 각주를 보존하고, 출력 실패 시 출력만 재시도 가능. ③ 생성한 Markdown 파일의 입력 재수집 건수 0건(출력물 편집을 원문으로 되돌리는 양방향 동기화는 보류) |
| **Run 6** (`T34`) | 로컬 데몬 및 CLI | 백그라운드 로컬 엔진 제어용 데몬(서비스 상태·폴더 권한·변경 감지)과 CLI 진입점, 임의 호스트 폴더 연결 절차 | Run 3(`T31`) 완료; 데몬·CLI 소유 경로 팀 합의(`docs/WIKIFY_HANDOFF.md` §4·§5·§7) | ① 데몬과 CLI가 로컬 DRF API(`202` + `job_id`)만 호출하고 DB를 직접 수정하거나 별도 연산을 실행하지 않음. ② 로컬 API를 외부에 비공개로 두고 UI·CLI 호출 권한과 Airflow 내부 인증(`X-Internal-Token`)을 분리하며 자격 정보를 워크스페이스 파일·로그에 남기지 않음. ③ 웹과 CLI가 동일한 위키 승인본·인용을 반환하고, 호스트 폴더 선택·권한 확인 절차로 허용 폴더를 관리 |
| **Run 7** (`T35`) | MCP 연동 | 외부 AI 에이전트에서 로컬 위키와 근거를 조회하는 읽기 전용 MCP 서버 | Run 6(`T34`) 완료; MCP 소유 경로 및 읽기 전용 범위 팀 합의(`docs/WIKIFY_HANDOFF.md` §5·§7) | ① 최초 MCP는 상태·검색·위키·근거 조회만 허용하고 DB 직접 수정이나 비승인 쓰기 경로를 두지 않음. ② 로컬 데몬 → 로컬 DRF API를 경유해 웹·CLI와 동일한 승인본 및 수집 당시 원문 인용을 반환. ③ 권한 분리 및 자격 정보·절대 경로 비노출 규칙 유지 |
| **Run 8** (`T36`) | Azure 역할 분리 | 공용 토픽 수집·구독 가져오기, 계정 인증·관리 및 워크스페이스 바인딩, 업데이트 배포·복구 | Run 6(`T34`) 완료, 토픽 수집 엔드포인트(`T22`) 구현; Azure-로컬 계약(공개 항목 ID·커서·오프라인 인증·서명 검증)을 `docs/SPEC.md`에 먼저 확정(`docs/WIKIFY_HANDOFF.md` §6·§7) | ① Azure는 공개 토픽 수집·중복 제거만 맡고 로컬이 커서 기반으로 가져와 개인별 관심도·신규성을 판정하며 저장 성공 후에만 진행 위치를 갱신(재전송·중복 수신·Azure 장애 표시 검증). ② `DEV_BYPASS_AUTH`를 제품 경로에서 제거하고 최초 로그인·오프라인 재시작·로그아웃·계정 전환 시 이전 계정 데이터가 노출되지 않음. ③ 배포본 서명 검증과 DB 마이그레이션 전 백업·실패 복구 검증, 개인 원문·위키·임베딩·Dreaming의 Azure 전송 경로 0건 |
| **Run 9** (`T37`) | Desktop WebView | Electron 또는 Tauri 기반 데스크톱 제품 패키징 | Run 6(`T34`)·Run 8(`T36`) 완료; 패키징 크기·메모리·자원 실측 비교 후 Electron/Tauri 선택(`docs/WIKIFY_HANDOFF.md` §1·§7) | ① Desktop WebView에서 기존 Vue 웹 UI를 재사용. ② 앱 창을 닫아도 로컬 데몬과 수집·Dreaming 작업이 지속되고 재열람 시 상태가 이어짐. ③ 워크스페이스 권한과 업데이트 배포·실패 복구가 패키징 환경에서 동작 |

#### Run 2 상세 과제: 로컬 문서의 자동 반영 동의 정책

`docs/adr/0004-local-first-execution.md`(accepted) Consequences와 `docs/SPEC.md` §8.2를 따른다. Run 1에서는 동의 관리를 구현하지 않고 로컬 문서(`local_file`)를 예약 Dreaming 대상에서 모두 제외하며, Run 2에서 아래 정책을 구현한다.
- **문서 단위 동의와 철회**: 자동 반영 동의는 원문 문서(`SourceDocument`) 단위로 받고, 같은 문서의 이후 버전에도 적용한다. 철회할 수 있고, 새 문서에는 기존 동의를 자동으로 적용하지 않는다.
- **묵시적 동의 금지**: 최초 컴파일을 이후 자동 전송에 대한 묵시적 동의로 보지 않는다.
- **컴파일 옵션과 외부 LLM 전송 안내**: 컴파일할 때 "이후 수정본을 Dreaming에 자동 반영" 옵션을 따로 주고, 기본값은 꺼짐이다. 켤 때 수정본이 설정한 외부 LLM으로 전송될 수 있다고 안내한다.
- **위키 본문의 Dreaming 후보 문맥 전송 범위**: 로컬 문서로 만든 위키 문서 본문은 다른 원문의 Dreaming 후보(`_candidates`)로 LLM 문맥에 들어갈 수 있다(사용자가 시작한 컴파일에서 이미 한 번 전송된 내용). Run 2에서 자동 반영 동의의 적용·철회 범위를 정할 때 이 위키 본문 문맥 전송 범위도 함께 다룬다.

#### Run 1에서 확정된 기술적 결정과 후속 Run 미해결 과제

후속 세션에 필요한 기술적 결정과 미해결 과제를 로컬 작업 기록에만 두지 않고 여기에 남긴다.
- **파일 정체성 규칙 (Run 1 확정 → Run 2·5 연동)**: `external_id = "local:" + sha256(f"{folder.id}/{relative_path}")`(고정 70자). `relative_path`는 허용 폴더 기준 POSIX(`/`) 구분자와 Unicode NFC 정규화를 적용해 macOS NFD 파일명 불일치로 새 문서가 생기는 문제를 방지한다. 내용 변경은 기존 `content_hash`로 판정하고, 파일 이동은 새 문서로 인식될 수 있다.
- **폴더 단위 배치 Job과 6분류 집계 (Run 1 확정 → Run 2·3·6 연동)**: 허용 폴더 하나를 `job_type="collect"` Job 하나로 훑고 `start_job_once`로 같은 폴더의 동시 가져오기를 막는다. `result_summary.counts`의 6분류(`created`·`updated`·`unchanged`·`restored_unsupported`·`excluded`·`failed`)는 서로 겹치지 않으며, `source_document_ids`에는 신규·변경 문서만 담아 바뀌지 않은 문서가 컴파일 후보로 자동 선택되지 않게 한다.
- **스캔 상한과 허용 폴더 설정 (Run 1 확정 → Run 2 과제)**: 파일당 1MiB(`MAX_TEXT_BYTES`), 스캔당 100개·합계 20MiB는 `settings` 상수로 두고, 허용 폴더(`LOCAL_SOURCE_ROOTS`)만 환경 변수(기본 비활성)로 둔다. 정규화된 상대 경로 오름차순으로 상한을 적용하므로 재스캔해도 상한 뒤의 파일이 계속 빠지는 문제가 남으며, Run 2 증분 동기화에서 해결한다.
- **원문 목록 첫 페이지 50건 제한 (Run 1 미해결 과제 → Run 2)**: `frontend/src/views/SourcesView.vue`가 `GET /api/sources/` 첫 페이지 50건만 읽어 오므로 원문이 50건을 넘으면 방금 수집한 로컬 문서가 목록에 실리지 않아 자리표시 제목(`"로컬 문서"`)으로 남을 수 있다. Run 2에서 페이지네이션(`next` 추적 등)으로 해소한다.
- **디렉터리 순회 경쟁(TOCTOU)의 남는 위험 (Run 1 보안 수용 → Run 2·6 검토)**: 디렉터리 순회 시점과 `os.open(..., O_RDONLY | O_NOFOLLOW)`로 파일을 여는 시점 사이에 중간 디렉터리가 심볼릭 링크로 교체되는 경쟁(TOCTOU)은 열린 파일의 실제 경로 확인으로 창을 좁히지만 완전히 막지는 못한다. Run 1은 단일 사용자 로컬 실행·읽기 전용 마운트 조건으로 수용하며, Run 2(자동 스캔)·Run 6(로컬 데몬의 호스트 직접 접근)에서 디렉터리 파일 디스크립터 기반 순회 등으로 보강을 검토한다.
- **청크 기반 출처 표시와 전체 원문 뷰어 (Run 1 확정 → 후속 Run)**: Run 1은 `GET /api/chunks/{chunk_id}/`에 `version_no`만 더해 수집 당시 청크 본문과 버전 번호를 표시한다(`original_url`은 `null`, `file://` 링크·절대 경로 미생성). 수집 당시 Markdown 전체를 보여 주는 원문 뷰어와 전용 API는 후속 Run에서 검토한다.
- **Compose 보간 변수와 팀 합의 보류 항목**: `infra/docker-compose.yml`의 `WIKIFY_INBOX_DIR`(기본 `../wikify/inbox`)은 루트 `.env`가 아니라 셸 환경이나 `--env-file`에서 읽힌다(Run 6·9에서 데몬·데스크톱 경로 관리로 대체). `AGENTS.md` §3의 "8GB 서버 한 대 + Nginx" 문구와 `README.md`·`docs/proposal/`의 운영 구조 변경은 팀 합의 뒤에 진행한다(`docs/adr/0004-local-first-execution.md` Consequences).
