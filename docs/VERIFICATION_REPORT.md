# 검증 결과 보고서 (`docs/VERIFICATION_REPORT.md`)

단순화 리팩토링(Option C: PostgreSQL 16 SoT + Elasticsearch 8.15.3 Nori/768차원 `dense_vector`) 적용 후, 브랜치 `refactor/T15-compaction-and-slim-mvp`에서 **2026-12-15** 직접 실행·관찰한 검증 결과입니다.

---

## 1. 검증 환경

- **컨테이너 ([`infra/docker-compose.yml`](../infra/docker-compose.yml))**: `llm-wiki-postgres` (PostgreSQL 16, `5432`) + `llm-wiki-es` (Elasticsearch 8.15.3 + `analysis-nori 8.15.3`, `9200`) 2개 컨테이너 기동 (`healthy`).
- **데이터**: 데모 시드 위키 **5개 문서 · 14개 섹션** (`loaddata demo` → `manage.py reindex_wiki`).
- **모델 및 스위칭**:
  - `SEARCH_BACKEND=elasticsearch`, `USE_MOCK_LLM=false`
  - LLM: `LLM_MODEL` 하나(§4 챗봇은 `gpt-6-sol`, §5 쓰기 흐름은 `gpt-6-sol`·`gpt-6-luna` 각각), 임베딩: `gemini-embedding-2` (`EMBEDDING_DIM=768`, SSAFY GMS 경유)
  - 1차 보류 임계값: `RAG_SCORE_THRESHOLD_KEYWORD=3.5`, `RAG_SCORE_THRESHOLD_VECTOR=0.77`

---

## 2. 자동화 품질 게이트 요약

| 항목 | 실행 명령 / 조건 | 검증 결과 |
| --- | --- | --- |
| **백엔드 린트·포맷** | `cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .` | **`All checks passed!`** (`119 files already formatted`) |
| **프론트엔드 린트·빌드** | `cd frontend && npm run lint && npm run build` | `eslint` **0오류**, Vite `1,867`모듈 **`1.86s`** 빌드 |
| **Django 시스템·마이그레이션** | `manage.py check`, `makemigrations --check --dry-run` | `System check identified no issues (0 silenced)`, `No changes detected` (`wiki.0008` 적용) |
| **백엔드 전체 테스트** | `POSTGRES_HOST=localhost USE_MOCK_LLM=true SEARCH_BACKEND=db .venv/bin/pytest --no-header -rfE` | **`446 passed in 40.05s`** (실패 0, 2026-12-15 브랜치 `feat/T22-run1-real-key`) |
| **ES 768차원 재색인** | `POSTGRES_HOST=localhost .venv/bin/python manage.py reindex_wiki` | **`재색인 5건, 실패 0건`**, ES `wiki_sections` **`14`문서** (`embedding` 길이 `768`) 확인 |
| **문서 링크 검사** | 저장소 문서 대상 깨진 참조 및 `file:///Users/` 검사 | 깨진 참조 **0건**, 로컬 절대 경로 링크 **0건** |

---

## 3. ES 10문항 검색 평가 (`python manage.py eval_search`)

### 3.1 임계값 보정 기록 (실측 기반)

1. **키워드 보류 임계값 (`RAG_SCORE_THRESHOLD_KEYWORD`: `1.0 → 3.5`)**
   - `1.0` 기준에서 무관 질문 `Q10` (`"2026년 프로야구 한국시리즈 우승팀은?"`)의 `"한국"` 형태소가 본문 `"한국어 문서..."`에 걸려 `2.2739`점으로 통과했습니다(`Refusal 1/2`).
   - 정답 질의 점수 분포(`6.34 ~ 17.811`)와 노이즈 점수(`2.2739`) 사이인 **`3.5`**로 상향해 `Refusal 2/2`를 확보했습니다.
2. **벡터 보류 임계값 (`RAG_SCORE_THRESHOLD_VECTOR`: `0.55 → 0.77`)**
   - Elasticsearch `dense_vector(similarity: cosine)`은 원시 코사인 `[-1, 1]`이 아니라 `(1 + cos) / 2` (`[0, 1]`) 점수를 반환합니다. 원시 코사인 기준 `0.55`를 그대로 두자 무관 질문(`Q09=0.7152`, `Q10=0.7237`)이 모두 통과해 `Refusal 0/2`가 발생했습니다.
   - 평가 세트 외 4개 추가 질의를 포함해 분리 분포를 확인했습니다:
     - 무관 질의 (평가 외 2건): `"오늘 서울 날씨는?"` **`0.7269`**, `"파이썬 딕셔너리 정렬 방법"` **`0.736`** (전체 무관 최대 `0.736`)
     - 정답 질의 (평가 외 2건): `"벡터 검색과 키워드 검색의 장단점"` **`0.8375`**, `"embedding vector dimensionality cosine"` **`0.8381`** (전체 정답 범위 `0.8062 ~ 0.8766`)
   - 무관 최대(`0.736`)와 정답 최소(`0.8062`)의 중간값이자 원시 코사인 `0.55`의 ES 환산값(`0.775`)에 맞춰 **`0.77`**을 채택한 결과 `vector`·`hybrid` 모두 `Refusal 2/2`를 달성했습니다.

