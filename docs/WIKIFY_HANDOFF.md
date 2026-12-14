# LLM Wikify 로컬 실행 구조와 리팩토링 Handoff

2026-12-14 · 코드 확인 기준 `1f112b4` · 대상은 다음 설계·구현 세션과 세 파트 담당자입니다.

**첫 목표는 사용자 PC 한 대에서 브라우저로 전체 흐름을 검증하는 것입니다.** 사용자가 지정한 폴더와 Notion에서 원문을 읽고, Compile과 Dreaming을 거쳐 만든 위키를 Vue에서 편집하고 근거와 함께 질의합니다. Azure에는 공용 업무 세 가지만 둡니다.

이 문서에서 **확정**은 사용자가 정한 제품 방향, **제안**은 다음 세션에서 검증할 구현안입니다. 현재 실행 계약은 [SPEC](SPEC.md), [DB_SPEC](DB_SPEC.md), [공용 계약](contracts/), [협업 규칙](../AGENTS.md)이 기준입니다. 이 문서만으로 기존 API·스키마·MVP 배포 목표가 변경되지는 않습니다.

## 1. 확정한 경계

| 영역 | 결정 | 이유와 제약 |
| --- | --- | --- |
| 핵심 백엔드 | Django + DRF에서 LLM API를 사용해 Compile과 Dreaming 수행 | 여러 입력을 개념별 위키로 통합하고 변경을 검증하는 곳을 한 곳으로 유지 |
| 앞단 | Notion·뉴스·논문·로컬 폴더 수집 모듈 | 수집 경로가 달라도 같은 원문 버전과 청크를 생성 |
| 뒷단 | RAG 챗봇과 웹 기반 Markdown 에디터 | 같은 승인본을 검색하고 편집하며 근거와 이력을 추적 |
| 로컬 인프라 | PostgreSQL 16, Elasticsearch + Nori, Airflow LocalExecutor 유지 | 현행 쿼리·잠금·검색 평가·DAG를 재사용. 저사양 기기에서도 이들의 고정 비용은 남음 |
| 실행 위치 | **Dreaming은 Local 단일 모드**. 개인 데이터 처리와 작업 상태는 사용자 PC에 둠 | PC가 꺼진 동안 실행되지 않음. 외부 LLM을 쓰면 선택된 문맥은 해당 공급자로 전송됨 |
| UI와 도구 | 브라우저에서 Vue를 먼저 검증. 로컬 데몬에 CLI와 MCP가 연결될 수 있게 설계 | WebView 데스크톱 패키징은 이후 단계. Electron과 Tauri 선택은 보류 |
| Azure | 공용 토픽 수집, 사용자 계정 인증·관리, 업데이트 배포 | 개인 원문·위키·임베딩·Dreaming 실행·동기화·백업은 이번 Azure 범위에서 제외 |
| 실행 등급 | Lite / Standard / Advance | 하드웨어 등급에 따라 자원 사용량 조절. 세 등급 모두 같은 위키 및 출처 정책 사용 |

사용자 수에 비례하는 개인별 수집·저장·검색 작업을 각 PC로 옮기는 것이 목적입니다. Azure VM의 최대 수용 인원이나 로컬 최소 사양은 측정하지 않았습니다. 기존 외부 모델의 추론 비용과 호출 한도는 실행 위치를 옮겨도 남습니다.

## 2. 목표 구조와 데이터 흐름

```mermaid
flowchart TB
  subgraph AZ["Azure"]
    feeds["공용 뉴스·논문 수집"]
    auth["계정 인증·관리"]
    releases["업데이트 배포"]
  end
  subgraph PC["사용자 PC · Wikify 워크스페이스"]
    folder["허용된 폴더"] --> collect["Collector"]
    collect --> source["PostgreSQL · 원문 버전과 청크"]
    source --> core["DRF · Compile / Dreaming"]
    core --> check["문장별 출처 검증과 변경 정책"]
    check -->|검증된 생성·보강| wiki["PostgreSQL · 위키 승인본과 이력"]
    check -->|충돌·삭제·편집 보호| proposal["Proposal"]
    proposal -->|수락·버전 확인| wiki
    wiki -->|커밋 후 재색인| es["ES · wiki_sections"]
    es --> search["search_wiki"]
    search -->|관련 위키 후보| core
    search --> chat["RAG 챗봇"]
    wiki <-->|조회·버전 저장| editor["Markdown 에디터"]
    ui["Vue 웹 UI"] --> chat
    ui --> editor
    tools["CLI / MCP"] --> daemon["로컬 데몬"]
    daemon --> api["로컬 DRF API"]
    airflow["Airflow"] -->|내부 HTTP| api
    api --> collect
    api --> core
    api --> search
  end
  notion["Notion"] --> collect
  feeds -->|로컬에서 가져오기| collect
  auth -->|인증| api
  releases -->|배포본| daemon
  core <-->|선택된 문맥과 구조화 결과| llm["사용자가 설정한 LLM API"]
```

