# Wikify — 문장마다 출처를 확인할 수 있는 개인 위키

Wikify는 Notion 페이지, Markdown 파일, 웹 문서, PDF, 텍스트를 개념별 위키로 정리합니다. 본문의 인용 번호를 누르면 해당 문장을 뒷받침하는 원문을 볼 수 있습니다. 위키에 질문하면 챗봇이 근거가 있는 섹션을 찾아 답합니다.

## 1. 원문에서 답변까지

데스크톱 앱은 Docker 없이 실행됩니다. Django와 Vue 3가 로컬에서 동작하며 SQLite 파일 두 개에 데이터를 나눠 저장합니다.

```mermaid
flowchart LR
    S["Notion · Markdown · URL · PDF · 텍스트"] --> RAW["원문 버전과 청크"]
    RAW --> C["위키 만들기<br/>문장별 출처 검증"]
    C --> W["위키와 인용 이력"]
    RAW --> D["Dreaming"]
    D -->|안전한 추가| W
    D -->|교체·삭제·직접 편집한 문서| P["변경 제안 검토"]
    W --> M["문서 다듬기"]
    M --> P
    P -->|수락| W
    W --> I["검색 색인<br/>FTS5 + numpy"]
    I --> R["질문과 답변"]
    RAW -.->|위키 근거가 부족할 때 한 번 조회| R
```

- `wikify.sqlite3`에 원문과 위키의 버전, 인용, 변경 제안, 작업 상태를 저장합니다. SQLite는 WAL 모드로 동작하며 `BEGIN IMMEDIATE`로 쓰기 작업을 직렬화합니다.
- `search.sqlite3`에는 승인된 위키의 최신 버전을 H2·H3 섹션별로 색인합니다. [검색 모듈](backend/search_rag/contracts.py)은 FTS5의 BM25 순위와 numpy로 계산한 코사인 유사도 순위를 RRF(`k=60`)로 합칩니다. PostgreSQL 16과 Elasticsearch 8.15.3(Nori)은 [개발 및 비교 실험](docs/adr/0006-sqlite-standalone-migration.md)에 사용합니다.

## 2. 위키 사용법

### 원문 가져오기

데스크톱 앱을 처음 열면 Notion 페이지나 Markdown 폴더를 선택할 수 있습니다. **나중에 하기**를 누르면 위키 화면으로 이동합니다. **원문 추가**에서 URL, PDF, 텍스트도 등록할 수 있습니다.

- **Notion** 페이지에 연결을 추가한 뒤 페이지 주소와 Integration 토큰을 입력합니다. **하위 페이지 확인**을 누르면 깊이 3까지 탐색한 페이지와 데이터베이스 행 중 가져올 항목을 고를 수 있습니다. 행의 속성은 상위 문서에 표로 담습니다. 본문이나 하위 페이지가 있는 행은 별도 원문으로도 가져옵니다. 수집이 끝나면 세 단계로 분류 방식(날짜형·주제형 추천), 정리 방식(정리 기준·섹션·소제목 방식·핵심 키워드), 요약 강도를 고릅니다. 각 단계는 고정 예시 원문으로 결과를 바로 미리 보여 줍니다. 만든 스키마는 원문 화면의 **스키마 편집**에서 고치며, 고칠 때마다 새 revision으로 저장됩니다.
- **Markdown 폴더**에서는 한 번에 `.md` 파일 100개, 합계 20MiB까지 읽습니다. **원문 화면으로** 이동하면 새로 추가하거나 변경한 파일이 선택돼 있습니다. 스키마를 고르고 **위키 만들기**를 누릅니다.

- **관심 토픽**에서 arXiv·뉴스 키워드나 RSS 주소를 등록하고 **지금 수집**을 누르면 새 글의 제목, 링크, 요약을 원문으로 모으고 같은 내용을 토픽 폴더에 `.md` 파일로도 남깁니다. 토픽 폴더를 위의 Markdown 폴더 안에 두면 같은 글이 로컬 문서로도 들어오니 따로 두세요.

### 위키 만들기와 출처 확인

