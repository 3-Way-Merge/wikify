# ADR 0004: 실행 위치를 사용자 PC로 옮기되 PostgreSQL을 단일 진실 공급원으로 유지한다

- **상태**: accepted (2026-12-14 Run 1 구현·검증, 2026-12-14 재점검에서 Airflow 역할 분리·모노레포 배포 분리 보완)
- **작성**: 홍석진(팀원 2)
- **검토 요청**: 최수빈(`collector/`·`infra/`: 로컬 폴더 수집, 로컬/서버 Compose 분리, Azure 멀티스텝 Airflow DAG), 김혜현(`frontend/`·`search_rag/`: 로컬 폴더 화면, ES 하이브리드 검색·평가)
- **관련 문서**: `docs/WIKIFY_HANDOFF.md` §1·§4, `docs/SPEC.md` §5(목표 구조), `docs/PLAN.md` §5~§6, `docs/TEAM_ALIGNMENT.md`, `GLOSSARY.md`

가용 호스팅 서버가 Azure VM 1대뿐인 제약에서 사용자 수에 비례하는 개인별 수집·저장·컴파일·임베딩·RAG·Dreaming을 중앙 서버에서 처리하면 비용과 메모리가 감당되지 않는다. 따라서 무거운 개인 데이터 파이프라인은 각 사용자 PC(로컬 백그라운드 엔진 + localhost 웹, 추후 WebView 스탠드얼론)로 옮기고, Azure에는 공용 토픽 수집, 계정 인증·관리, 업데이트 배포만 둔다(Local-first 실행).

PC로 옮긴 뒤에도 원문 버전과 위키 승인본의 기준은 로컬 PostgreSQL(SoT)이다. Elasticsearch(+Nori)는 언제든 재구축 가능한 파생 검색 색인으로 유지하되 `backend/search_rag/contracts.py` 경계를 지켜 추후 경량 엔진으로 교체 가능하게 둔다. Markdown 파일은 입력과 선택적 출력 형식으로만 쓴다. 불변 이력(`source_version`, `wiki_version`), 문장과 청크 사이의 출처 FK, 동시 편집 `409`, `Job` 상태 관리와 원문별 Dreaming 트랜잭션이 모두 관계형 DB의 제약과 잠금에 기대고 있기 때문이다.

### 스택 역할 분리와 모노레포 원칙 (2026-12-14 재점검 확정)

- **PostgreSQL 16 — 유지 (로컬 SoT)**: 유휴 메모리 부담이 크지 않고(~50~150MB) 불변 이력·출처 FK·동시성 제어의 단일 진실 공급원으로 필수다.
- **Elasticsearch + Nori — 유지 (파생 검색 색인, 트레이드오프 인지)**: JVM 2GB(`mem_limit: 2g`)라 개인 PC 소규모 문서 기준으로는 무겁지만, RAG에서 벡터 단독은 고유명사·수치에 약하고 키워드 단독은 의역·한영 교차에 약하다. Nori BM25 + `dense_vector` 하이브리드와 `keyword / vector / hybrid` Hit@3 정량 비교를 핵심 검증 축으로 유지하고, 추후 초경량 배포가 필요하면 `contracts.py` 내부만 교체한다.
- **Airflow — 역할 분리 (Azure 공용 수집에만 유지, 로컬에서는 제거)**: 현재 `topic_collect_dag.py`·`dreaming_dag.py`는 1-task HTTP 폴링 래퍼에 불과하고, 개인 PC는 새벽에 꺼져 있어 컨테이너 3개(~1GB RAM)를 상시 띄우는 것은 오버엔지니어링이다.
  - **Azure 서버**: 여러 사용자가 공유하는 공용 토픽 수집 파이프라인에만 Airflow를 두고, 실제 단계가 나뉜 멀티스텝 DAG(`토픽 조회 → arXiv/RSS 병렬 수집 → 정규화·중복 제거 → 신규성 필터·저장 → 실패 알림`)로 구성한다.
  - **로컬 PC**: 개인 문서 컴파일·Dreaming에서 Airflow를 제거하고 **내장 경량 스케줄러 + `Job` 테이블**로 대체한다(절전·종료 복귀 시 마지막 성공 시각과 미처리 원문을 확인해 놓친 Dreaming을 1회 병합 실행).