그림의 두 PostgreSQL 상자는 같은 DB의 논리적 영역입니다. Vue의 조회·편집·챗봇도 DRF를 통합니다. 파일과 ES는 승인본을 직접 수정하지 않습니다.

1. **수집** — Azure에서 공개 항목을 한 번 수집합니다. 로컬 Collector가 필요한 항목을 가져와 개인별 관심도·신규성을 판단합니다. Notion 개인 토큰과 로컬 경로는 PC에 둡니다.
2. **Compile** — 선택된 원문 청크와 스키마를 바탕으로 위키 초안을 생성합니다. 입력에 포함된 청크 ID와 실제 인용 구간을 검증하고 한 번 재시도합니다. 재실패 시 해당 작업을 실패로 기록하고 기존 승인본을 유지합니다.
3. **Dreaming** — 로컬 Airflow가 내부 HTTP로 실행을 요청합니다. 미처리 최신 원문에서 바뀐 청크를 고르고 관련 위키와 대조합니다. 안전한 보강은 새 버전에 반영하고 충돌·삭제·보호 대상 변경은 검토 대기 상태로 둡니다. 원문별 성공과 실패를 구분합니다.
4. **조회와 편집** — 승인본의 H2/H3 섹션을 색인합니다. 챗봇은 이번 검색 결과의 인용을 원문까지 연결하고 근거가 부족하면 보류합니다. 에디터는 `base_version_no`로 동시 편집을 확인하고 불일치 시 409를 처리합니다. 직접 편집·수락·롤백은 모두 새 버전을 추가합니다.

## 3. 다음 세션에서 먼저 확인할 코드

> 아래 표는 `feat/T21-mvp1-demo` HEAD 상태와 Wikify 전환 Run 1(`T29`, `docs/adr/0004-local-first-execution.md` accepted, `GLOSSARY.md` 용어 기준)에서 추가하는 로컬 수집 경로를 반영한 기준입니다. 후속 단계 일정과 완료 기준은 `docs/PLAN.md` §5.4와 `docs/WBS.md`(`T29`~`T37`)를 봅니다.