### 3.2 최종 3모드 비교 (`eval_search`)

| 검색 모드 | Hit@3 (`Q01~Q08`) | 한국어 (`Q01~Q05`) | 한영 교차 (`Q06~Q08`) | 보류 정확도 (`Q09~Q10`) | 점수 분포 (정답 / 무관 최대) | 평균 지연 (최종 실행) |
| --- | --- | --- | --- | --- | --- | --- |
| `keyword` (ES Nori BM25) | **6 / 8** | 5 / 5 | 1 / 3 (`Q07`·`Q08` `NONE`) | **2 / 2** | `kw 6.34~17.811` / `2.274` | `22.6 ms` |
| `vector` (`gemini-embedding-2` 768d kNN) | **8 / 8** | 5 / 5 | **3 / 3** (`Q07=0.8472`, `Q08=0.8491`) | **2 / 2** | `vec 0.806~0.877` / `0.724` | `953.1 ms` |
| `hybrid` (Nori + kNN RRF `k=60`) | **8 / 8** | 5 / 5 | **3 / 3** | **2 / 2** | `kw 5.551~17.811`, `vec 0.806~0.877` / `kw=2.274, vec=0.724` | `849.7 ms` |

- `hybrid` 1차 보류 관문([`chatbot.py`](../backend/search_rag/chatbot.py))은 항상 `0.016~0.033` 범위인 RRF 순위 점수가 아니라 각 hit에 함께 실은 raw `vector_score`·`keyword_score`로 판정합니다.

### 3.3 로컬 임베딩 비교: `ES+GMS` vs `ES+Qwen3-0.6B` (M3, 2026-12-15)

브랜치 `feat/T23-local-qwen3-embedding`에서 같은 날 같은 색인 데이터(재색인 6건 · 19개 섹션, 전부 `embedding` 보유 확인)로 두 조합을 차례로 `reindex_wiki` → `eval_search` 했습니다. 로컬 모델은 `onnx-community/Qwen3-Embedding-0.6B-ONNX`(Hugging Face 변환본, 커밋 `c25a394d` 고정)의 `model_int8.onnx`(613,527,539바이트, SHA-256 `6d0ea863…f679c7`)이고 `onnxruntime 1.32.0` CPU(Apple Silicon)에서 돌렸습니다.

| 조합 | 모드 | Hit@3 (`Q01~Q08`, 관문과 무관한 검색 적중) | Refusal (`Q09~Q10`) | 평균 지연 | 정답 `vec` 범위 / 무관 최대 | `RAG_SCORE_THRESHOLD_VECTOR` |
| --- | --- | --- | --- | --- | --- | --- |
| `ES+GMS` (`gemini-embedding-2`) | `vector` | **8 / 8** | **2 / 2** | `623~650 ms` (3회) | `0.806~0.882` / `0.756` | `0.77` |
| `ES+GMS` (`gemini-embedding-2`) | `hybrid` | **8 / 8** | **2 / 2** | `585~629 ms` (3회) | `0.806~0.882` / `0.756` | `0.77` |
| `ES+Qwen3-0.6B` (ONNX INT8) | `vector` | **8 / 8** | **2 / 2** | `112~141 ms` (4회 실행의 10문항 평균. 프로세스 첫 질의가 모델 로드로 `675~940 ms`이고, 나머지 9문항 평균은 `50~62 ms`) | `0.710~0.824` / `0.662` | **`0.735`** (정답 `Q02`·`Q03`이 1차 관문에서 보류됨) |
| `ES+Qwen3-0.6B` (ONNX INT8) | `hybrid` | **8 / 8** | **2 / 2** | `57~70 ms` (4회) | `0.681~0.822` / `0.662` | **`0.735`** (정답 8문항 모두 관문 통과) |

