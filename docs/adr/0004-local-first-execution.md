# ADR 0004: 실행 위치를 사용자 PC로 옮기되 PostgreSQL을 단일 진실 공급원으로 유지한다

- **상태**: proposed (2026-12-14, Wikify 전환 Run 1 진행 중. Run을 마칠 때 accepted로 바꾼다)
- **작성**: 홍석진(팀원 2)
- **검토 요청**: 최수빈(`collector/`·`infra/`: 로컬 폴더 수집, 입력 폴더 마운트), 김혜현(`frontend/`·`search_rag/`: 로컬 폴더 화면, 실행 등급별 검색)
- **관련 문서**: `docs/WIKIFY_HANDOFF.md` §1·§4, `docs/SPEC.md` §5(목표 구조), `docs/PLAN.md` §5(Wikify 전환 로드맵), `GLOSSARY.md`

사용자 수에 비례하는 개인별 수집·저장·검색·Dreaming을 각 사용자 PC로 옮기고, Azure에는 공용 토픽 수집, 계정 인증·관리, 업데이트 배포만 둔다(Local-first 실행).

PC로 옮긴 뒤에도 원문 버전과 위키 승인본의 기준은 로컬 PostgreSQL이다. Elasticsearch는 다시 만들 수 있는 파생 색인이다. Markdown 파일은 입력과 선택적 출력 형식으로만 쓴다. 불변 이력(`source_version`, `wiki_version`), 문장과 청크 사이의 출처 FK, 동시 편집 `409`, 원문별 Dreaming 트랜잭션이 모두 관계형 DB의 제약과 잠금에 기대고 있기 때문이다.

## Considered Options

- **파일시스템(Markdown 폴더)을 SoT로 전환:** 기각. SilverBullet·Obsidian식 구조는 위 불변식과 출처 무결성을 파일 동기화로 다시 구현해야 한다. `docs/PLAN.md` §5.3이 같은 이유로 이미 기각했다.
- **SQLite로 교체해 설치를 가볍게:** 기각. 현행 쿼리와 advisory lock, Airflow, 검색 평가를 버리고 다시 검증해야 한다. 저사양 대응은 실행 등급(Lite·Standard·Advance)으로 다룬다.
- **현행 단일 서버(Azure VM 한 대)에서 모든 사용자 처리:** 사용자 수에 따라 개인 데이터 처리 비용이 서버에 쌓인다. 개인 원문을 서버에 두게 된다.

## Consequences

- PC가 꺼져 있으면 Dreaming이 돌지 않는다. 놓친 예약은 복귀할 때 한 번으로 합친다(로드맵 Run 3).
- 외부 LLM을 쓰면, 사용자가 고른 문맥은 여전히 그 공급자로 전송된다. 로컬 파일은 사용자의 명시적 동의 없이 외부 LLM으로 전송하지 않는다(`docs/SPEC.md` §8.2).
  - **동의 정책(2026-12-14 사용자 결정):**
    - 동의는 원문 문서(`SourceDocument`) 단위로 받고, 같은 문서의 이후 버전에도 적용한다. 철회할 수 있고, 새 문서에는 기존 동의를 자동으로 적용하지 않는다.
    - 최초 컴파일을 이후 자동 전송에 대한 묵시적 동의로 보지 않는다.
    - 컴파일할 때 "이후 수정본을 Dreaming에 자동 반영" 옵션을 따로 주고, 기본값은 꺼짐이다. 켤 때 수정본이 설정한 외부 LLM으로 전송될 수 있다고 안내한다.
  - **Run 1(지금):** 동의 관리를 아직 구현하지 않았다. 그래서 로컬 문서(`local_file`)는 예약 Dreaming 대상에서 모두 빠진다. 로컬 문서는 사용자가 골라 시작한 컴파일로만 LLM에 전송된다.
  - **Run 2:** 위 정책의 명시적 동의 기능(저장, 컴파일 옵션, 철회)을 만든다(`docs/PLAN.md` §5 로드맵).
- `AGENTS.md` §3의 "8GB 서버 한 대 + Nginx" 문구와 `README.md`·기획서의 운영 구조는 팀 합의 뒤에 고친다.