| 확인 지점 | HEAD 기준 상태와 수정 방향 |
| --- | --- |
| [로컬 Compose](../infra/docker-compose.yml) | PostgreSQL 16·ES(Nori)·Airflow LocalExecutor·backend·frontend 서비스가 있음. Run 1에서 호스트 입력 폴더(`WIKIFY_INBOX_DIR`, 기본 `../wikify/inbox`)를 `/data/wikify/inbox:ro`로 읽기 전용 마운트하고 `.gitignore`에 `/wikify/`를 추가함. `WIKIFY_INBOX_DIR`은 루트 `.env`가 아니라 셸 환경이나 `--env-file`에서 읽히며, 기능 활성화는 `.env`의 `LOCAL_SOURCE_ROOTS`(기본 비활성)로 제어 |
| [수집 저장](../backend/collector/ingest/storage.py) · `collector/ingest/local_folder.py` · [DB 명세](DB_SPEC.md) | `save_source_version`은 동일 문서의 같은 `content_hash`를 재저장하지 않음(단발 text/pdf는 내용 기반 ID). Run 1에서 `SourceDocument.SourceType.LOCAL_FILE`("`local_file`")과 로컬 폴더 수집(`GET /api/sources/local-folders/`, `POST /api/sources/local/`, `GET /api/chunks/{chunk_id}/`의 `version_no`)을 추가함(`docs/SPEC.md` §7.1). 파일 정체성은 `external_id = "local:" + sha256(f"{folder.id}/{relative_path}")`(POSIX `/` + Unicode NFC 정규화)로 고정하고, 폴더 단위 배치 Job(`start_job_once`)으로 6분류(신규·변경·변경 없음·복원 미지원·제외·실패)와 상한(파일당 1MiB, 스캔당 100개·합계 20MiB)을 결정론적 상대 경로 순으로 적용함. A → B → A 복원은 `restored_unsupported`로 표시만 하고 기존 수집본을 유지하며, 근본 복원 구조와 상한 뒤 파일 누락 해소는 Run 2 과제. 디렉터리 순회와 `O_NOFOLLOW` 파일 열기 사이의 중간 디렉터리 심볼릭 링크 교체 경쟁(TOCTOU)은 열린 파일 실제 경로 확인으로 창을 좁히되 잔여 위험으로 남김(단일 사용자 로컬·읽기 전용 마운트 조건, Run 2·6에서 보강 검토) |
| [컴파일](../backend/wiki/compiler/service.py) · [출처 검증](../backend/wiki/validator/citations.py) | 생성과 문장별 출처 코드 검증 로직을 변경 없이 재사용함(로컬 문서도 최신 `SourceVersion` 청크로 컴파일). 문자열 일치만으로 주장의 의미까지 보장되지는 않음 |
| [Dreaming](../backend/wiki/services.py) · [Job](../backend/wiki/jobs.py) | 미처리 버전 선택, 이전 청크 제외, 원문별 처리, 중복 작업 방지(`start_job_once`·advisory lock) 구현. Run 1에서 `select_sources()`가 `local_file` 로컬 문서를 컴파일 여부와 상관없이 모두 제외하도록 제한함(`docs/SPEC.md` §8.2, `docs/adr/0004-local-first-execution.md` Consequences). 문서 단위 명시적 자동 반영 동의(기본 꺼짐·철회 가능)와 로컬 문서 기반 위키 본문의 Dreaming 후보(`_candidates`) 문맥 전송 범위는 Run 2 과제. 공통 Dreaming 키와 전체 문서 조회는 단일 워크스페이스를 전제 |
| [버전](../backend/wiki/versions.py) · [검색 계약](../backend/search_rag/contracts.py) | 커밋 후 재색인 훅이 있음. 현재 HEAD의 `search_wiki`는 PostgreSQL 최신 위키 버전을 질의마다 읽어 섹션 단위 **DB BM25**로 계산함(임베딩이 없어 `vector`·`hybrid`도 keyword BM25로 내려감). `reindex_wiki_page`는 **no-op**임. ES 하이브리드 색인·검색(`T16`) 합류 전까지 DB BM25 동작과 실검색(ES) 통과 여부를 구분해 기록 |
| [토픽 DAG](../backend/dags/topic_collect_dag.py) · [Dreaming DAG](../backend/dags/dreaming_dag.py) | 기존 내부 HTTP 호출(`X-Internal-Token`) 유지. `POST /api/internal/dreaming/run/`은 연결되어 있으나, `topic_collect_dag`가 호출하는 토픽 수집 엔드포인트(`POST /api/internal/topics/collect/`)는 현재 HEAD에 미구현되어 **404**를 반환함(`T22` 범위). 향후 Azure 공용 수집과 로컬 개인 가져오기를 분리(Run 8) |
| [웹 워크스페이스](../frontend/src/views/WorkspaceView.vue) · [원문 화면](../frontend/src/views/SourcesView.vue) · [원문 추가 폼](../frontend/src/components/SourceAddForm.vue) · [출처 패널](../frontend/src/components/CitationInspector.vue) | 위키 워크스페이스 화면 파일 이름은 `WorkspaceView.vue`임(이전 기록의 `WikiWorkspace.vue`는 존재하지 않음). 웹 화면 이름과 디스크 워크스페이스(`wikify/`)의 수명은 별도로 관리함. Run 1에서 `SourceAddForm.vue`에 "로컬 폴더" 탭(허용 폴더 선택·가져오기·결과 수·복원 미지원/상한 안내), `SourcesView.vue`에 `local_file`("로컬 문서") 표시, `CitationInspector.vue`에 원문 유형·수집 당시 버전 번호(`version_no`) 표시를 추가함(`original_url`은 `null`, `file://` 링크·절대 경로 미표시). 알려진 제한: `SourcesView.vue`가 `GET /api/sources/` 첫 페이지 50건만 읽어 오므로 원문이 50건을 넘으면 새 로컬 문서가 자리표시 제목(`"로컬 문서"`)으로 남을 수 있음(Run 2 과제). 수집 당시 전체 원문 뷰어는 후속 Run 과제 |