- **임계값 재보정 (`0.77 → 0.735`, `local` 전용)**: `0.77`을 그대로 두면 `vector` 모드에서 정답 4문항(`Q02=0.7222`, `Q03=0.7103`, `Q04=0.7442`, `Q07=0.7473`)이 1차 관문에서 보류됩니다. 10문항만 보면 무관 최대(`0.662`)와 정답 최소(`0.710`)의 중간값 `0.69`로 전부 갈리지만, §3.1의 평가 외 4개 질의를 넣자 무관 질의 `"파이썬 딕셔너리 정렬 방법"`이 **`0.7226`**으로 정답 `Q02`·`Q03`보다 높게 나왔습니다(나머지: `"오늘 서울 날씨는?"` `0.6769`, `"벡터 검색과 키워드 검색의 장단점"` `0.8153`, `"embedding vector dimensionality cosine"` `0.7871`). 즉 이 모델은 벡터 점수만으로 정답과 무관을 완전히 가르지 못합니다(GMS는 무관 최대 `0.756` < 정답 최소 `0.806`). 근거 부족 보류(AGENTS.md §6.6)를 우선해 무관 최대(`0.7226`)와 키워드 점수가 없는 정답 `Q07`(`0.7473`)의 중간값 **`0.735`**를 채택했습니다. 이 값에서 기본 모드인 `hybrid`는 정답 8문항이 모두 관문을 통과하고(`Q01~Q06`은 BM25 점수, `Q07`·`Q08`은 벡터 점수) Refusal `2/2`이며, `vector` 단독 모드는 `Q02`·`Q03`이 보류됩니다. 여유는 양쪽 모두 약 `0.012`로 좁습니다. `.env.example`·CI 기본값은 `api` 기준 `0.77` 그대로입니다.
- **전환 감지**: `api` 색인 상태에서 `EMBEDDING_BACKEND=local`로 `eval_search`를 돌리면 세 모드 모두 `503`("`python manage.py reindex_wiki` 를 실행하세요")으로 건너뛰고, `reindex_wiki` 뒤 `_meta.embedding_model`이 `qwen3-embedding-0.6b-onnx-int8`로 바뀐 것을 확인했습니다. 색인 시간은 19개 섹션에 약 9초입니다.
- **다운로드**: `python manage.py download_embedding_model`이 두 파일을 약 28초에 받고 SHA-256이 일치했습니다.
- **구현 중 실측으로 정한 것**: 토크나이저가 EOS를 이미 붙이므로 직접 추가하지 않습니다(중복 시 한국어 관련 쌍 유사도 `0.47 → 0.37`). 같은 문장을 패딩이 들어간 배치로 넣었을 때와 단건으로 넣었을 때 벡터의 코사인이 `0.906`으로 달라서(원인은 확인하지 않음) 한 건씩 추론해 패딩을 없앴습니다.
- **미검증**: Windows·Linux x64에서의 실행과 점수 재현, 더 큰 질의 세트에서의 `0.735` 오보류·오통과 비율, FP32·다른 양자화와의 점수 분리 비교, 긴 섹션(2,048토큰 초과분은 잘림)의 품질.

---

## 4. 실제 RAG 챗봇 E2E 검증 (`POST /api/chat/`, `gpt-6-sol` + ES)

`USE_MOCK_LLM=false`, `SEARCH_BACKEND=elasticsearch` 환경에서 6개 시나리오를 실제 API 직렬화 경로(`APIClient` + `ChatLog`)로 호출했습니다.

| 구분 | 질의 | 모드 | HTTP / 지연 | 결과 및 판정 경로 |
| --- | --- | --- | --- | --- |
| 한국어 정답 | `"청킹 권장 크기와 겹침 크기는 얼마인가요?"` | `hybrid` | `200` / `4,600 ms` | `"권장 청크 크기는 약 500토큰이며, 앞뒤 청크는 약 50토큰 겹치게 합니다.[1]"` (`권장 설정` 섹션 · 원문 청크 인용 1건) |
| 한영 교차 `Q07` | `"chunking split size overlap tokens context preservation"` | `keyword` | `200` / `16 ms` | `"현재 위키에서 근거를 찾지 못했습니다."` (`citations=[]`, 키워드 0건 보류) |
| 한영 교차 `Q07` | `"chunking split size overlap tokens context preservation"` | `hybrid` | `200` / `4,205 ms` | **768d 벡터로 한국어 섹션 회수** → `"RAG에서 문서를 청킹할 때는 청크 크기를 약 500토큰으로 하고, 인접한 청크를 약 50토큰씩 겹치게 두는 것이 권장된다.[1] ...[1]"` (인용 1건) |
| 무관 질문 1 | `"성수동 카페 영업시간은?"` | `hybrid` | `200` / `792 ms` | **1차 임계값 관문 보류** (LLM 미호출) → `"현재 위키에서 근거를 찾지 못했습니다."` |
| 무관 질문 2 | `"2026년 프로야구 한국시리즈 우승팀은?"` | `hybrid` | `200` / `932 ms` | **1차 임계값 관문 보류** (LLM 미호출) → `"현재 위키에서 근거를 찾지 못했습니다."` |
| 도메인 내 무근거 | `"BM25 알고리즘을 만든 1994년 논문 저자의 대학 연구실 주소는?"` | `hybrid` | `200` / `3,215 ms` | 1차 검색 통과 후 **2차 `gpt-6-sol` `insufficient=true` 판정** → 환각 없이 보류 |

- **로그 적재 확인 (`GET /api/chat/logs/`)**: HTTP `200`, `count=6`, 최신순 적재 확인 완료.

---

## 5. 실키 쓰기 파이프라인 E2E (`USE_MOCK_LLM=false`, `gpt-6-sol` · `gpt-6-luna`)

2026-12-15, 브랜치 `feat/T22-run1-real-key`. 모델마다 데모 시드(원문 2 · 위키 5)에서 시작해 같은 입력으로 한 번씩 돌렸습니다. `gpt-6-luna` 결과는 로컬 DB에 남아 있습니다. 모델당 LLM Job은 4회(Compile 1 · Dreaming 2 · Compaction 1)이고, 두 실행 모두 서버 로그에 `ERROR`·`WARNING` 줄이 없었습니다.