- **저장소 구조 — 모노레포(1개 레포) 유지**: Azure 서버와 로컬 클라이언트 배포를 나누더라도 새 레포를 파지 않고 하나의 저장소 안에서 `docker-compose.server.yml` / `docker-compose.local.yml` 등 실행·배포 설정만 분리한다. 서버↔로컬 계약(`docs/contracts/`) 동기화 비용을 줄이고 전체 아키텍처와 ADR 흐름을 한곳에서 관리하기 위함이다.

## Considered Options

- **파일시스템(Markdown 폴더)을 SoT로 전환:** 기각. SilverBullet·Obsidian식 구조는 위 불변식과 출처 무결성을 파일 동기화로 다시 구현해야 한다. `docs/PLAN.md` §5.3이 같은 이유로 이미 기각했다.
- **SQLite + 초경량 검색으로 즉시 교체:** 기각. 현행 PG 쿼리·advisory lock·ES Nori+벡터 하이브리드 비교(Hit@3) 검증 축을 잃는다. 검색 엔진 교체 여지는 `contracts.py` 경계로 남긴다.
- **로컬 PC에도 Airflow 컨테이너 유지:** 기각(2026-12-14 재점검). 1-task HTTP 래퍼를 위해 개인 PC에서 ~1GB RAM을 점유하는 것은 비효율적이므로 로컬은 내장 스케줄러 + `Job`으로 전환하고 Airflow는 Azure 공용 멀티스텝 수집에만 둔다.
- **현행 단일 서버(Azure VM 한 대)에서 모든 사용자 처리:** 기각. 사용자 수에 따라 개인 문서 LLM·임베딩·RAG 비용이 서버에 누적되고 개인 원문을 서버에 두게 된다.
- **서버/로컬 저장소를 2개 레포로 분리:** 기각. 배포 단위는 레포가 아니라 Compose/빌드 설정이 결정하며, 계약 문서 동기화 비용만 커진다.

## Consequences

- PC가 꺼져 있으면 Dreaming이 돌지 않는다. Phase 2에서 로컬 Airflow를 내장 경량 스케줄러 + `Job` 테이블로 대체하고, 복귀 시 놓친 예약을 한 번으로 합친다(로드맵 Run 3, `docs/PLAN.md` §6).
- 외부 LLM을 쓰면, 사용자가 고른 문맥은 여전히 그 공급자로 전송된다. 로컬 파일은 사용자의 명시적 동의 없이 외부 LLM으로 전송하지 않는다(`docs/SPEC.md` §8.2).
  - **동의 정책(2026-12-14 사용자 결정):**
    - 동의는 원문 문서(`SourceDocument`) 단위로 받고, 같은 문서의 이후 버전에도 적용한다. 철회할 수 있고, 새 문서에는 기존 동의를 자동으로 적용하지 않는다.
    - 최초 컴파일을 이후 자동 전송에 대한 묵시적 동의로 보지 않는다.
    - 컴파일할 때 "이후 수정본을 Dreaming에 자동 반영" 옵션을 따로 주고, 기본값은 꺼짐이다. 켤 때 수정본이 설정한 외부 LLM으로 전송될 수 있다고 안내한다.
  - **Run 1(지금):** 동의 관리를 아직 구현하지 않았다. 그래서 로컬 문서(`local_file`)는 예약 Dreaming 대상에서 모두 빠진다. 로컬 문서는 사용자가 골라 시작한 컴파일로만 LLM에 전송된다.
  - **Run 2:** 위 정책의 명시적 동의 기능(저장, 컴파일 옵션, 철회)을 만든다(`docs/PLAN.md` §5 로드맵).
- `AGENTS.md` §3의 "8GB 서버 한 대 + Nginx" 문구와 `README.md`·기획서의 운영 구조는 팀 합의 뒤에 고친다.