다음 세션은 먼저 현재 HEAD와 위 상태의 차이(`T16` ES 검색 및 `T22` 토픽 수집 엔드포인트 구현 여부)를 확인합니다. ES 검색이 합쳐지기 전까지는 DB BM25 결과와 ES 실검색 통과 여부를 구분해 기록하고, 로드맵 Run 2(`T30`)부터는 `docs/PLAN.md` §5.4와 `docs/adr/0004-local-first-execution.md`(accepted)를 기준으로 명세를 먼저 갱신한 뒤 착수합니다.

## 4. 워크스페이스와 로컬 폴더 수집

**확정** — 온보딩에서 사용자가 수집 경로를 지정하면 기존 파일을 가져오고 이후 변경도 자동 수집합니다. 수집 모듈이 같은 워크스페이스에 Markdown을 직접 생성하는 옵션을 검토합니다.

**제안** — 첫 버전은 한 로컬 설치에서 활성 워크스페이스 하나를 사용합니다. 설정, 허용 경로, DB·ES 볼륨이 한 단위입니다. 폴더를 바꾸는 것만으로 계정이나 데이터가 격리되지는 않습니다. 계정 전환 시 이전 데이터가 보이지 않도록 바인딩을 먼저 검증합니다. 다중 워크스페이스는 Job 중복 키, DB 조회, ES 색인, 볼륨까지 분리한 뒤 엽니다.

```text
Wikify/                     사용자가 지정한 예시 루트
├── inbox/                  사용자가 작성하거나 복사한 원문
├── collected/              선택적 Notion·뉴스·논문 Markdown 출력
├── exports/                선택적 위키 내보내기
└── .wikify/                로컬 설정과 수집 상태, 감시 제외
```

- PostgreSQL이 수집된 원문 버전과 승인 위키의 기준입니다. ES는 재생성할 수 있는 색인입니다. DB와 ES의 물리 파일은 관리 볼륨에 두고 감시 대상에서 제외합니다.
- **웹 온보딩**에서는 로컬 데몬이나 실행기가 호스트에서 허용한 경로 목록을 Vue에 제공합니다. 브라우저의 경로 문자열만으로 컨테이너에 접근 권한이 생기지 않습니다. 첫 검증은 사전 마운트한 읽기 전용 입력 폴더를 화면에서 선택하고, 임의 경로 추가는 호스트의 폴더 선택·권한 확인 절차로 확장합니다.
- **수집 방식**은 초기 전체 스캔과 주기적 변경 대조로 시작합니다. 임시 파일, 숨은 설정, 허용 루트 밖으로 연결되는 심볼릭 링크, 출력 폴더를 제외합니다. 부분 저장 중인 파일은 안정화 후 읽고 중단 후 재스캔합니다.
- **파일 정체성**은 내용 해시와 분리합니다. 첫 안은 워크스페이스 안의 정규화된 상대 경로에서 고정 길이 ID를 만들고, 내용 변경만 같은 문서의 새 버전으로 처리합니다. 이동은 새 문서로 인식될 수 있습니다. 삭제는 기존 위키나 인용을 지우지 않고 검토 대상으로 표시하는 방안을 명세화합니다.
- **Markdown 출력**은 수집 성공 후 선택적으로 생성합니다. 같은 지정 루트 안의 전용 출력 하위 폴더에만 쓰고 사용자 파일을 덮어쓰지 않습니다. 외부 원본 ID를 보존하고 실패 시 출력만 재시도합니다. 생성한 파일을 다시 입력으로 소비하지 않습니다. 출력물 편집을 원문으로 반영하는 양방향 동기화는 보류합니다.
- **회귀 사례**로 A → B → A 복원을 검증합니다. 과거 해시 중복 제거와 과거 문단 제외가 동시에 작동하면 복원 이벤트를 놓칠 수 있습니다. 불변 버전을 중복 생성하지 않고 현재 원문 선택과 변경 이벤트를 어떻게 기록할지 DB 명세에서 먼저 결정합니다.