### 5.1 입력

| 경로 | 원문 | 청크 |
| --- | --- | --- |
| 텍스트 | 시드 `03-reinforce-hybrid-rrf.md`(보강), `05-noise-cafe-review.md`(노이즈) | 6 · 6 |
| URL | <https://ko.wikipedia.org/wiki/Okapi_BM25> | 70 |
| PDF | 시드 `04-conflict-chunk-size.md`(충돌)를 Chrome headless로 인쇄한 1쪽 PDF | 1 |
| 로컬 `.md` | 임시 폴더의 가상 원문 「쿼리 재작성」 7문장(`LOCAL_SOURCE_ROOTS`) | 2 |
| 텍스트(직접 편집 분기) | 가상 원문 「임베딩 차원 메모」 4문장 | 1 |

다섯 경로 모두 `collect` Job `succeeded`, 원문과 청크가 생겼습니다. Compile 입력은 URL과 로컬 `.md`이고, Dreaming은 나머지 미처리 원문을 골랐습니다(로컬 `.md`는 Dreaming 대상이 아님, `docs/SPEC.md` §8.2).

### 5.2 모델별 결과

통과율 = `first_pass / (first_pass + repaired + failed)`, 1회 수리율 = `repaired / (repaired + 수리에서도 탈락한 수)`. 숫자는 컴파일 Job이 끝날 때 서버 로그에 남는 `Compile verification first_pass=… repaired=… failed=…` 줄입니다. **Compile을 모델당 한 번만 돌린 표본**입니다.

| 항목 | `gpt-6-sol` | `gpt-6-luna` |
| --- | --- | --- |
| Compile 로그 | `first_pass=5 repaired=0 failed=0` | `first_pass=2 repaired=0 failed=0` |
| Compile 통과율 | 5 / 5 = 100% | 2 / 2 = 100% |
| 1회 수리율 | 0 / 0, 수리 대상 없음(미검증) | 0 / 0, 수리 대상 없음(미검증) |
| Compile 결과 | 새 문서 4, 갱신 1(`bm25`) | 새 문서 1(`query-rewriting`), 갱신 1(`bm25`) |
| Dreaming 보강 자동 반영 | 4버전(`hybrid-search` v2, 새 문서 `rrf`, `chunking` v2, `rag` v2) | 2버전(`hybrid-search` v2, `chunking` v2) |
| Dreaming 충돌 Proposal | 1건(`chunking`, `replace`: 500토큰 → 200토큰) | 1건(`chunking`, `replace`: 500토큰 → 200토큰) |
| 노이즈 원문(카페 후기) | 변경 0 | 변경 0 |
| 직접 편집 문서 Proposal | `embedding`을 `PUT`으로 고친 뒤(v2, `user_edited=true`) Dreaming → `user_edited` Proposal 4건(`add`), 다른 문서 자동 반영 1(`hybrid-search` v3) | 같은 절차 → `user_edited` Proposal 4건(`add`), 자동 반영 0 |
| 삭제 Proposal | 나오지 않음(미검증) | 나오지 않음(미검증) |
| 충돌 Proposal 수락 | `chunking` v3 | `chunking` v3 |
| Compaction 제안 | `chunking`(base v3), `chunks_used=4`, 본문 462 → 487자 | `chunking`(base v3), `chunks_used=4`, 본문 442 → 544자 |
| Compaction 수락 | v4, `metadata_json.compacted_version=4`, `author_type=proposal_accept` | v4, `metadata_json.compacted_version=4`, `author_type=proposal_accept` |

두 모델 모두 주 흐름이 멈추는 실패가 없어 `prompt.py`·`output.py`는 고치지 않았습니다.

### 5.3 쓴 명령

```bash
# 서버 (.env는 그대로, 모델만 명령줄로 바꿈)
cd backend && POSTGRES_HOST=localhost USE_MOCK_LLM=false SEARCH_BACKEND=elasticsearch \
  LLM_MODEL=<gpt-6-sol|gpt-6-luna> LOCAL_SOURCE_ROOTS=t5=<임시 폴더> \
  .venv/bin/python manage.py runserver --noreload
# 색인 재생성(같은 환경 변수): _meta 없던 wiki_sections → _meta {embedding_model, embedding_dim: 768}, 5건 실패 0
.venv/bin/python manage.py reindex_wiki
curl -s 'localhost:9200/wiki_sections/_mapping'
# 원문 등록
curl -X POST localhost:8000/api/sources/upload/ --form-string source_type=text --form-string title=… --form-string text=…
curl -X POST localhost:8000/api/sources/upload/ --form-string source_type=url --form-string url=https://ko.wikipedia.org/wiki/Okapi_BM25
curl -X POST localhost:8000/api/sources/upload/ --form-string source_type=pdf --form-string title=… -F file=@<pdf>
curl -X POST localhost:8000/api/sources/local/ -d '{"folder_id":"t5"}'
# 컴파일 · Dreaming · 직접 편집 · 제안 수락 · Compaction
curl -X POST localhost:8000/api/wiki/compile/ -d '{"source_document_ids":[<URL>,<로컬 md>],"schema_id":"00000005-0000-4000-8000-000000000001"}'
curl -X POST localhost:8000/api/wiki/dreaming/run/
curl -X PUT localhost:8000/api/wiki/pages/<embedding id>/ -d '{"base_version_no":1,"body_md":…}'
curl -X POST localhost:8000/api/proposals/<id>/decision/ -d '{"decision":"accept"}'
curl -X POST localhost:8000/api/wiki/pages/<chunking id>/compact/
curl localhost:8000/api/jobs/<job_id>/
# 모델 사이 되돌리기
.venv/bin/python manage.py flush --no-input && .venv/bin/python manage.py loaddata demo && .venv/bin/python manage.py reindex_wiki
```