[컴파일러](backend/wiki/compiler/service.py)는 LLM이 작성한 문서를 [네 단계로 검증](backend/wiki/validator/citations.py)합니다. 먼저 서술 줄 끝에 `[^n]` 표시가 있는지, 본문 인용과 `sentences_json`이 일대일로 대응하는지 확인합니다. 그런 다음 `source_chunk_id`가 입력에 포함됐는지 확인하고 인용문을 원문과 대조합니다. 공백·강조 표기와 유니코드를 정규화한 뒤 10자 이상 일치한 구간을 실제 원문으로 바꿔 저장합니다. 검증에 실패한 문서만 한 번 더 작성합니다. 다시 실패하면 해당 문서는 반영하지 않습니다.

### 편집과 갱신

- **편집**과 **버전 기록**에서 문서를 수정하거나 이전 내용으로 되돌리면 새 버전이 생깁니다. 편집 중 다른 곳에서 먼저 저장하면 서버가 `409 Conflict`를 반환하고 편집기에 초안이 남습니다. 문서 메뉴에서 현재 문서는 Markdown으로, 전체 위키는 Vault ZIP으로 내보낼 수 있습니다.
- [Dreaming 실행](backend/wiki/services.py)을 누르면 아직 처리하지 않은 원문에서 달라진 문단을 찾아 관련 위키 상위 3건, 그리고 그 원문의 이전 버전을 인용 중인 위키와 대조합니다. 기존 내용과 모순 없이 추가할 수 있는 문단은 직접 편집한 문서에도 자동으로 반영합니다. 기존 내용을 교체하거나 삭제할 때는 [제안](backend/wiki/proposals.py)으로 남겨 사용자가 검토하고, 사용자가 고친 문장은 자동으로 바꾸지 않습니다. 원문을 고쳐 인용한 문단이 바뀌거나 지워진 위키는 최신 원문 기준 재구성 제안을 받습니다. 로컬 Markdown은 원문 화면에서 직접 컴파일합니다.
- **매일 자동 실행**은 데스크톱 앱이 켜져 있는 동안 하루 한 번(기본 오전 2시, 한국 시간) 토픽을 모으고 Dreaming을 실행합니다. 앱이 꺼져 있던 날은 다음에 켤 때 한 번만 보충합니다. 기본으로 켜져 있고 LLM 키를 쓰므로 원하지 않으면 **설정 ▸ 자동 실행**에서 끄세요. 처음에는 아직 반영하지 않은 원문을 모두 읽습니다(로컬 Markdown은 위키로 만든 것만). Notion 페이지를 가져올 때 토큰 보관에 체크하면 이미 가져온 페이지가 바뀌었는지도 Dreaming 때마다 확인합니다. 토큰은 운영체제의 키체인에 보관하고 같은 설정에서 지웁니다.
- [문서 다듬기](backend/wiki/compaction.py)는 연결된 원문으로 문서를 다시 구성합니다. 기본적으로 패치가 5회 이상 쌓이거나 본문이 4,000자 이상이면 다듬기를 권장합니다. 변경 전후를 비교하고 제안을 수락하면 새 버전이 저장됩니다.
- **원문 삭제**를 누르면 한 번도 인용하지 않은 원문은 삭제하고, 인용 이력이 있는 원문과 토픽이 모은 글은 숨깁니다. 다른 원문도 인용하는 위키 문서는 재구성 제안을 수락해야 위키와 검색 결과가 바뀝니다. 그 원문만 인용한 문서는 삭제 확인에서 고른 대로 바로 목록·검색에서 빼거나(이력 보존) 이력까지 지웁니다. 숨긴 원문은 즉시 챗봇의 원문 조회 대상에서 빠집니다.

### 위키에 질문하기

**Chat** 패널에서 질문을 보내면 [챗봇](backend/search_rag/chatbot.py)이 검색 점수를 확인한 뒤 위키 섹션을 근거로 답합니다. 답변의 인용 번호를 누르면 해당 위키의 소제목으로 이동합니다.

검색 점수는 충분하지만 모델이 위키만으로 답하기 어렵다고 판단하면 현재 버전이 인용한 원문을 최대 4,000자까지 한 번 더 조회해 LLM에 보냅니다. 원문 청크 ID와 인용 구간도 다시 검증합니다. 검색 점수가 낮거나 근거와 인용을 확인할 수 없으면 “현재 위키에서 근거를 찾지 못했습니다.”라고 답합니다.