## 5. 실행 등급과 작업 복구

세 등급의 이름은 확정했습니다. 아래 배치는 **성능 실험안**입니다. RAM·GPU 컷오프와 모델은 실측 전 고정하지 않습니다.

| 항목 | Lite | Standard | Advance |
| --- | --- | --- | --- |
| 검색 | ES Nori/BM25 | BM25 + 벡터, 가능할 때 hybrid | 동일한 hybrid 기반, 선택적 재정렬 실험 |
| 임베딩 | 생성 생략 | 지원되는 공급자 또는 검증한 로컬 모델 | 가속 가능한 로컬 모델과 배치 크기 비교 |
| 백그라운드 | 작은 배치, 직렬 실행 | 사용자 요청 우선, 제한된 배치 | 여유 자원에 따라 병렬도 상향 |
| 공통 | 로컬 Dreaming | 로컬 Dreaming | 로컬 Dreaming |

Lite에서도 DRF·PostgreSQL·ES·Airflow와 LLM 기반 Compile/Dreaming 흐름을 유지합니다. 생성 모델이 미설정이면 수집·검색은 허용하고 생성 작업에는 설정 필요 상태를 안내하는 안을 검토합니다. **등급과 검색 모드**(`keyword`, `vector`, `hybrid`)는 별개입니다. 임베딩 불가 시 hybrid는 keyword로 내려가고 평가용 vector는 명시적으로 실패합니다. 모델·차원이 바뀌면 섞어 검색하지 않도록 재색인 완료를 확인합니다. [검색 ADR](adr/0001-wiki-retrieval-design.md), [BYOK ADR](adr/0002-byok-llm-keys.md), [CLI ADR](adr/0003-subscription-cli-wrapper.md)을 함께 확인합니다.

**실행 책임 제안**

- 로컬 데몬은 서비스 상태, 폴더 접근과 변경 감지, CLI·MCP 진입을 관리합니다. 워크스페이스마다 스케줄 소유자는 Airflow 하나로 둡니다. DAG는 ORM·LangChain을 불러오지 않고 `X-Internal-Token`이 필요한 내부 HTTP만 호출합니다.
- DRF가 실행 요청을 받아 `202`와 `job_id`를 반환하고 기존 워커가 서비스 함수를 실행합니다. 상태는 Job에 기록합니다. CLI·MCP가 같은 연산을 별도로 실행하거나 DB를 직접 수정하지 않습니다.
- 절전·종료 중 놓친 예약은 복귀 시 마지막 성공과 미처리 원문을 확인해 한 번으로 합칩니다. 중단된 Job을 판별한 뒤 완료한 원문은 건너뜁니다. Job 행만으로 프로세스 내부 실행 함수가 복원되지는 않으므로 작업 유형과 입력을 다시 구성할 수 있어야 합니다.
- 최초 MCP는 상태·검색·위키·근거 조회만 허용하는 안을 권장합니다. 로컬 API는 외부에 공개하지 않고 UI·CLI·MCP 호출 권한과 Airflow 내부 인증을 분리합니다. 자격 정보는 워크스페이스 파일과 로그에 넣지 않습니다.

## 6. Azure와 로컬의 계약을 정할 때

| Azure 책임 | 로컬 책임 | 먼저 결정할 사항 |
| --- | --- | --- |
| 공개 토픽 목록·항목 수집 및 중복 제거 | 구독 항목 가져오기, 관심도 판정, 개인 원문 저장과 Dreaming | 공개 항목 ID, 정정·삭제 표현, 페이지 커서, 중복 수신 및 재시도. 저장 성공 후에만 진행 위치 갱신 |
| 계정 인증·관리 | 계정과 로컬 작업 공간 연결, 세션 검증 | 최초 로그인, 오프라인 재시작, 로그아웃과 계정 전환 정책. 개발용 인증 우회를 제품에 적용하지 않음 |
| 업데이트 배포 | 호환성 검사, 설치 및 실패 복구 | 배포본 서명 검증, DB 마이그레이션 전 백업과 복원 절차. 웹 검증 단계에서는 배포 경계만 정의 |