### 5.4 미해결 항목

1. **삭제 Proposal(`op=delete`)**: 두 모델 모두 나오지 않아 실키로는 미검증입니다(Mock 테스트로만 확인).
2. **1회 수리 경로**: 첫 검증에서 탈락한 문서가 없어 실키 수리율은 아직 숫자가 없습니다. 표본이 모델당 Compile 1회라 통과율 100%도 일반화할 수 없습니다.
3. **PDF 추출 공백**: Chrome으로 인쇄한 PDF를 pypdf가 읽으면 띄어쓰기가 탭으로 나와 `quote_text`에 탭이 들어갑니다. 검증은 통과했고 흐름은 멈추지 않았습니다.
4. **문장 번호 순서**: `gpt-6-sol`에서 Dreaming 보강과 충돌 수락을 거친 `chunking` v3 본문의 마커가 `[5] … [7]` 다음 `[6]` 순서였습니다. 출처 검증은 통과했고 Compaction 수락 뒤 `[1]`~`[8]`로 다시 매겨졌습니다.
5. **같은 입력, 다른 문서 수**: 같은 URL·로컬 원문에서 `gpt-6-sol`은 새 문서 4개, `gpt-6-luna`는 1개를 만들었습니다. 어느 쪽이 스키마 의도에 맞는지는 판정하지 않았습니다.

---

## 6. 미검증 및 후속 검증 범위

1. **실키 쓰기 파이프라인의 남은 분기**: §5.4의 삭제 Proposal과 1회 수리 경로.
2. **Phase 2 관심 토픽 자동 수집**: arXiv/RSS 수집기 + 신규성 필터 및 수집 실행 엔드포인트 연동 검증. 경량 모델 경로(`light=True`)는 지웠으므로 필터도 `LLM_MODEL` 하나로 돌립니다.
3. **원문 청크 RAG 대비 정량 비교(선택 확장)**: 동일 질의 세트 기준 컴파일된 Gold 위키 색인 vs 원문 Bronze 청크 직접 색인의 노이즈 혼입률·상충 응답률·토큰 소모 비교.
4. **데스크톱에서 아직 확인하지 않은 항목**은 Docker 미설치(`DOCKER_MISSING`) 안내, 설정 화면의 `로컬 Qwen3` 전환, WebView의 `/media/` 본문 이미지, Windows MSI 실제 설치, Linux 설치 실행이다. 3-OS 빌드와 macOS·Windows 설치본의 검증 결과는 §8에 기록했다.

---

## 7. M4 데스크톱 셸 실구동 검증 (2026-12-16, macOS 27.2 arm64, ad-hoc 서명 `.app`)

빌드: `cd backend && .venv/bin/pyinstaller wikify-backend.spec --noconfirm --distpath ../src-tauri/binaries --workpath build` → `cd frontend && npm run tauri -- build --bundles app`. 게이트: `cargo check`, `cargo test`(4 passed), `cargo clippy -- -D warnings`, 백엔드 `pytest` 476 passed.