## 3. 검색 평가 현황 (`python manage.py eval_search`)

2026년 12월 18일에 시드 위키 문서 5개(14개 섹션)를 대상으로 10문항을 3회 평가했습니다. 검색에는 SQLite FTS5와 numpy 코사인 유사도를, 임베딩에는 로컬 Qwen3를 사용했습니다.

| 검색 모드 | 상위 3개 검색 결과에 정답 키워드 포함 (Hit@3) | 1차 검색 관문 통과 (Gate) | 무관 질문 보류 (Refusal) | 평균 검색 지연 시간(3회 범위) |
| --- | ---: | ---: | ---: | ---: |
| `keyword` (FTS5 BM25) | 6/8 | 6/8 | 2/2 | 3.8~5.6 ms |
| `vector` (numpy 코사인) | 8/8 | 6/8 | 2/2 | 154~185 ms |
| **`hybrid`** (RRF `k=60`) | **8/8** | **7/8** | **2/2** | **48~67 ms** |

- **검색과 보류** — `hybrid`로 검색한 결과, 정답이 있는 8문항(`Q01~Q08`) 모두에서 상위 3개 결과에 정답 키워드가 포함됐습니다. 다만 영어 질문 `Q07`은 벡터 점수(`0.7292`)가 임계값(`0.735`)보다 낮아 답변 생성 전에 보류했습니다. 무관한 두 질문(`Q09~Q10`)도 모두 보류했습니다.
- **측정 조건** — `vector` 평균에는 첫 질의 때 모델을 불러오는 시간도 포함됩니다. 첫 질의 지연과 Elasticsearch 비교 결과는 [검증 보고서 §9.1](docs/VERIFICATION_REPORT.md#91-eval_search-3조합-조합마다-3회)에서 확인할 수 있습니다.

<a id="미서명-데스크톱-데모-실행-m5"></a>

## 4. 데스크톱 앱 설치와 설정

[GitHub Releases](https://github.com/3-Way-Merge/wikify/releases)에서 운영체제에 맞는 설치 파일을 받습니다. 미서명 빌드는 출처를 확인하고 파일의 SHA-256을 함께 배포한 `SHA256SUMS-*.txt`와 대조하세요.

- **macOS**에서는 `.dmg`를 열고 Wikify를 응용 프로그램 폴더로 복사합니다.
- **Windows**에서는 `.exe`를 실행합니다.
- **Linux**에서는 `.deb`를 설치합니다.

새로 설치하면 **개념 위키**, **논문 리서치**, **이슈 브리핑** 프리셋이 자동으로 등록됩니다. 위키를 만들기 전에 **설정**에서 LLM API 키를 입력하세요. 임베딩을 로컬 Qwen3로 바꾸면 처음 사용할 때 모델을 내려받습니다. 기존 문서가 있다면 **지금 바로 재색인**을 누르세요.

로컬 임베딩을 선택해도 위키 생성과 답변에는 설정한 LLM을 사용합니다. 주제형 추천을 요청할 때는 제목과 첫 문단 일부, 페이지 경로를 모델에 보냅니다. 위키를 생성할 때는 선택한 문서의 본문을 보냅니다.

데이터는 운영체제별 앱 데이터 폴더의 `Wikify/`(Linux는 `wikify/`)에 저장됩니다. `v0.1.0`의 Docker PostgreSQL 데이터는 자동으로 이전되지 않습니다.

## 5. 로컬 개발 환경

CI에서는 Python 3.13과 Node.js 22를 사용합니다. 저장소 루트에서 시작합니다.

```bash
cp -n .env.example .env
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate
```

루트의 `.env`에 `LLM_API_KEY`를 입력합니다. 기본값은 `DB=sqlite`, `SEARCH_BACKEND=sqlite`, `EMBEDDING_BACKEND=api`입니다. §3과 같은 로컬 임베딩을 쓰려면 `EMBEDDING_BACKEND=local`, `RAG_SCORE_THRESHOLD_VECTOR=0.735`로 설정합니다.

로컬 Qwen3를 처음 쓸 때는 `.venv/bin/python manage.py download_embedding_model`로 모델을 먼저 내려받습니다.

빈 위키로 시작하려면 아래에서 `runserver`만 실행합니다. 데모를 보려면 새 개발용 DB에 시드를 넣고 검색 색인을 만듭니다.

```bash
.venv/bin/python manage.py loaddata demo
.venv/bin/python manage.py reindex_wiki
.venv/bin/python manage.py runserver
```

새 터미널에서 저장소 루트로 이동해 프론트엔드를 실행하고 [로컬 위키](http://localhost:5173)를 엽니다.

```bash
cd frontend
npm ci
npm run dev
```

### 검색 설정과 문제 해결

- 임베딩 모델이나 차원을 바꾼 뒤 검색에서 `503`이 발생하면 새 설정으로 `reindex_wiki`를 실행합니다. 데모 DB에서 `.venv/bin/python manage.py eval_search`를 실행하면 §3의 세 검색 모드를 비교할 수 있습니다.
- SQLite FTS5의 `unicode61`은 ‘검색’과 ‘검색은’을 다른 단어로 처리합니다. 키워드 검색이 놓친 문서는 하이브리드 검색에서 벡터로 찾을 수 있습니다.
- 순위를 합칠 때는 RRF 점수를 쓰고 답변을 보류할지는 BM25와 벡터 점수로 판단합니다. 키워드 임계값은 SQLite에서 `0.73`, ES Nori에서 `3.5`입니다. 벡터 점수는 `(1 + cos) / 2`로 환산합니다. API 임베딩을 쓸 때의 임계값은 `0.77`입니다. [검색 설정과 비교 실행 방법](backend/search_rag/README.md)을 참고하세요.

### 테스트와 배포

저장소 루트에서 다음 명령을 실행합니다.

```bash
(cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check . && USE_MOCK_LLM=true SEARCH_BACKEND=db .venv/bin/pytest -q)
(cd frontend && npm run lint && npm run build)
```

[CI](.github/workflows/ci.yml)는 `main` 대상 PR과 푸시에서 커밋 규칙, 백엔드 테스트와 마이그레이션, 프론트엔드 검사와 빌드, Compose와 Nori 이미지를 확인합니다. [CD](.github/workflows/cd-release.yml)는 설치 파일과 체크섬을 Actions에 올리고 `main`에 병합할 때마다 사전 릴리스를 게시합니다. 릴리스 버전은 `src-tauri/tauri.conf.json`의 앞 두 자리에 기존 태그의 마지막 자리 + 1을 붙인 값(`v0.1.1`, `v0.1.2` …)이고, 설치 파일 안의 앱 버전도 같은 값입니다. 문서만 바뀐 push(`docs/**`, `README.md` 등)에서는 CD가 돌지 않습니다. `v*` 태그를 붙이거나 `publish_release=true`로 수동 실행하면 GitHub Release와 GHCR 이미지도 게시합니다.

## 6. 코드와 문서 안내

| 경로 | 내용 |
| --- | --- |
| [backend/collector](backend/collector/) | 원문 수집, 버전 관리, 삭제 |
| [backend/wiki](backend/wiki/) | 컴파일, 출처 검증, Dreaming, 문서 다듬기와 제안 검수 |
| [backend/search_rag](backend/search_rag/) | 검색 색인, 챗봇, `eval_search`와 `eval_rag` |
| [backend/seeds](backend/seeds/) | 데모 데이터, 스키마 프리셋, 평가 질문 |
| [frontend](frontend/) · [src-tauri](src-tauri/) | Vue 3 워크스페이스와 Tauri 데스크톱 앱 |
| [infra](infra/) | 비교용 PostgreSQL과 Elasticsearch 실행 환경 |
| [API 명세](docs/SPEC.md) · [DB 명세](docs/DB_SPEC.md) | API 동작과 데이터 보존 규칙 |
| [개발 계획](docs/PLAN.md) · [개발 규칙](docs/CONVENTIONS.md) | 진행 상황, Git과 코드 작성 규칙 |
| [검증 보고서](docs/VERIFICATION_REPORT.md) · [설계 결정](docs/adr/) | SQLite 전환 실험, 검색과 RAG 평가, 설계 근거 |