Azure 장애 시 공용 피드의 갱신 시각과 실패를 표시합니다. 기존 로컬 데이터의 열람 가능 범위는 오프라인 인증 정책과 함께 결정합니다. 자동으로 개인 문서를 Azure에 올려 작업을 대신 실행하는 경로는 두지 않습니다.

## 7. 권장 PR 순서와 완료 기준

| 순서 | 변경 범위와 담당 | 다음 단계로 넘어갈 조건 |
| --- | --- | --- |
| 1. 웹 기준선 | 공동 · 기존 Compose와 Vue, T16·T17 통합 상태 확인 | 가상 원문 수집 → Compile → 검색 → 챗봇 인용 → 직접 편집 → 로컬 Dreaming → 제안 검토까지 실경로 기록. 막힌 단계와 Mock 사용 구분 |
| 2. 경계와 명세 | 공동 · SPEC §5~8, DB_SPEC, contracts, PLAN·WBS | 로컬 파일 ID와 복원 정책, 경로 권한, Azure 계약, 등급 설정, 계정 전환을 문서화. 공동 규칙 변경은 팀 합의 후 반영 |
| 3. 로컬 수집 | 최수빈 · collector/infra, 김혜현 · Vue 온보딩 | 허용 폴더 최초 수집, 수정 시 새 버전, 동일 파일 재스캔 0건, 생성 Markdown 재수집 0건, 경로 이탈 차단 |
| 4. 로컬 작업 복구 | 홍석진 · wiki/dags/config, 최수빈 · 실행 환경 | 절전·강제 종료 후 미완료분 재개. 동일 원문으로 버전·Proposal 중복 없음. Azure에 개인 Dreaming 요청 없음 |
| 5. 실행 등급 | 김혜현 · search_rag/frontend, 홍석진 · 모델 설정, 최수빈 · 자원 측정 | 동일 문서로 등급별 메모리·CPU·색인 시간·검색 지연·LLM 호출량 비교. 모델 미지원 폴백과 재색인 검증 |
| 6. 데몬과 외부 연결 | 공동 · 소유 경로 합의 후 CLI·MCP 및 Azure 연동 | 웹과 CLI·MCP가 동일한 승인본과 인용을 반환. 공용 피드 재전송, 계정 전환, 업데이트 실패 복구 검증 |
| 7. 데스크톱 | 웹 검증 후 별도 결정 | WebView에서 Vue 재사용, 앱 창을 닫아도 로컬 작업 지속. Electron/Tauri는 패키징과 자원 실측 후 선택 |

**평가 기록** — [SPEC §4](SPEC.md)의 Q01~Q08은 섹션 Hit@3, Q09~Q10은 근거 부족 보류 여부를 기록합니다. 임계값 조정에는 별도 개발 세트를 씁니다. Lite의 미지원 벡터 비교는 제외 사유를 적습니다. 같은 장비에서 유휴 상태와 수집·색인·Dreaming 동시 실행 시의 메모리와 웹 응답 지연을 함께 기록합니다.

**다음 세션의 첫 작업** — 1단계에서 미구현 계약을 확인하고 실패 지점을 재현합니다. 2단계에서 계약을 합의한 뒤 첫 기능 단위를 ‘허용된 폴더 하나의 Markdown 파일을 위키로 컴파일하고 웹에서 출처 열기’로 잡습니다. 이때 기존 Notion 경로와 직접 편집 보호가 유지되는지 회귀 테스트합니다.

참고한 AutoRAG 설계는 [증분 색인](https://github.com/Marker-Inc-Korea/AutoRAG/blob/a41e7dfaba0e63852fc81fc242e17b83352f482d/docs/indexing/overview.md), [근거 추적](https://github.com/Marker-Inc-Korea/AutoRAG/blob/a41e7dfaba0e63852fc81fc242e17b83352f482d/docs/retrieval/evidence-and-citations.md), [공용 엔진](https://github.com/Marker-Inc-Korea/AutoRAG/blob/a41e7dfaba0e63852fc81fc242e17b83352f482d/src/core.ts)입니다. Wikify는 기존 위키 승인·이력 정책과 검색 계약을 유지합니다.