| 항목 | 결과 |
| --- | --- |
| 빌드 | 실측: PyInstaller 6.22.3 `62s`(sidecar `214M`, `.onnx` 미포함), `tauri build` `44s`, `Wikify.app` `235M` |
| 기동 (`open Wikify.app`) | 실측: sidecar가 `127.0.0.1:<임의 포트>`에만 바인드, 토큰 없는 `/api/health/`는 `401`, WebView 요청은 프록시 경유 `200`(`sidecar.log`), 기존 PG·ES 컨테이너 재생성 없음 |
| 셸 PATH 없는 기동 (Finder 조건) | 실측: `env -i HOME PATH=/usr/bin:/bin:/usr/sbin:/sbin`으로 실행 → `9s` 만에 sidecar 대기, 토큰 포함 `/api/health/`·`/api/wiki/pages/` `200`, `sidecar.log`에 로컬 토큰 0건 |
| Docker 자동 기동 | 실측: `docker stop llm-wiki-es` 후 실행 → ES 재기동·sidecar 대기까지 `22s` |
| Docker 중지 | 실측: `DOCKER_HOST`를 없는 소켓으로 지정 → "Docker가 실행 중이 아닙니다…" 안내문과 "다시 시도" 버튼 표시, 다시 눌러도 앱 생존·sidecar 미기동 |
| 종료 후 고아 프로세스 | 실측: 창 닫기 버튼·Cmd+Q 각각 종료 후 `pgrep wikify-backend` 0건, 셸 `kill -9` 후 약 `0.5s` 안에 sidecar 자진 종료 |
| Keychain 키 설정 | 실측(화면 조작): 설정에서 버리는 키 저장 → Keychain 항목 생성(접근 대화상자 없음) → sidecar 새 PID로 재시작·env에 키 주입 → 다시 열면 키 칸이 비고 "저장됨" 표시, `sidecar.log`에 키 0건. 빈 키로 저장하면 기존 키 유지 |
| 화면·폴더 선택기 | 실측(화면 조작): 부트 문구 → 위키 UI 진입, 네이티브 폴더 선택 → `LOCAL_SOURCE_ROOTS=desktop=<경로>`로 재시작 → 폴더 목록 표시(수집 실행은 개발 DB 보호를 위해 하지 않음) |
| `.dmg` (참고, 배포는 M5) | 실측: `tauri build --bundles dmg` `59s`, `Wikify_0.1.0_aarch64.dmg` `94.5MiB`, 마운트한 앱으로 UI 진입·종료 후 고아 0건 |
| 웹 개발 모드 | 실측: `runserver` + Vite 프록시에서 `/api/health/`·`/api/wiki/pages/` `200`, 부트 관문 없이 `main.js` 로드 |

## 8. M5 데스크톱 패키징과 클린 스모크 (2026-12-16 KST)

[CD Release #49641513562](https://github.com/3-Way-Merge/wikify/actions/runs/49641513562)에서 `f57788e`의 세 OS 빌드가 통과했다. 첫 시도에서 GitHub 호스팅 러너가 배정되지 않은 macOS 잡만 같은 커밋으로 재실행했다. `publish_release=false`로 GitHub Release 게시와 GHCR 로그인을 건너뛰었다.

| Actions artifact | 설치 파일 | 크기(B) | SHA-256 대조 |
| --- | --- | ---: | --- |
| [macOS](https://github.com/3-Way-Merge/wikify/actions/runs/49641513562/artifacts/16948190542) | `Wikify_0.1.0_aarch64.dmg` | 99,412,087 | 일치 |
| [Windows](https://github.com/3-Way-Merge/wikify/actions/runs/49641513562/artifacts/16929821808) | `Wikify_0.1.0_x64_en-US.msi` | 95,633,568 | 일치 |
| Windows | `Wikify_0.1.0_x64-setup.exe` | 73,977,723 | 일치 |
| [Linux](https://github.com/3-Way-Merge/wikify/actions/runs/49641513562/artifacts/16928867359) | `Wikify_0.1.0_amd64.AppImage` | 201,628,152 | 일치 |
| Linux | `Wikify_0.1.0_amd64.deb` | 135,122,046 | 일치 |

각 artifact(보관 30일)를 내려받아 `shasum -a 256 -c SHA256SUMS-*.txt`로 검사했다. 소스 번들 `wikify-sha-f57788e.tar.gz`도 체크섬과 일치했다.

### 8.1 빌드·실행에서 확인한 문제

- [첫 실행](https://github.com/3-Way-Merge/wikify/actions/runs/49634246688)은 세 OS 모두 Django 훅에서 `DJANGO_SECRET_KEY environment variable must be set and non-empty`로 실패했다. 빌드 단계에만 임시 값을 넣었다. 실행 시 앱이 새 키를 만든다.
- [두 번째 실행](https://github.com/3-Way-Merge/wikify/actions/runs/49635142113)은 세 OS 빌드를 마쳤지만 같은 커밋의 로컬 DMG에서 `Unknown command: 'download_embedding_model'`이 발생했다. PyInstaller에 누락된 명령을 명시하고 세 OS에서 패키징된 실행 파일의 도움말을 검사한다.
- macOS 번들 검증과 Keychain 허용 앱 검사가 실패해 인증서 없는 ad-hoc 서명(`-`)을 적용했다. 수정본에서 `codesign --verify`와 전용 Keychain 설정 읽기를 확인했다.
- 명령 복구 후에도 컴파일 6건이 성공한 시점의 ES 섹션은 0건이었다. `tokenizers 1.0.0`에서 `Tokenizer.encode`가 사라진 것을 설치본에서 재현해 버전을 `<1`로 제한했다. `0.23.3`으로 다시 빌드한 뒤 아래 과정을 처음부터 실행했다.
- [Windows 잡](https://github.com/3-Way-Merge/wikify/actions/runs/49639870381/job/152884840646)은 한국어 도움말을 `cp1252`로 출력하다 `UnicodeEncodeError`로 실패했다. 패키징한 Python에 UTF-8 모드를 지정하고 [수정 후 로그](https://github.com/3-Way-Merge/wikify/actions/runs/49641513562/job/152898974863)에서 한국어 출력과 설치 파일 2개 생성을 확인했다.

### 8.2 macOS 27.3 arm64 클린 스모크

`4a1058e`의 로컬 DMG를 마운트해 별도 경로에 복사했다. 새 앱 데이터 폴더와 전용 Docker 엔진을 사용했다. 기존 사용자 DB와 ES는 정지 상태로 보존했다.

| 단계 | 실측 확인 |
| --- | --- |
| 설치·실행 | 앱이 빈 볼륨에 PostgreSQL 16.16과 ES 8.15.3(Nori)을 기동했다. 둘 다 `healthy`, 원문·위키·스키마 각 0건, ES 색인 없음. `/api/health/`는 토큰 없이 401, 인증 후 200. |
| 설정·모델 | 전용 Keychain에 실제 API 키와 로컬 폴더를 입력하고 재기동했다. 앱이 내려받은 Qwen3 INT8 613,527,539 B와 토크나이저 11,423,705 B의 SHA-256을 `local_embedding.py`와 독립 대조해 2/2 일치했다. |
| 데모 초기화·수집 | `seeds/schemas.json`의 프리셋 3개를 `POST /api/schemas/`로 등록했다. 텍스트·URL·PDF·로컬 Markdown·실제 Notion 수집 모두 202 이후 성공했다. 각 1문서·1버전, 청크는 순서대로 7·1·1·7·3개였다. |
| 컴파일 | 개인 원문의 외부 전송을 막기 위해 Notion 수집 직전의 DB 복사본에서 진행했다. 텍스트와 Markdown 2건으로 41.81초에 위키 6건 생성, 수리 0건, 실패 0건. 인용 31/31 원문 일치, ES 벡터 23/23. |
| Dreaming | 남은 원문 2건을 15.73초에 처리했다. 위키 1건 생성, 충돌 제안 1건 `pending`, 실패 0건. 최종 인용 35/35 원문 일치, 768차원 Qwen3 벡터 27/27. |
| 오프라인 검색 | 설치본의 사이드카에서 API 키 없이 로컬 ES 포트만 허용했다. BM25 질문으로 `vector` 3건(첫 호출 1,013ms), `hybrid` 3건(137ms), 최고 벡터 점수 0.8308을 확인했다. |
| RAG | 실행 중인 앱의 `POST /api/chat/`이 200을 반환했다. `hybrid` 2,506ms, 희귀어 가중치와 문서 길이 보정에 대한 답변의 인용 1건을 원문 청크와 대조했다. |
| 종료·복원 | 앱에 SIGTERM을 보낸 뒤 `wikify-desktop`과 `wikify-backend` 각 0건. 임시 키를 제거하고 격리 볼륨을 비운 뒤 `loaddata demo` 65개 객체, 재색인 5건·실패 0건, ES 14섹션을 확인했다. |

**최종 Actions DMG 재검증** — 위 스모크 이후 변경은 Python UTF-8 옵션 한 줄이다. `f57788e` DMG를 마운트하고 복사한 앱에서 ad-hoc 서명, 한국어 도움말, UTF-8 모드, `download_embedding_model`의 기존 파일 검증, Django `check`를 확인했다. API 키와 외부 연결 없이 복원된 데모에 질의해 `vector`·`hybrid` 각각 3건을 받았다.

**미확인·대체 범위** — 창 자동화가 `cgWindowNotFound`를 반환했다. 키 입력은 전용 Keychain, 수집부터 챗봇까지는 설치본이 띄운 인증된 로컬 API로 검증했다. 설정 화면·폴더 선택기·창 닫기 조작, Linux 설치 실행, 실제 배포는 확인하지 않았다. Windows 설치 실행은 §8.3에 기록했다.

### 8.3 Windows 11 Pro x64 설치·실행 (2026-12-17 KST)

OS 빌드 10.0.26300, Docker Desktop 29.10.1. Actions 설치 파일과 같은 단계로 만든 로컬 빌드를 모두 설치했다. 실제 키 검증 전에 `infra` 볼륨을 비웠다. 화면 조작은 접근성 트리 자동화로 했다. WebView2가 띄운 파일 열기 대화상자에는 Win32 메시지로 경로를 넣었다.

| 단계 | 실측 확인 |
| --- | --- |
| Actions 설치 파일 | `f57788e` artifact를 `sha256sum -c`로 대조해 2/2 일치했다. NSIS 설치 후 8초 안에 첫 화면이 떴다. MSI를 관리 설치(`msiexec /a`)로 풀어 NSIS 설치본과 비교하니 4,725개 파일 중 번들 종류 표식 2바이트가 다른 `wikify-desktop.exe`만 달랐다. |
| 로컬 빌드 | Python 3.13 venv, `npm ci`, PyInstaller, `tauri build --bundles msi,nsis`가 4분 21초에 끝났다. MSI 91.37 MiB, NSIS 70.70 MiB. 패키징한 사이드카에서 UTF-8 모드, 한국어 도움말, `check`, onnxruntime 1.32.0과 tokenizers 0.23.3 로드를 확인했다. `cargo test` 4/4. |
| 첫 실행 | ES 이미지가 없는 상태에서 Nori 이미지를 빌드하고 두 컨테이너가 `healthy`가 됐다. 빈 볼륨에서 첫 화면까지 24초. 사이드카는 `127.0.0.1`에만 바인드했고 토큰이 없거나 틀리면 401을 반환했다. |
| 설정·모델 | 설정 화면에서 키와 모델을 저장하자 Credential Manager에 `settings.Wikify`가 생기고 사이드카가 한 번 재시작했다. 사이드카 명령으로 받은 Qwen3 INT8 613,527,539 B와 토크나이저 11,423,705 B의 SHA-256이 코드 상수와 2/2 일치했다. 768차원 추론은 1.09초였다. |
| 수집 | 폴더 선택기로 한글과 공백이 든 경로를 골랐다. 3건 스캔, 2건 생성, `메모.txt` 1건 제외. `external_id`는 `/`로 이은 상대 경로의 해시와 같았다. 화면에서 텍스트(시드 03) 6청크, PDF(시드 04 인쇄본) 1청크, URL(`https://example.com/`) 1청크를 수집했다. |
| 컴파일 | 실제 키, `gpt-6-luna`, API 임베딩으로 로컬 원문 2건에서 46초에 위키 6건을 만들었다. 실패 0건, ES 21섹션. |
| Dreaming | 남은 원문 3건을 47.82초에 처리했다. RRF 문서 1건 생성, 청킹 문서 보강 1건, 충돌 제안 2건 `pending`, 실패 0건. URL 원문은 어떤 인용에도 쓰이지 않았다. 인용 47/47(현재 버전 41/41)이 원문 청크와 일치했고, ES 25섹션 모두 768차원 벡터였다. |
| 제안·RAG | 질문 패널에서 청크 크기 권장값을 묻자 2.8초에 "500토큰"과 인용 1건을 답했다. 청킹 충돌 제안을 수락하니 3판(`proposal_accept`)이 생기고 ES 색인이 그 판으로 바뀌었다. 같은 질문에 `hybrid` 2,430ms로 "200토큰"을 답했다. |
| 종료·보안 | 창 닫기 후 `wikify-desktop`과 `wikify-backend` 각 0건. 셸을 강제 종료하자 사이드카가 130ms 안에 스스로 끝났다. DB 덤프, ES, 앱 데이터 폴더, `sidecar.log`에서 API 키 0건. 검증 뒤 앱, 데이터, 자격 증명, 볼륨을 지웠다. |

**Windows에서 고친 문제** — 세 가지 모두 Actions 설치 파일에서도 재현됐다.

- **콘솔 창**: GUI 앱이 `docker`와 사이드카를 띄울 때 Windows 터미널 창이 함께 열렸다. 사이드카 창을 닫으면 화면은 그대로인데 백엔드만 죽었다. 자식 프로세스를 모두 `CREATE_NO_WINDOW`로 띄운다. 수정본으로 설치부터 종료까지 두 차례(40분, 18분) 창을 감시해 콘솔 창 0건을 확인했다.
- **컴파일 멈춤**: M4에서 넣은 고아 방지 스레드가 stdin을 막힌 채로 읽으면, 다른 스레드의 첫 `numpy` import(DLL 로드)가 멈췄다. 위키는 저장됐지만 Job이 `running`에 머물고 ES 색인은 0건이었다. `py-spy` 스택과 최소 재현으로 원인을 확인했다. Windows에서는 stdin 대신 부모 프로세스 핸들을 기다린다.
- **PDF 업로드**: WebView2가 커스텀 프로토콜로 보내는 multipart에서 파일 바이트를 빼서 서버가 `The submitted file is empty.`를 반환했다. 데스크톱에서는 FormData를 미리 바이트로 직렬화해 보낸다. macOS와 Linux 데스크톱도 이 경로를 쓰지만 수정 후 다시 확인하지 않았다.

**미확인·대체 범위** — MSI 실제 설치는 관리자 권한이 필요해 관리 설치 추출로 대신했다. 설정의 `로컬 Qwen3` 전환은 선택 상자가 배경 입력을 받지 않아, 사이드카 명령으로 내려받기와 추론만 확인했다. 프리셋 스키마 3개는 임시 사이드카의 `POST /api/schemas/`로 등록했다. Notion 수집(토큰 없음), 코드 서명과 SmartScreen, Docker 미설치 안내, 수정본의 Actions 재빌드는 확인하지 않았다. NSIS 사용자 설치 경로가 앱 데이터 폴더(`%LOCALAPPDATA%\Wikify`)와 같아 제거 후에도 `models`·`media`가 남는다. Windows에서 `pytest`는 477건 통과, 5건 실패했다. 실패는 심볼릭 링크 권한, `core.autocrlf` 줄바꿈, 경로 구분자 차이에서 온 테스트 이식성 문제로, Ubuntu CI와는 관계없다.
