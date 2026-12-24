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
2. **일일 자동 실행의 실제 하루치 흐름**: 실제 피드로 모은 글을 예약된 Dreaming이 실제 LLM으로 반영하는 전체 흐름. 토픽 수집 자체는 LLM을 부르지 않습니다(`docs/SPEC.md` §4.6).
3. **원문 청크 RAG 대비 정량 비교(선택 확장)**: 동일 질의 세트 기준 컴파일된 Gold 위키 색인 vs 원문 Bronze 청크 직접 색인의 노이즈 혼입률·상충 응답률·토큰 소모 비교.
4. **데스크톱에서 아직 확인하지 않은 항목**은 Docker 미설치 PC에서의 기동(§9.6), WebView의 `/media/` 본문 이미지, Windows MSI 실제 설치, Linux 설치 실행이다. 3-OS 빌드와 macOS·Windows 설치본의 검증 결과는 §8에 기록했다.
5. **제안 검수 배지의 숫자**: 사이드바 배지는 보이는 문서의 제안만 더해, 숨긴 문서의 복원 제안을 세지 않습니다. 브리핑 카드의 `승인 대기`와 제안 목록에는 나옵니다.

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

---

## 9. M6 Docker 제거 · SQLite 단독 실행과 검색 3조합 비교 (2026-12-18 KST)

브랜치 `feat/T28-sqlite-standalone`. 채택/기각 기준은 실험 전에 [ADR 0006](adr/0006-sqlite-standalone-migration.md)으로 먼저 커밋했다(`dc11cf3`). macOS 27.3 arm64, Python 3.14.8, SQLite 3.53.1, numpy 2.5.5, onnxruntime 1.32.0. 세 조합 모두 같은 데모 시드(`loaddata demo`, 위키 5건 · 14섹션)를 넣고 `reindex_wiki`로 14섹션 모두 768차원 벡터를 확인했다. PG는 별도 DB `wikify_m6_eval`, ES는 `wiki_sections_m6_gms`·`wiki_sections_m6_qwen3`, SQLite는 임시 파일을 썼고 실험 뒤 모두 지웠다(기존 `llm_wiki` DB와 `wiki_sections` 19건은 그대로).

### 9.1 `eval_search` 3조합 (조합마다 3회)

`Gate`는 정답 8문항 중 1차 보류 관문을 통과한 수다(새 지표). 모두 막아도 Refusal은 `2/2`가 되므로 함께 본다. 임계값은 ①·② `keyword 3.5`, ③ `keyword 0.73`(§9.2), 벡터는 ① `0.77`, ②·③ `0.735`.

| 조합 | 모드 | Hit@3 | Gate | Refusal | 평균 지연 (3회) |
| --- | --- | --- | --- | --- | --- |
| ① `PG+ES(GMS)` | `keyword` · `vector` · `hybrid` | `6/8` · `8/8` · **`8/8`** | `6/8` · `8/8` · **`8/8`** | `2/2` 모두 | `19~28` · `635~700` · **`615~651 ms`** |
| ② `PG+ES(Qwen3)` | `keyword` · `vector` · `hybrid` | `6/8` · `8/8` · **`8/8`** | `6/8` · `6/8` · **`7/8`** | `2/2` 모두 | `20~35` · `196~347` · **`62~116 ms`** |
| ③ `SQLite(FTS5+numpy, Qwen3)` | `keyword` · `vector` · `hybrid` | `6/8` · `8/8` · **`8/8`** | `6/8` · `6/8` · **`7/8`** | `2/2` 모두 | `3.8~5.6` · `154~185` · **`48~67 ms`** |

- `vector` 평균에는 프로세스의 첫 벡터 질의(모델 로드)가 들어 있다. `hybrid`만 새 프로세스에서 따로 재면 첫 질의 / 나머지 9문항 평균이 ① `1,033~1,530` / `596~609 ms`, ② `786~1,296` / `57.9~60.0 ms`, ③ `704~776` / `40.2~40.4 ms`(각 3회)다.
- ②·③에서 보류된 정답은 `Q07`(영어 교차 질의) 하나다. 이 14섹션 데모에서 `Q07` 벡터 점수가 ② `0.7306`, ③ `0.7292`로 `0.735`보다 낮다. §3.3(19섹션)에서는 `0.7473`으로 통과했다.

### 9.2 벡터 점수 동등성과 키워드 임계값 재보정

- **벡터**: 10문항과 평가 외 4문항 모두 ③ `(1+cos)/2`와 ② ES `_score`의 1위 점수 차이가 `0.0028` 이하였다(최대 `Q10`). `0.735` 기준으로 정답 `Q07`(② `0.7306` · ③ `0.7292`)과 무관 `"파이썬 딕셔너리 정렬 방법"`(② `0.7226` · ③ `0.7228`)이 두 조합에서 같은 쪽(보류)에 있어 `0.735`를 그대로 쓴다.
- **키워드(FTS5 `-bm25`)**: 무관 질의 4건(`Q09`, `Q10`, `"오늘 서울 날씨는?"`, `"파이썬 딕셔너리 정렬 방법"`)은 키워드 결과가 0건이고, 정답 최소는 `Q06` `1.4696`이다. 사전 절차대로 중간값 `0.7348`을 내려 **`0.73`**으로 정했다. ES에서 `Q10`이 `"한국"` 형태소로 `2.2739`점을 받던 오매칭은 `unicode61`이 `"한국시리즈"`를 한 토큰으로 보므로 생기지 않는다.
- **FTS5 IDF 바닥값**: FTS5는 IDF를 `log((N - n + 0.5) / (n + 0.5))`로 계산하고 0 이하는 `1e-6`으로 둔다. 데모처럼 섹션 절반 이상에 나오는 `"검색"`만으로 된 질의는 결과는 나오지만 키워드 점수가 0에 가깝다. 흔한 단어만으로는 관문을 넘지 못하게 하는 보수적인 방향이다(ES IDF는 `log(1 + …)`로 항상 양수).

### 9.3 FTS5 토크나이저 비교 (③, `RAG_SCORE_THRESHOLD_KEYWORD=0.73`)

| 후보 | `"검색"` · `"청킹"` · `"AI"` 결과 수 | `keyword` Hit@3 / Gate | 정답 `keyword` 점수 범위 | `hybrid` Hit@3 / Gate |
| --- | --- | --- | --- | --- |
| (A) `trigram` | **`0` · `0` · `0`** (3글자 미만 질의 불가) | `5/8` / `6/8` | `1.48~6.56` | `8/8` / `7/8` |
| (B) `unicode61` 원문 | `3` · `3` · `1` | **`6/8` / `6/8`** | `1.47~8.63` | `8/8` / `7/8` |
| (C) `tokenize()` 조사 분리 + `unicode61` | `3` · `3` · `1` | **`6/8` / `6/8`** | `1.47~12.71` | `8/8` / `7/8` |

데모에는 `"AI"`가 없어 `"AI 개요"` 섹션 1개를 임시로 넣고 쟀다. (A)는 기준 2(2글자 토큰)에서 탈락했다. (B)와 (C)는 10문항의 적중·관문 결과가 문항별로 같았고, (C)는 점수가 높고 `Q04`의 1위 섹션만 달랐다. 사전 규칙(같으면 코드가 짧은 쪽)에 따라 전처리와 중복 토큰 열이 필요 없는 **(B)를 채택**했다. 조사가 붙은 질의(`"검색은"`)는 `keyword` 단독 모드에서 놓칠 수 있고, 기본 `hybrid`에서는 벡터가 보완한다.

### 9.4 콜드 부팅 · 유휴 RAM · 설치 의존성

빌드한 PyInstaller sidecar(215 MB)로 쟀다. 콜드 부팅은 sidecar `migrate` + `runserver` → `/api/health/` `200`까지이고, ①·②는 컨테이너를 멈춘 상태에서 `docker compose up -d --wait`를 포함한다(Docker Desktop 자체 기동은 제외). 유휴 RAM은 `hybrid` 질의 1회 뒤 30초가 지난 시점의 sidecar RSS와 `docker stats` 합계다(Docker VM 오버헤드 제외).

| 조합 | 콜드 부팅 (3회) | sidecar RSS (3회, 중앙값) | PG · ES 컨테이너 | 유휴 합계 | 설치 의존성 |
| --- | --- | --- | --- | --- | --- |
| ① `PG+ES(GMS)` | `14.6 · 14.6 · 14.8 s` (컨테이너 `10.9~11.0 s`) | `175~282` (`221`) MiB | `~21` · `~1,010` MiB | **`~1,252 MiB`** | Docker Desktop, `postgres:16-alpine` 426 MB, `llm-wiki-es-nori` 1.37 GB |
| ② `PG+ES(Qwen3)` | `14.6 · 14.6 · 14.6 s` (컨테이너 `10.9 s`) | `631~829` (`671`) MiB | `~21` · `~1,009` MiB | **`~1,701 MiB`** | ① + Qwen3 모델 613 MB |
| ③ `SQLite(FTS5+numpy, Qwen3)` | **`3.6 · 3.9 · 4.1 s`** | `684~753` (`701`) MiB | 없음 | **`~701 MiB` (② 대비 41%)** | 없음 (첫 실행에 Qwen3 모델 613 MB) |

sidecar RSS 대부분은 Qwen3 ONNX 모델이다. `Wikify.app`은 Tauri 보고 기준 227.47 MiB이고 compose 파일이 번들에서 빠졌다.

### 9.5 동시 쓰기 경합

- **테스트**: 동시 저장 2건(`test_concurrent_puts_with_same_base_save_one_and_conflict_the_other`), 같은 입력 동시 Job 시작, 같은 이름 동시 스키마 생성을 20회 반복해 **20/20 통과, `database is locked` 0건**.
- **판별력**: 설정에서 `transaction_mode="IMMEDIATE"`만 빼고 돌리면 동시 저장은 `[200, 500]`(쓰기 승격 실패), 스키마 생성은 개정 번호 중복으로 실패했다. Job 테스트는 잠금 없이도 통과한다. `start_job_once`의 첫 문장이 UPDATE라 그 시점에 쓰기 잠금을 잡기 때문이다. `IMMEDIATE`는 문장 순서와 상관없이 이를 보장한다.
- **실번들**: 실행 중인 앱 API에 같은 `base_version_no=1`로 `PUT` 2건을 동시에 보내 `409` 1건·`200` 1건, `current_version_no=2`를 확인했다.
- **전체 테스트**: 최종 커밋에서 SQLite 기본 `490 passed`, `DB=postgres` `490 passed`(CI 매트릭스).

### 9.6 실번들 · Docker 없는 실행 · 오프라인 검색 · 온라인 답변

Docker Desktop을 종료해 `docker info`가 실패하고 `PATH=/usr/bin:/bin`에 `docker`가 없는 상태에서 빌드한 `Wikify.app`을 실행했다.

| 단계 | 실측 확인 |
| --- | --- |
| 번들 | 데스크톱 실행 파일에서 `docker` 문자열 0건. 리소스는 `.env.example`, `icon.icns`, `wikify-backend`만 있다. |
| 기동 | 앱 실행부터 `/api/health/` `200`까지 4.7초(새 DB `migrate` 포함), 토큰 없으면 `401`. sidecar 환경은 `DB=sqlite`, `SEARCH_BACKEND=sqlite`, `SQLITE_PATH=<앱 데이터>/wikify.sqlite3`, `RAG_SCORE_THRESHOLD_KEYWORD=0.73`, `RAG_SCORE_THRESHOLD_VECTOR=0.77`(`api`). |
| 시드 · 경합 · 보류 | 번들 sidecar 명령으로 `loaddata demo` 65개 객체와 `reindex_wiki` 5건. §9.5 `PUT` 경합 확인. 무관 질문은 `200` 보류. |
| 종료 | `SIGTERM` 뒤 `wikify-desktop` · `wikify-backend` 각 0건. |
| 오프라인 검색 | 앱 안의 sidecar를 `sandbox-exec '(deny network*)'`로 실행하자 외부 HTTP가 `ConnectError`로 막혔다. 그 상태에서 로컬 Qwen3 `hybrid`가 10문항을 모두 검색해 정답 8문항 중 7건이 관문을 통과하고 무관 2건은 보류됐다(§9.1과 같음). |
| 온라인 답변 | 같은 sidecar를 Tauri와 같은 환경 변수(`EMBEDDING_BACKEND=local`, 임계값, LLM 키)로 띄워 `POST /api/chat/`. `"청킹 권장 크기와 겹침 크기는 얼마인가요?"` → `200`, 2,021 ms, "500토큰 … 50토큰" 답변과 `권장 설정` 출처 1건. `Q07`과 무관 질문은 보류. |

**Windows 11 실기기** — Windows 11 Pro 10.0.26300에서 설치본을 화면 조작으로 검증했다. Docker Desktop은 설치돼 있었지만 꺼진 상태였다. `5bec879` 빌드([CD 실행](https://github.com/3-Way-Merge/wikify/actions/runs/50112488649))의 `Wikify_0.1.0_x64-setup.exe`로 아래 항목을 확인한 뒤 `06a0023` 빌드([CD 실행](https://github.com/3-Way-Merge/wikify/actions/runs/50226621518), `publish_release=false`)로 덮어 설치했다. 두 설치 파일 모두 SHA-256이 `SHA256SUMS-Windows.txt`와 일치했다.

| 단계 | 실측 확인 |
| --- | --- |
| 기동 · DB 파일 | 첫 실행 안내 화면까지 약 7초. `wikify.sqlite3`와 `search.sqlite3`는 모두 WAL 모드. 사이드카는 `127.0.0.1`에만 열렸고 Docker·PostgreSQL·Elasticsearch 프로세스 0건. |
| `로컬 Qwen3` 전환 | 설정 화면의 `임베딩 방식` 선택 상자를 화면 조작으로 바꿨다(§8.3에서는 확인하지 못한 항목). 모델(613,527,539 B)과 토크나이저(11,423,705 B)를 약 22초에 내려받았고 재시작 뒤에도 설정이 유지됐다. |
| 시드 · 로컬 검색 | `loaddata demo` 65개 객체, `reindex_wiki` 5건·실패 0건, 종료 코드 0. 키 없이 무관한 질문 2개는 보류됐고 청킹 질문은 보류되지 않았다. |
| 키 전달 · 온라인 답변 | 설정 화면에 키를 입력한 뒤 `500토큰`·`50토큰`이 든 답변과 출처 1건이 4.7초에 나왔다. `sidecar.log`의 키 패턴 0건. |
| 쓰기 · 동시 쓰기 | 텍스트 원문 2건의 수집과 컴파일 성공. 48초 걸린 컴파일 중에 보낸 질문 2건과 `BM25` 문서 편집 저장이 모두 성공했고 `database is locked` 0건. |
| 종료 · 재기동 | 창을 닫으면 0.6초, 강제 종료하면 38 ms 안에 사이드카가 끝났다. 재기동 뒤 문서 13개와 설정이 유지됐다. |
| 새 색인 첫 동시 연결 | 번들 sidecar의 `shell`로 새 색인 파일에 두 연결을 동시에 여는 시도 200회. `5bec879` 빌드는 181회 `database is locked`, `e96fd66` 수정이 든 `06a0023` 빌드는 0회(같은 PC, 같은 스크립트). |
| 덮어 설치 | 데이터를 지우지 않고 `06a0023`으로 덮어 설치한 뒤 두 DB 파일의 크기와 해시가 그대로였고, 앱은 문서 13개를 그대로 보여 주며 떴다. |

**미확인·대체 범위** — macOS에서는 Keychain에 임시 키를 쓰는 단계가 자동 승인 정책에 막혀, 앱 설정(Keychain) → sidecar 환경 변수로 키가 넘어가는 경로를 다시 확인하지 않았다(코드 변경 없음, M4·M5에서 확인). 온라인 답변은 같은 번들 sidecar에 키를 환경 변수로 넘겨 확인했다. Windows에서는 설정 화면에 넣은 키로 답변이 나오는 것을 확인했다(위 표). Docker가 아예 설치되지 않은 PC와 Linux 실기기 실행은 확인하지 않았다. 대신 세 OS 번들의 SQLite·FTS5 동작은 CD 스모크 단계(`migrate` → `loaddata demo` → `reindex_wiki`)로 확인했다. [CD 실행](https://github.com/3-Way-Merge/wikify/actions/runs/50112488649)(`publish_release=false`)에서 macOS·Windows·Linux 모두 `Installed 65 object(s)`, `재색인 5건, 실패 0건`이었고 릴리스 게시는 건너뛰었다. 검증 중 앱 데이터 폴더의 기존 `sidecar.log`(812 B)는 앱이 실행될 때마다 비우고 새로 쓰므로 이번 실행 로그로 바뀌었다. 검증에 쓴 SQLite 파일은 지웠다.

### 9.7 ADR 0006 기준 판정

| 기준 | 결과 |
| --- | --- |
| 1. 품질 (`hybrid`) | Hit@3 ③ `8/8` = ②, Refusal `2/2`, Gate ③ `7/8` = ② **충족** |
| 2. 2글자 토큰 | `"검색"` 3건, `"AI"` 1건 **충족** (`trigram` 0건) |
| 3. 벡터 점수 동등성 | 최대 차이 `0.0028` ≤ `0.005`, `Q07`·딕셔너리 질의 같은 쪽 **충족** |
| 4. 지연 | `hybrid` ③ `48~67 ms` ≤ ② `62~116 ms` + 20 ms **충족** |
| 5. 운영 | Docker 정지·PATH 제외 기동, 오프라인 검색, 온라인 답변 통과. 콜드 부팅 `3.9 s` ≤ `14.6 s`, RAM 41% ≤ 50%, Docker 불필요 **충족** |
| 6. 무결성 | SQLite·PG 각 `490 passed`, 경합 20/20, `database is locked` 0건 **충족** |

---

## 10. M7 검색·RAG 품질 실측: 실험 ①·② (2026-12-18 첫 실측 · 2026-12-19 최종 코드 재측정, KST)

브랜치 `feat/T29-rag-quality-eval`. 채택/기각 기준은 실험 전에 [ADR 0007](adr/0007-rag-query-optimization-and-drilldown.md) §2~§8로 먼저 커밋했다(`42ef77d`). 평가 세트는 원문 16건, 컴파일·Dreaming 결과를 손대지 않고 고정한 `seeds/eval/gold.json`(`77f141e`, 위키 54문서), 56문항 `seeds/eval/questions.json`(정답 표시·G 6문항 `713684a`)이다. `eval_rag`는 두 번 돌렸다.

- **첫 실측 (2026-12-18 07:42:53~07:51:21 UTC, 커밋 `e242469`의 코드, LLM `270`회)**: 단계 1 판정과 검색 전용 분해의 근거다(§10.2 끝의 첫 실측 표, §10.3). 이때 단계 2·3과 `Gold`·`Gold+드릴다운`은 기각된 단계 1(별칭·가중치)을 켠 채로 쟀으므로 그 판정은 쓰지 않는다.
- **재측정 (2026-12-19 05:14:31~05:20:27 UTC, 최종 코드 `87b45fc`, LLM `226`회)**: 단계 1 코드를 지운 뒤 한 번만 돌렸고 `stopped=false`였다. **단계 2·3, 공통 가드, 보류 마진의 최종 판정은 모두 이 실행의 수치에 근거한다.** 다시 돌려 나은 수치를 고르지 않았다.
- **실험 ② 재실험 (2026-12-23 23:29~23:32 UTC, 커밋 `30666a7`의 코드, `claude-haiku-5-5`, LLM `135`회)**: 실험 ②(§10.4)의 수치와 판정은 이 실행에 근거한다. 조합마다 한 번만 돌렸다.

이 절의 수치는 위 세 실행의 출력(`eval_rag` JSON·표준 출력, `eval_search`, `pytest`)에서만 옮겼고, 표마다 어느 실행인지 적었다.

### 10.1 환경과 측정 조건

- macOS 27.3 arm64, Python 3.14.8, SQLite 3.53.1, numpy 2.5.5, onnxruntime 1.32.0.
- `DB=sqlite`, `SEARCH_BACKEND=sqlite`, `EMBEDDING_BACKEND=local`(Qwen3-Embedding-0.6B int8), `USE_MOCK_LLM=false`, `LLM_MODEL=gpt-6-sol`(GMS, 실험 ②만 `claude-haiku-5-5`). 임계값은 `RAG_SCORE_THRESHOLD_KEYWORD=0.73`, `RAG_SCORE_THRESHOLD_VECTOR=0.735`이고 모든 단계에서 그대로 썼다.
- 임시 `SQLITE_PATH`를 썼다. `eval_rag`는 위키·Bronze(원문 청크) 색인을 임시 폴더에 따로 만들고 끝나면 지운다. 재측정의 `eval_rag`는 `0 기준선` → `2 +history` → `3 +drilldown`과 `Gold`·`Gold+drilldown`·`Bronze`를 돌고, 검색 전용 분해는 없다.
- **`Gold` 측정 조건 (Task 8 결과를 그대로 씀)**: 노이즈 원문 2건은 위키에 들어가지 않았다. 충돌 원문 2건은 `Proposal` 없이 `add`로 자동 반영돼, 미승인 값(`2,150`·`26분`·`22%`·`58분`)이 승인된 값과 같은 gold 섹션에 "미승인 조정안" 문장으로 들어 있다(I05~I08의 `conflict_terms`). G 6문항은 모두 채웠다. A05(46일)·C02(99.87%)는 답이 두 문서에 있지만 `gold_slug`는 하나이고, E01·E06·F02·F06은 앞 주제가 두 문서에 걸치지만 `history_slug`는 하나다.
- **채점**: 모두 코드로 채점한다(LLM 채점 없음). 문자열 대조에서 숫자 사이의 쉼표만 빼고 비교한다(`1,740` ↔ `1740`). 이 규칙은 실측 전에 정했다. 문항·정답 표시·가중치·임계값·프롬프트는 결과를 보고 고치지 않았다.
- **LLM 호출**: 재측정 `226`회(실험 ① `165` = 단계 0 `43` + 단계 2 `55` + 단계 3 `67`, 실험 ② 새 호출 `61` = `Gold` I문항 `7` + `Gold+드릴다운` I문항 `10` + `Bronze` `44`). 첫 실측 `270`회와 Task 8의 컴파일·Dreaming `11`회를 더해 Run 누계 **`507`회**(상한 `600`)다. 실험 ② 재실험의 `135`회는 이 누계에 넣지 않았다. 아래 표의 조합별 호출 수에는 다시 쓴 행의 호출도 들어 있어 합이 226이 아니다.

### 10.2 실험 ① 단계별 결과 (A~H 48문항)

Hit@3 분모는 `gold_terms`가 있는 42문항(H 제외)이다. 오보류율 분모는 A~F 36문항이다.

**재측정 (2026-12-19, 판정 근거)**:

| 지표 | 0 기준선 | 2 `+history` | 3 `+드릴다운` |
| --- | --- | --- | --- |
| Hit@3 (42) | `29/42` | `31/42` | `31/42` |
| 정답 (42) | `27/42` | `30/42` | `36/42` |
| 오보류율 (A~F) | `8/36` | `5/36` | `4/36` |
| H 오답변 | `0` | `0` | `0` |
| 주제 전환 오염률 (F) | `0/6` | `0/6` | `0/6` |
| 세부 수치 정답률 (G) | `0/6` | `0/6` | `5/6` |
| 검색 평균 지연 | `65.9 ms` | `75.6 ms` | `75.0 ms` |
| 질문당 LLM 호출 | `0.9` | `1.1` | `1.4` |
| 호출 종류 | 답변 `43` | 답변 `43` · 재작성 `12` | 답변 `43` · 재작성 `12` · 드릴다운 `12` |
| `answer_question` 평균 지연 | `1,576.7 ms` | `1,851.3 ms` | `2,206.7 ms` |
| 답변 입력 토큰 평균 | `386.0` | `387.9` | `618.0` |

범주별 Hit@3 / 정답 (재측정):

| 범주 | 0 기준선 | 2 `+history` | 3 `+드릴다운` |
| --- | --- | --- | --- |
| A 일반 | `4/6` / `6/6` | `4/6` / `6/6` | `4/6` / `6/6` |
| B 의역 | `4/6` / `4/6` | `4/6` / `4/6` | `4/6` / `4/6` |
| C 영문·약어 | `3/6` / `3/6` | `3/6` / `3/6` | `3/6` / `3/6` |
| D 숫자·코드 | `5/6` / `6/6` | `5/6` / `6/6` | `5/6` / `6/6` |
| E 후속 턴 | `2/6` / `2/6` | `4/6` / `5/6` | `4/6` / `6/6` |
| F 주제 전환 | `6/6` / `6/6` | `6/6` / `6/6` | `6/6` / `6/6` |
| G 세부 수치 | `5/6` / `0/6` | `5/6` / `0/6` | `5/6` / `5/6` |

- **단계 2 E**: `2 +history` 행 E Hit@3 `4/6`(E01·E03·E04·E05) − `0 기준선` `2/6`(E01·E05) = `+2`로 채택 기준(+3)에 못 미친다. 같은 설정의 두 번째 표본인 `3 +drilldown` 행도 E Hit@3 `4/6`(E01·E03·E05·E06)이다. E04·E06이 두 행에서 갈렸고, 행에 재작성 질의가 남지 않아 원인은 확인하지 않았다(미검증). E 정답은 `2/6 → 5/6`이다.
- **보류된 A~D 문항 (세 행 모두)**: B01(1차 관문 통과, 답변 LLM `insufficient`, 단계 3에서는 드릴다운도 `insufficient`), C01·C02·C06(1차 관문에서 보류, 1위 벡터 `0.7338`·`0.7157`·`0.7289` < `0.735`).
- A02·A03·D06(세 행 모두), E02(`2 +history`·`3 +drilldown`), E04(`3 +drilldown`)는 Hit@3가 `False`인데 정답이다(정답 문서가 아닌 섹션이나 드릴다운 원문에서 답이 나옴). 그래서 E 정답이 E Hit@3보다 많다. 표시를 고치지 않고 그대로 셌다.
- **재작성**: `history`가 없는 문항(A~D·G·H)의 재작성 호출은 `2 +history`·`3 +drilldown` 모두 `0`회이고, `history`가 있는 E·F 12문항은 문항마다 정확히 `1`회다. 그래서 `3 +drilldown` 행의 A~D·G·H는 "기준선 + 드릴다운"과 같은 설정이다.
- **드릴다운 (단계 3)**: 발동 `12`회 = 2차 관문 `insufficient=true` `12`건(B01·E04·G01~G06·H03~H06), 1차 관문에서 보류된 문항에서의 발동 `0`회, 발동한 문항당 호출 `1`회. 드릴다운 뒤에도 보류된 6건(B01·G04·H03·H04·H05·H06)은 모두 드릴다운 LLM이 `insufficient`라고 답한 것이고, 인용 코드 재검증에 실패해 보류된 건은 `0`건이다. "인용되지 않은 청크에만 있는 값"을 묻는 H05·H06은 보류로 남았다.

**첫 실측 (2026-12-18, 단계 1 판정 근거)**: 단계 0·1 열이 단계 1 판정의 근거다. ⚠ 단계 2·3 열은 기각된 단계 1을 켠 채로 잰 값이라 판정에 쓰지 않는다.

| 지표 | 0 기준선 | 1 `+aliases/RRF` | 2 `+history` ⚠ | 3 `+드릴다운` ⚠ |
| --- | --- | --- | --- | --- |
| Hit@3 (42) | `29/42` | `32/42` | `35/42` | `34/42` |
| 정답 (42) | `27/42` | `26/42` | `30/42` | `37/42` |
| 오보류율 (A~F) | `8/36` | `9/36` | `5/36` | `4/36` |
| H 오답변 | `0` | `0` | `0` | `0` |
| 주제 전환 오염률 (F) | `0/6` | `0/6` | `0/6` | `0/6` |
| 세부 수치 정답률 (G) | `0/6` | `0/6` | `0/6` | `6/6` |
| 검색 평균 지연 | `64.9 ms` | `68.0 ms` | `71.2 ms` | `71.0 ms` |
| 질문당 LLM 호출 | `0.9` | `0.9` | `1.1` | `1.4` |
| 호출 종류 | 답변 `43` | 답변 `43` | 답변 `43` · 재작성 `12` | 답변 `43` · 재작성 `12` · 드릴다운 `13` |
| `answer_question` 평균 지연 | `1,752.6 ms` | `1,606.3 ms` | `1,968.3 ms` | `2,380.5 ms` |
| 답변 입력 토큰 평균 | `386.0` | `389.8` | `398.4` | `652.2` |

범주별 Hit@3 / 정답 (첫 실측):

| 범주 | 0 기준선 | 1 | 2 ⚠ | 3 ⚠ |
| --- | --- | --- | --- | --- |
| A 일반 | `4/6` / `6/6` | `5/6` / `6/6` | `5/6` / `6/6` | `5/6` / `6/6` |
| B 의역 | `4/6` / `4/6` | `4/6` / `4/6` | `4/6` / `4/6` | `4/6` / `4/6` |
| C 영문·약어 | `3/6` / `3/6` | `3/6` / `3/6` | `3/6` / `3/6` | `3/6` / `3/6` |
| D 숫자·코드 | `5/6` / `6/6` | `6/6` / `6/6` | `6/6` / `6/6` | `6/6` / `6/6` |
| E 후속 턴 | `2/6` / `2/6` | `2/6` / `1/6` | `5/6` / `5/6` | `4/6` / `6/6` |
| F 주제 전환 | `6/6` / `6/6` | `6/6` / `6/6` | `6/6` / `6/6` | `6/6` / `6/6` |
| G 세부 수치 | `5/6` / `0/6` | `6/6` / `0/6` | `6/6` / `0/6` | `6/6` / `6/6` |

### 10.3 단계 1 검색 전용 분해 (LLM 호출 없음, A~H 48문항)

| 구성 | 색인 | RRF 가중치 | Hit@3 (42) | B·C·D Hit@3 (18) | Gate (48) | Hit@3가 기준선과 다른 문항 |
| --- | --- | --- | --- | --- | --- | --- |
| 기준선 (단계 0과 같은 검색) | 별칭 없음 | `1:1` | `29/42` | `12/18` | `43/48` | - |
| `별칭만` | 별칭 있음 | `1:1` | `32/42` | `13/18` | `43/48` | A02·D06·G04 +1 |
| `가중치만` | 별칭 없음 | 질의별 | `30/42` | `12/18` | `43/48` | A02 +1 |
| 둘 다 (단계 1) | 별칭 있음 | 질의별 | `32/42` | `13/18` | `43/48` | A02·D06·G04 +1 |

둘을 합친 결과는 `별칭만`과 문항 단위로 같다. `가중치만`은 B·C·D에서 개선이 없다(A02 하나는 `별칭만`도 얻는다). 1차 관문 통과 수(Gate)는 네 구성이 모두 `43/48`이라, C01·C02·C06의 보류는 별칭과 가중치 어느 쪽으로도 풀리지 않았다.

### 10.4 실험 ② `Gold` vs `Bronze` vs `Gold+드릴다운` (A~D·G·H·I 44문항, 2026-12-24 `claude-haiku-5-5`)

답변 LLM을 GMS 키의 기본 모델인 `claude-haiku-5-5`(`LLM_MODEL` 빈 값)로 바꿔 다시 재고 이전 `gpt-6-sol` 수치를 대체했다(이전 표는 커밋 `30666a7`의 이 절). 2026-12-23 23:29~23:32 UTC, 커밋 `30666a7`의 코드, Python 3.13.16, LLM `135`회(`Gold` `38` · `Bronze` `44` · `Gold+드릴다운` `53`). 임베딩·임계값·평가 세트·채점은 §10.1과 같다. `gold.json` 위키는 `gpt-6-sol`이 쓴 것을 그대로 썼으므로 바뀐 것은 답변 모델뿐이다.

Hit@3·정답 분모는 `gold_terms`가 있는 34문항이다. 오보류율 분모는 A~D 24문항이다. 세 조합은 실험 ①의 행을 다시 쓰지 않고 44문항씩 따로 한 번 돌았다.

| 지표 | `Gold` | `Bronze` | `Gold+드릴다운` |
| --- | --- | --- | --- |
| 노이즈 혼입률 | `0/44` | `16/44` (B3·C4·D3·G1·H1·I4) | `0/44` |
| 상충 응답률 (I-충돌) | `2/4` (I06·I08) | `3/4` (I05·I06·I08) | `2/4` (I06·I08) |
| I-노이즈 보류 | `4/4` | `0/4` | `4/4` |
| 오답변 (H·I-노이즈) | `0` | `6` (H05·H06·I01~I04) | `0` |
| Hit@3 (34) | `25/34` | `24/34` | `25/34` |
| 정답 (34) | `22/34` | `27/34` | `28/34` |
| 오보류율 (A~D) | `5/24` | `7/24` | `4/24` |
| 답변 입력 토큰 평균 | `403.7` | `599.4` | `744.9` |

범주별 정답:

| 범주 | `Gold` | `Bronze` | `Gold+드릴다운` |
| --- | --- | --- | --- |
| A 일반 | `6/6` | `6/6` | `6/6` |
| B 의역 | `4/6` | `3/6` | `4/6` |
| C 영문·약어 | `3/6` | `2/6` | `3/6` |
| D 숫자·코드 | `5/6` | `6/6` | `6/6` |
| G 세부 수치 | `0/6` | `6/6` | `5/6` |
| I-충돌 | `4/4` | `4/4` | `4/4` |

- **검색 조건은 그대로다**: LLM과 무관한 Hit@3, 노이즈 혼입, `Gold`·`Bronze` 입력 토큰 평균, 1위 벡터 최소·최대(§10.5)가 `gpt-6-sol` 실행과 같다. 정답과 상충의 차이는 답변 모델에서 나왔다.
- **`gpt-6-sol`과 다른 값**: `Gold` 정답 `23 → 22`와 오보류 `4 → 5`(D06을 `insufficient`로 보류, 드릴다운에서 정답), `Gold+드릴다운` 토큰 `729.8 → 744.9`(드릴다운 `14 → 15`회), 상충 `0·0·0 → 2·3·2`.
- **상충 응답**: I-충돌 4문항은 세 조합 모두 승인된 값을 맞혔고, 미승인 값은 덧붙여 말했다. `Gold`와 `Gold+드릴다운`은 네 건 모두 "승인되지 않은" 안이라고 밝혔다. `Bronze`는 I05·I06을 조정안이라고 했지만 I08에서는 두 값의 관계를 확정할 수 없다고 답했다. 지표는 문자열 대조라 이 차이를 구분하지 않는다.
- **보류 원인**: `Gold` 계열의 1차 관문 보류는 C01·C02·C06·H01·H02·I02다. `Gold+드릴다운`의 드릴다운 발동은 `15`회 = `insufficient` `15`건이고, 드릴다운 뒤 보류 9건(B01·G04·H03~H06·I01·I03·I04)은 모두 드릴다운 LLM의 `insufficient`다. 인용 재검증 실패와 구조화 출력 오류는 `0`건이다. B03은 보류하지 않고 다른 값을 답해 틀렸다.
- `Bronze`에서 보류된 A~D 7문항(B01·B03·B04·C01·C02·C03·C06)은 모두 1차 관문을 통과한 뒤 답변 LLM이 `insufficient`로 보류한 것이다.
- `Gold`와 `Gold+드릴다운`은 따로 돌았지만 1차 답변의 `insufficient` 판정이 44문항 모두 같았다.
- 세 조합을 동시에 돌려 CPU를 나눠 썼으므로 지연은 적지 않는다.

### 10.5 보류 마진 (ADR 0007 §7, 재측정)

정답 문항의 1위 벡터 점수 최소 / 무근거 문항(`expected: hold`, 실험 ②에서는 I-노이즈 포함)의 최대:

| 조합 | 정답 최소 | 무근거 최대 |
| --- | --- | --- |
| 0 기준선 | `0.7161` | `0.8069` (H05) |
| 2·3, `Gold`, `Gold+드릴다운` | `0.7190` | `0.8069` (H05) |
| `Bronze` | `0.7461` | `0.8941` (H06) |

두 분포가 겹친다. 정답 최소 `0.719`는 임계값 `0.735`보다 낮아 키워드 관문으로 통과한 문항이고, H03·H04·H05·H06은 1차 관문을 통과한 뒤 답변·드릴다운 LLM이 보류했다. H 오답변은 `0`건이지만 A~D 오보류가 `4`문항(B01·C01·C02·C06)으로 3문항 이상이라, §7 조건대로 **Reranker 검토를 남은 일로 올린다**(이번 Run에서는 넣지 않음).

### 10.6 회귀와 공통 가드 (재측정)

| 가드 | 결과 |
| --- | --- |
| 1. H 오답변 `0` | `0 기준선`·`2 +history`·`3 +drilldown` 모두 `0` **충족** |
| 2. A Hit@3 ≥ 기준선, 정답 하락 ≤ 1 | 세 행 모두 `4/6`·`6/6` **충족** |
| 3. 데모 `eval_search` `hybrid` | Hit@3 `8/8`, Gate `7/8`, Refusal `2/2`, 평균 `43.3 ms` **충족** (M6 기준값과 같음) |
| 4. `pytest` (`USE_MOCK_LLM=true` · `SEARCH_BACKEND=db`) | 종료 코드 `0`, `508 passed` **충족** |

`eval_search`는 다른 임시 SQLite에 `migrate` → `loaddata demo`(65개 객체) → `reindex_wiki`(재색인 5건, 실패 0건) 뒤 돌렸다. 회귀에서 보류된 정답은 M6과 같은 `Q07`(벡터 `0.7292`) 하나다. 첫 실측 때의 가드도 모두 충족이었다(데모 `hybrid` 평균 `68.9 ms`).

### 10.7 쓴 명령 (재측정)

```bash
cd backend
export DB=sqlite SEARCH_BACKEND=sqlite EMBEDDING_BACKEND=local \
  RAG_SCORE_THRESHOLD_KEYWORD=0.73 RAG_SCORE_THRESHOLD_VECTOR=0.735 \
  USE_MOCK_LLM=false LLM_MODEL=gpt-6-sol

# 실험 ①·②
mkdir -p /tmp/m7-task13-eval
SQLITE_PATH=/tmp/m7-task13-eval/wikify.sqlite3 .venv/bin/python manage.py migrate
SQLITE_PATH=/tmp/m7-task13-eval/wikify.sqlite3 .venv/bin/python manage.py loaddata seeds/eval/gold.json   # 540개 객체
SQLITE_PATH=/tmp/m7-task13-eval/wikify.sqlite3 .venv/bin/python manage.py eval_rag --max-llm-calls 300 \
  --out <Run 폴더>/evidence/13-eval_rag-final.json | tee <Run 폴더>/evidence/13-eval_rag-final.stdout.txt

# 회귀 (공통 가드 3)
mkdir -p /tmp/m7-task13-demo
SQLITE_PATH=/tmp/m7-task13-demo/wikify.sqlite3 .venv/bin/python manage.py migrate
SQLITE_PATH=/tmp/m7-task13-demo/wikify.sqlite3 .venv/bin/python manage.py loaddata demo
SQLITE_PATH=/tmp/m7-task13-demo/wikify.sqlite3 .venv/bin/python manage.py reindex_wiki
SQLITE_PATH=/tmp/m7-task13-demo/wikify.sqlite3 .venv/bin/python manage.py eval_search

# 공통 가드 4
mkdir -p /tmp/m7-task13
SQLITE_PATH=/tmp/m7-task13/w.sqlite3 USE_MOCK_LLM=true SEARCH_BACKEND=db .venv/bin/pytest --no-header -rfE
```

첫 실측은 같은 환경 변수로 `/tmp/m7-task10-eval`·`/tmp/m7-task10-demo`에서 `eval_rag`(기본 `--max-llm-calls 400`)·`eval_search`·`pytest -q`를 돌렸다.

실험 ② 재실험(§10.4)은 같은 환경 변수에서 `LLM_MODEL=`(빈 값)로 바꾸고, `gold.json`을 넣은 임시 SQLite를 조합마다 복사해 돌렸다. 저장소의 `eval_rag` `Command`에서 실험 ①을 건너뛰고 조합 하나만 44문항 도는 임시 스크립트를 썼고(커밋하지 않음), 색인·채점·프롬프트 코드는 그대로다. 저장소 명령으로는 `LLM_MODEL= … manage.py eval_rag --max-llm-calls 300`이 같은 세 조합을 실험 ①과 함께 돌지만, 이 형태로는 돌려 보지 않았다.

단계 2를 지운 지금 코드의 `eval_rag`는 실험 ①을 `0 기준선` → `3 +drilldown` 두 단계로 A~D·G·H 36문항에 돌고(`Gold`는 `0 기준선` 행을 다시 씀), 위 수치를 낸 `87b45fc`의 3단계 실행을 그대로 다시 하지 않는다.

### 10.8 판정 요약

판정 근거와 §5·§6 조건별 대조는 [ADR 0007](adr/0007-rag-query-optimization-and-drilldown.md) §9에 있다. 단계 1 `+aliases/적응형 RRF`는 첫 실측으로 **기각**(B·C·D Hit@3 `+1`, 오보류 변화 `0`)이고, `별칭만`·`가중치만`도 각각 기각이다. 그 코드는 Task 12에서 지웠다. 재측정으로 단계 2 `+history Rewrite`는 **기각**(E Hit@3 `2/6 → 4/6`, `+2` < `+3`), 단계 3 `+2단 드릴다운`은 **채택**(G 정답 `0/6 → 5/6`, H 오답변 `0`, 인용 재검증 실패 `0`)이다. 실험 ②는 `claude-haiku-5-5` 재실험에서 §6 조건 1·3·4가 참이지만 조건 2(`Gold` 상충 `0/4`)가 `2/4`로 거짓이라, 사전 규칙대로 **"`Gold` 우위 미증명"**으로 적는다. 실험 ②는 제품 경로를 바꾸지 않는 대조 실험이라 코드는 그대로다. 단계 2는 커밋 `87b45fc`의 코드로 쟀고 그 뒤 코드에서 지웠다(Task 14).

### 10.9 한계

- **기각된 단계 2를 켠 채로 잰 단계 3 행**: `3 +drilldown` 행은 기각된 재작성이 켜진 설정이다. G·H 조건과 공통 가드에 쓴 문항(A~D·G·H)에서는 재작성 호출이 `0`회라 영향이 없지만, 행 전체 집계(Hit@3 `31/42`, 정답 `36/42`, 지연·토큰)와 E·F 행에는 재작성 효과가 섞여 있다.
- **조합당 1회 실행**: LLM 출력은 실행마다 달라진다. 단계 2의 E Hit@3는 첫 실측(단계 1을 켠 채) `+3`, 재측정 `+2`(같은 설정의 두 행 모두 `4/6`)로 기준 경계에 걸쳐 있다. 판정은 실측 전에 정한 재측정 `2 +history` 행으로 했다.
- **실험마다 다른 답변 모델**: 실험 ①은 `gpt-6-sol`, 실험 ②는 `claude-haiku-5-5`로 쟀으므로 두 실험의 정답·보류·토큰을 직접 비교하지 않는다. 위키(`gold.json`)는 `gpt-6-sol`이 써서, 위키 생성까지 `claude-haiku-5-5`로 했을 때의 결과는 아니다. 임베딩도 로컬 Qwen3라 앱 기본값인 API 임베딩의 결과가 아니다.
- **표본 안 설계**: 문항은 기능이 겨냥한 약점을 드러내도록 만든 것이라, 수치는 "그 기능이 겨냥한 질문에서 동작하는가"를 보여 줄 뿐 실제 사용자 질문 분포에서의 개선 폭이 아니다.
- **`Gold`에 자동 반영된 충돌**: 충돌 원문이 `Proposal` 없이 위키에 들어가 미승인 값이 gold 섹션에 "미승인 조정안" 문장으로 있다. 그래서 `Gold`도 `2/4`에서 미승인 값을 "승인되지 않은" 안이라고 밝히며 함께 답했다. 충돌이 `Proposal`로 격리됐다면 위키 섹션에 없었을 값이다.
- **미검증**: Windows·Linux에서의 재현, 실험 ①의 다른 LLM 모델, 실험 ②의 `gpt-6-luna`, `ES` 검색 백엔드에서의 같은 실험.

## 11. M8 선택 수집과 데스크톱 UX

[ADR 0008](adr/0008-local-settings-and-ax-ux.md)의 사전 기준 커밋은 `7f916b7`이다. 아래 측정은 Apple Silicon macOS, Python 3.14.8, Django 5.2.20에서 격리된 SQLite DB로 진행했다.

### 11.1 전체 재귀와 선택 수집

로컬 HTTP 서버에 깊이 0~3의 합성 Notion 트리 20개를 두었다. 번호 1~20에서 2의 부모는 1, 3 이상은 번호를 3으로 나눈 몫이다. 각 페이지에 문단 1개와 파일 이미지 1개를 넣었다. 동일한 루트에서 전체 재귀와 BFS 앞 10개 선택을 5회씩 교차 실행했다. 매번 새 DB와 미디어 폴더로 시작해 같은 입력을 즉시 재수집했다. Notion API 주소와 이미지 전송만 로컬 테스트 서버로 대체했다. 실제 수집 서비스, HTTP 응답 처리, 이미지 저장, DB, Job 완료까지 측정했다. 요청은 이미지 포함이며 시간은 각 열의 중앙값(ms)이다.

| 상태 | 방식 | HTTP | 이미지 | 불필요 문서 보유 | 선조회 | 수집 | 합계 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 신규 | 전체 | 60 | 20 | 10 | 0 | 312 | 312 |
| 신규 | 선택 | 48 | 10 | 0 | 23 | 147 | 169 |
| 미변경 | 전체 | 32 | 6 | 10 | 0 | 173 | 173 |
| 미변경 | 선택 | 40 | 6 | 0 | 23 | 111 | 133 |

신규 선택에서 이미지 50% 감소, 불필요 유입 0건. 미변경 시 전체와 선택 모두 기존 안전 조건에 따라 하위 목록을 가진 부모 6개를 재조회했다. 선택 시 선조회 비용으로 HTTP가 8건 늘었다. 두 방식 모두 증분에서 새로 유입된 원문은 없다. 각 열의 중앙값을 별도로 구해 구간 합과 전체 중앙값은 다를 수 있다. 실제 Notion의 지연·속도 제한은 미확인이다.

### 11.2 스키마 추천

공개 `backend/seeds/demo.json` 원문 2개와 계층 경로를 사용했다. macOS 27.3의 Apple FoundationModels(`com.apple.fm.language.instruct_3b.fm_api_generic`)에서 매회 새 세션으로 전체 본문과 첫 일반 문단(최대 500자)을 5쌍 교차 실행했다. 입력 토큰은 응답을 제외한 지시문·자료·출력 스키마를 모델의 tokenCount로 세고, 지연은 구조화 요청 직전부터 반환까지 첫 회 적재를 포함했다. 유료 호출은 없었다.

초기 문구에서는 두 방식 모두 입력 경로를 그대로 복제했다(10/10). 경로를 위치 문자열로 보내고 상위 주제와 짧은 개념명을 요구하도록 수정했다. 제한 입력끼리 비교한 복제는 5/5 → 0/5였다. 다음은 수정 후 동일 문구·출력 스키마로 문단 범위만 바꾼 결과다(커밋 `845531b`).

| 입력 | 토큰 | 5회 지연(ms) | 중앙값(ms) | 유효 | 경로 복제 |
| --- | ---: | --- | ---: | ---: | ---: |
| 전체 | 1,101 | 5,989 · 4,089 · 4,061 · 3,783 · 4,115 | 4,089 | 5/5 | 0/5 |
| 제목·첫 문단·경로 | 442 | 1,790 · 1,823 · 1,759 · 1,902 · 1,928 | 1,823 | 5/5 | 0/5 |

입력 토큰 59.9%, 지연 중앙값 55.4% 감소다. 각 추천은 1회 호출했다. 두 문서를 같은 대분류로 묶은 횟수는 전체 4/5, 제한 입력 2/5로 줄었다. 하이브리드 검색은 전체 4/5, 제한 입력 0/5에서 등장했다. 출력 JSON 길이 중앙값도 128 → 69자여서 지연 차이 전체를 입력 축소 효과로 볼 수 없다. BM25와 RAG가 10회 모두 포함됐지만 제목에도 있는 단어라 분류 품질의 독립적인 증거는 아니다. 앱에서 사용하는 외부 공급자별 지연과 과금 토큰은 미측정이다.

구조화 호출을 대체한 테스트에서 첫 문단만 전달되고 호출 1회, max_retries=0임을 확인했다. 추천 초안은 Dreaming이 최근 사용한 확정 스키마에 영향을 주지 않는다. Chrome과 실제 Django의 연결 시험에서는 Notion 응답과 LLM을 모의 처리했다. 루트와 자식 2개 중 루트를 해제해 2건을 가져오고 날짜형 확인 → 주제형 추천 → 경로 수정 → 확정 → 컴파일 2건을 확인했다.

### 11.3 워밍업과 단축키

Python sidecar 진입점의 runserver --noreload, SQLite demo 5페이지, Qwen3 ONNX INT8 CPU를 사용했다. 프로세스별로 셸 종료 감시만 끄고 health를 20ms 간격으로 조회했다. 첫 성공 응답 직후와 3초 대기 후 같은 프로세스에서 search_wiki('하이브리드 검색')를 한 번 실행했다. 아래는 다른 빌드·화면 시험을 멈춘 독립 실행 결과다. 각 방식 20회, 조건별 10회씩 순서를 교차했다. p95는 정렬 후 ceil(0.95 × n)번째다.

| 구간 | 미워밍업 중앙값 / p95 (ms) | 첫 응답 후 워밍업 중앙값 / p95 (ms) |
| --- | ---: | ---: |
| 기동 → health | 1,592.6 / 1,720.8 | 1,594.1 / 1,663.5 |
| 즉시 첫 검색 | 768.1 / 1,182.9 | 768.9 / 833.2 |
| 3초 후 첫 검색 | 836.8 / 939.6 | 47.2 / 52.4 |
| 첫 검색 두 조건 합계 분포 | 810.9 / 939.6 | 387.0 / 785.5 |

첫 검색 중앙값은 혼합 조건에서 52.3% 감소했다. 즉시 검색에는 중앙값 개선이 없다. 3초 시점 프로세스 RSS 중앙값은 약 210 → 995 MiB로 모델 적재 비용이 앞당겨졌다. 전체 앱의 장기 유휴 RAM과 패키징된 앱 기동 시간은 미확인이다.

초기 Django 준비 직후 워밍업은 기동 p95가 1,714 → 3,262ms로 악화돼 기각했다. 첫 응답 후 실행으로 바꾼 탐색 측정은 2,043ms였다. 빌드·다른 테스트가 진행된 교차 측정에서도 1,700 → 2,287ms로 기준을 넘었다. 따라서 유휴 상태에서만 기준 통과로 판정한다.

macOS Chrome에서 데모 위키를 열고 합성 Mod+K keydown부터 검색 입력 포커스를 확인한 다음 requestAnimationFrame까지 100회 측정했다. 중앙 부근 16.1ms, p95 19.1ms, 최대 20.5ms였다. 전체 텍스트 검색 결과 반환 시간이나 실제 Tauri 렌더링 시간은 포함하지 않는다. IME 조합 중 검색 가로채기 0건. Win32, Linux x86_64, MacIntel을 모의한 Chrome에서 변경·복원·설정·편집·입력 및 CodeMirror 보호를 확인했다. 이전 Vite 서버가 수정 전 close 핸들러를 보내 재열기 검사에 실패했고 최종 코드로 서버를 새로 시작해 세 매핑과 macOS 추가 3회가 통과했다.

### 11.4 회귀와 파일 검증

- 코드 기준 `8487d07`. ruff check는 All checks passed!, format --check는 148 files already formatted, USE_MOCK_LLM=true SEARCH_BACKEND=db pytest -q -o addopts=''는 528 passed in 11.38s, makemigrations --check --dry-run은 No changes detected.
- npm run lint와 npm run build 성공. Vite의 500 kB 초과 청크 경고가 남는다. cargo fmt --check, cargo check 성공, cargo test 7 passed. 설정 diff와 복원 파일에 키가 포함되지 않는지 검증했다. 사용자 OS Keychain의 실제 이전·삭제는 미실행이다.
- SQLite+Qwen3 eval_search hybrid Hit@3 8/8, Gate 7/8, Refusal 2/2, 평균 43.0ms. reindex_wiki는 재색인 5건, 실패 0건. API 중복 요청은 같은 작업을 반환했다.
- PyInstaller로 만든 macOS sidecar의 export_wiki를 실행했다. demo 단일 문서 인용 6개, Vault 5문서와 index.md, 인용 33개, 내부 링크 13개 모두 대상 존재, unzip -t 오류 0건. 잘못된 인용을 넣었을 때 기존 파일이 유지됐다.
- 1240×840 Chrome에서 온보딩·원문·위키와 질문 패널·제안 검수 빈 상태의 라이트/다크 및 다크 편집기를 확인했다. 합성 pending 응답으로 실제 제안 검수 화면에서 문장 교체와 Compaction Diff도 확인했다. 삭제·추가 접두 기호를 본문 색으로 바꾼 뒤 대비는 라이트 3.90/3.97 → 10.67/10.88, 다크 6.66/6.00 → 11.20/10.09였다. 가로 오버플로는 두 테마 모두 0px였다. 물리 키보드 IME, Windows·Linux 실기기, Tauri 네이티브 파일 대화상자는 미확인이다. 브라우저의 데스크톱 설정 시험에는 모의 IPC를 썼다.

내보내기 안전 검사 19건을 통과했다. 이전 구현에서는 Unix·Windows·UNC 경로와 서명 링크 등 합성 사례 17건이 차단되지 않았다. 이스케이프 전 원문을 검사하도록 수정했다. 보수적인 경로 검사로 본문에 적힌 `/api/jobs/1/` 같은 루트 상대 경로도 내보내기가 거절될 수 있다.

### 11.5 기본 섹션 복원과 독립 리뷰

Gemini 4 Neon medium의 첫 리뷰에서 기본 섹션 복원 버튼의 오류 1건이 확인됐다. Vue 템플릿에서 이미 풀린 ref에 다시 접근해 TypeError가 발생했다. `8487d07`에서 해당 핸들러 한 줄을 수정했다. Chrome에서 모의 IPC로 다크 테마와 합성 키를 입력한 뒤 복원하면 테마가 system으로 돌아가고 키 입력란이 비워졌다. 모델·임베딩·폴더·단축키는 유지됐다. 저장 요청의 llm_api_key는 빈 문자열이고 clear_key는 false였다. 재열기 시 저장된 키 표시를 확인했다. 재검토에서 프로덕션 번들과 실행 결과를 대조해 PASS, 차단 지적 0건을 받았다. 실제 키체인 데이터는 사용하지 않았다.

### 11.6 임베딩 전환 후 재색인

재색인 API 추가 검증 — 별도 demo DB에서 embedding_model=null인 색인을 준비하고 local Qwen3로 전환한 뒤 POST /api/wiki/reindex/를 호출했다. Job은 3.03초 만에 succeeded, reindexed=5, failed=[]였다. SQLite meta의 모델은 qwen3-embedding-0.6b-onnx-int8로 바뀌었고 5페이지의 14개 섹션 모두 768차원 설정의 임베딩이 있었다. 이 색인으로 eval_search를 재실행한 hybrid 결과는 Hit@3 8/8, Gate 7/8, Refusal 2/2, 평균 55.3ms다.

## 12. M9 Dreaming 고도화: 원문 변경 추적 · 문장 단위 편집 보존 (2026-12-21 KST)

브랜치 `feat/T33-dreaming-patch-and-source-track`, 코드 기준 `54d1a7d`. §5.2의 "직접 편집 문서 Proposal"(`add`도 `user_edited` 제안 4건)은 M9 전 동작이다. M9부터 `add`는 직접 편집 문서에도 자동 반영되고, 사용자가 고친 문장을 겨눈 교체·삭제만 `user_edited` 제안이 된다(SPEC §4.2-3).

### 12.1 자동 검증

- `ruff check .`는 All checks passed!, `ruff format --check .`는 150 files already formatted, `USE_MOCK_LLM=true SEARCH_BACKEND=db pytest -q -o addopts=''`(`DB=sqlite`)는 569 passed in 12.70s, `makemigrations --check --dry-run`은 No changes detected다. 새 DB 테이블·마이그레이션·패키지는 없다(`difflib`은 표준 라이브러리).
- `npm run lint` 오류 0건, `npm run build` 성공(기존 500 kB 초과 청크 경고는 남음).

### 12.2 회귀 테스트 (모의 LLM)

| 완료 기준 | 테스트 | 확인한 것 |
| --- | --- | --- |
| v1→v2 문단 수정·삭제 시 인용 위키 누락 0건 | `test_source_v2_edit_and_delete_reach_every_citing_page` | 검색이 빈 결과여도 v1을 인용 중인 `rag`·`chunking`·`embedding`이 모두 후보. 인용 문단이 바뀐 `chunking`·`embedding`만 재구성 제안 2건, 제안 인용은 모두 v2 청크, 고친 문단은 `chunking`에만 들어가고 지운 문단은 어디에도 없음 |
| 문단 삭제만 있는 v2 | `test_source_v2_that_only_deletes_a_paragraph_still_proposes_recompaction` | 새 문단이 없어 Dreaming LLM 0회, `embedding` 재구성 제안 1건 |
| 처리 전 v2를 다듬기가 소비하지 않음 | `test_compaction_before_dreaming_does_not_consume_the_unprocessed_v2` | Dreaming 전 다듬기 제안은 v1 청크만 인용, 수락 뒤에도 v2가 Dreaming 대상 |
| `user_edited` 문장 보존 + 같은 문서 `add` 자동 반영 | `test_user_edited_page_auto_applies_add_and_routes_patches_by_sentence` | 직접 편집 문서에 `add` 자동 반영(v3), 고친 문장·출처 그대로, 교체·삭제는 고친 문장이면 `user_edited`, 아니면 `conflict`·`delete` |
| 누적 Compaction E2E | `test_user_edited_page_gets_add_then_compaction_that_keeps_edits_e2e` | 직접 편집 → Dreaming `add` → 임계값 재구성 제안 → API 수락까지 고친 문장·표시·출처 유지 |
| 보존 코드 검증 | `test_compaction_dropping_user_edited_sentence_is_repaired_once_then_rejected` | 고친 문장을 뺀 결과는 1회 수리, 재실패 시 제안 0건 |
| 고친 문단·링크 표기 | `test_user_edit_citing_an_edited_paragraph_stays_protected`, `test_user_edited_sentences_keep_flag_when_links_differ` | 인용 구간이 고친 판에 남으면 보존, 재구성이 제목에 `[[slug|제목]]`을 넣거나 문장이 링크로 끝나도 표시 유지 |
| 출처 무결성 우선 | `test_user_edit_citing_a_deleted_paragraph_is_left_to_review` | 지운 문단을 인용한 사용자 문장은 보존 대상에서 빠지고 Diff로 넘어감 |

`54d1a7d`의 회귀 테스트 3건(처리 전 v2, 고친 문단, 링크 표기)은 직전 커밋 코드에서 실패하고 수정 뒤 통과하는 것을 확인했다.

### 12.3 실키 E2E (`USE_MOCK_LLM=false`, `gpt-6-sol`)

임시 SQLite에 demo 시드를 넣고 검색 결과는 고정해 LLM 동작만 봤다. LLM 호출은 모두 5회였고 수리 재프롬프트는 없었다.

- **A. 직접 편집 + `add` + 누적 Compaction** (`WIKI_COMPACTION_VERSION_THRESHOLD=2`): `hybrid-search` s3을 직접 고친 뒤(v2) 원문 03으로 Dreaming을 돌렸다. `add` 4문장이 자동 반영돼 v3(문장 7 → 11)이 됐고, 고친 문장은 `user_edited=true`로 남았다. 이어 생긴 Compaction 제안(기준 v3, 문장 12)에 고친 문장이 글자 그대로, `user_edited=true`로 들어 있었다. 호출은 Dreaming 1회(7.0 s)와 Compaction 1회(16.2 s)였다.
- **B. 원문 v2 (7번 문단 `500토큰` → `300토큰`, 5번 문단 삭제)**: 검색이 빈 결과인 상태에서 `chunking`·`embedding` 재구성 제안이 생겼고, 두 제안의 인용은 모두 v2 청크였다. `chunking` 제안 본문에는 `300토큰`만 있고 `500토큰`은 없었다. Dreaming LLM은 `chunking`에 `conflict`(교체) 제안도 1건 냈다. 같은 변경을 다룬 제안이 두 건이 된 것이다. 한쪽을 수락하면 다른 쪽은 기준 버전이 달라 `409`가 된다. 호출은 Dreaming 1회와 Compaction 2회였다.

### 12.4 독립 리뷰

리뷰 3명(Dreaming·Compaction·불변식/문서 대조)이 차이를 읽었고, 지적마다 검증자 1명이 반박을 시도했다. 확인된 중요 결함 3건은 `54d1a7d`에서 고쳤다. 처리 전 v2로 인용을 옮기면 수락한 인용이 그 버전을 처리됨으로 만들어 Dreaming이 영영 건너뛰었다. 고친 문단을 인용한 사용자 문장이 보존에서 빠졌다. 링크 삽입으로 `user_edited` 표시가 사라졌다. 짧은 문단 유사도 오판, 모의 LLM의 `]]` 뒤 마커, 용어집 문구도 같이 고쳤다.

### 12.5 남은 한계와 미확인

- 원문 변경 재구성이 실패하면 경고 로그만 남고 Dreaming 요약에는 실패 문서가 없다. 해당 문서에서 다듬기를 다시 실행하면 같은 규칙으로 다시 만든다(SPEC §4.2-6).
- 기존 동작: Dreaming이 자동으로 만드는 재구성(누적 임계값 · M9 원문 변경)은 그 문서가 이미 인용한 `local_file` 청크를 다시 LLM에 보낸다. 컴파일하지 않은 새 `local_file` 버전은 보내지 않는다. ADR 0004의 "명시적 컴파일로만 전송"과 어긋나는 부분이라 별도 결정이 필요하다.
- 원문 변경 추적은 Dreaming이 고른 원문에서만 돈다. 그래서 `local_file` 원문과, Dreaming 전에 명시적 컴파일이 먼저 인용한 v2(이미 처리됨)는 이전 버전을 인용 중인 다른 문서에 재구성 제안을 만들지 않는다.
- 이전 버전을 인용 중인 문서는 개수 제한 없이 후보가 되므로, 많이 인용된 원문의 v2는 후보 수만큼(후보당 최대 2,000자) Dreaming 입력이 커진다. 비용은 재지 않았다.
- 미확인: PostgreSQL(`DB=postgres`), 실패한 원문과 같은 실행에서 도는 자동 재구성 경로(코드로만 확인), 실키 제안의 수락 단계, 실제 Notion 재수집으로 생긴 v2, ES·SQLite 검색 색인과 함께 돈 실제 후보 검색, 데스크톱 번들, 제안 검수 화면의 바뀐 문구 육안 확인, 여러 문서에서 실제 LLM이 보존 검증에 실패하는 비율.

### 12.6 M9.5 후속 보완 (`feat/T40-m9-dreaming-hardening`)

PR #80 병합 뒤 남은 보완 과제(컴파일한 로컬 `.md` 변경 감지·URL 자동 재수집, 미인용 사용자 메모·커스텀 소제목 보존, v2 재구성 부분 실패 자동 재시도, 중복 제안 정리, 후보 상한)를 추가 테이블·마이그레이션·패키지 없이 반영했다.

| 보완 항목 | 테스트 | 확인한 것 |
| --- | --- | --- |
| 컴파일한 로컬 `.md` Dreaming 감지·리매핑 | `test_uncompiled_or_archived_local_document_is_not_sent_by_dreaming`, `test_compiled_local_document_v2_is_dreamed_and_remapped_in_compaction`, `test_run_dreaming_rescans_only_compiled_local_files` | 컴파일한 문서의 파일만 재스캔 → v2 선택 → Compaction v2 청크 리매핑, 미컴파일·숨긴 원문 제외 |
| URL 원문 자동 재수집 | `test_refresh_tracked_sources_updates_changed_url_and_isolates_errors` | 변경 URL만 v2 생성, 실패 URL은 경고 후 격리 |
| 미인용 메모·커스텀 소제목 보존 | `test_uncited_user_memo_and_custom_heading_survive_repeated_compaction` | `[99]` 포함 메모·커스텀 소제목이 1·2차 Compaction 및 수락 뒤에도 유지, `sentences`·`citations` 미오염 |
| 부분 실패 자동 복구 | `test_partial_recompaction_failure_retries_only_failed_page` | 1차에서 실패한 문서만 다음 Dreaming에서 자동 재시도 |
| 중복 제안 정리·후보 상한 | `test_recompaction_supersedes_duplicate_patch_proposal_for_same_v2`, `test_dreaming_candidates_capped_at_max_limit` | 동일 v2 `conflict` 제안 `rejected` 처리, 후보 최대 8건 제한 |

### 12.7 출처 마커 `[^n]` 전환 (`fix/T41-footnote-citation-markers`)

출처 마커를 `[n]`에서 `[^n]`으로 바꿔 사용자가 본문에 적은 `[1]`이 인용 문장을 가로채지 않게 했다. 회귀 테스트는 모의 LLM으로 돌렸고, 실키는 아래 '실키 E2E'에서 v0.1.7 데스크톱 번들로 한 번 돌렸다. §5(`gpt-6-sol`·`gpt-6-luna`)와 §12.3(`gpt-6-sol`)의 실키 결과는 이전 `[n]` 프롬프트 기준이라 아래 수치와 그대로 비교할 수 없다. 이전 표기로 저장된 문서는 변환하지 않는다. v0.1.7까지 설정의 "전체 초기화"는 설정값만 되돌리고 위키 문서는 지우지 않았으므로(`DesktopSettings.vue` `resetAll`, 데이터 초기화 API 없음), 이전 표기 문서를 없애려면 앱을 끄고 데이터 폴더의 `wikify.sqlite3`·`search.sqlite3`와 `-wal`·`-shm` 파일을 지운 뒤 다시 컴파일해야 했다. 이 삭제는 §12.8에서 "전체 초기화"가 맡도록 바꿨다. 이 절차는 아래 실행을 마친 같은 설치에서 해 봤고, 다시 켜자 마이그레이션 28건이 적용된 빈 DB(문서 0 · 원문 0 · 기본 스키마 3)로 시작했다.

| 확인 항목 | 테스트 | 확인한 것 |
| --- | --- | --- |
| 사용자가 적은 `[1]`은 글자 | `test_typed_bracket_numbers_never_take_over_a_cited_sentence`, `test_non_marker_brackets_are_ignored` | 실제 문장보다 위에 적어도 `s1` 본문·출처·`user_edited` 불변 |
| 다시 붙인 메모와 번호 재부여 | `test_reattached_memo_with_bracket_number_leaves_renumbered_sentences_intact` | 메모의 `[2]`가 앞에 와도 새 `s2` 문장 유지 |
| `[n]`이 든 사용자 수정 문장 보존 | `test_user_edited_sentence_with_literal_bracket_number_survives_compaction` | Compaction 제안에 글자 그대로 남고 `user_edited=true` 유지 |

#### 실키 E2E (v0.1.7 데스크톱 번들, `gpt-6-luna`, 2026-12-22 KST)

CD 릴리스 `v0.1.7`(`9386bbb`)의 `Wikify_0.1.7_aarch64.dmg`를 SHA-256 대조 후 macOS(arm64)에 설치하고, DB가 없는 상태에서 시작했다. GMS 키에 설정의 "LLM 모델" 칸을 `gpt-6-luna`로 지정했고 임베딩은 API(`gemini-embedding-2`)다. 실제 앱 창을 조작했고(폴더 선택·내보내기의 시스템 대화상자 포함), 판정은 앱 DB를 읽기 전용으로 조회한 값과 `sidecar.log`로 했다. 입력은 로컬 Markdown 2건(1건만 컴파일)과 텍스트 원문 4건(보강·새 주제·충돌·무관)이다. LLM 호출은 12회로 모두 GMS의 OpenAI 경로였고, API 응답 4xx·5xx는 0건이다. 한 번만 돌렸다.

| 단계 | LLM 실행 | 1차 검증 통과 | 수리 후 통과 | 최종 실패 | 소요 |
| --- | --- | --- | --- | --- | --- |
| Compile | 1 | 1 | 0 | 0 | 16.5 s |
| Dreaming | 5 | 5 | 0 | 0 | 3~29 s (같은 실행의 Compaction 포함) |
| Compaction (자동 2 · 수동 2) | 4 | 3 | 1 | 0 | 수동 18~27 s |

수리 1건은 수동 문서 다듬기의 `reasons={'quote_mismatch': 1}`이고 재프롬프트 한 번으로 통과했다. `no_markers`·`uncited_line`·`marker_mismatch`는 한 번도 없었다. 저장된 12개 버전(문서 2개) 모두 본문 `[^n]`과 `sentences_json`의 `s{n}`이 1:1이고 `[^n]:` 각주 정의 줄은 없다.

- **컴파일**: `document-chunking` 1건이 `first_pass=1 repaired=0 failed=0`으로 만들어졌다. 본문은 `[^1]`~`[^6]`이고, 읽기 화면에서 `[1]`~`[6]` 버튼으로 보이며 누르면 수집 당시 원문이 열린다. 인라인 코드 `` `overlap = chunks[1][:50]` ``의 `[1]`은 코드 글자로 남았다.
- **직접 편집**: 첫 문장 위에 `[1]번: …` 메모, 소제목 아래 `메모: 위 [2]번 …`, 문장 안에 글자 `[3]번`, 끝에 `## 개인 체크리스트` 소제목과 목록을 각각 저장했다(v2~v5). 네 번 모두 기존 문장의 본문·출처가 그대로였고, 글자 `[3]`을 넣은 문장만 `user_edited=true`가 됐다. 화면에서 메모의 `[1]`·`[2]`·`[3]`은 글자, 출처 버튼은 6개 그대로였다.
- **Dreaming 보강·새 주제**: 보강 원문은 `[^7]`·`[^8]` 두 문장을 자동 추가했고(v6), 같은 실행에서 누적 임계값(5개 버전)으로 Compaction 제안이 생겼다. 새 주제 원문은 `hybrid-search-rrf` 문서를 만들었다(`[^1]`~`[^7]`). 추가된 문장 안에 `^` 없는 `[n]`이 섞인 경우는 없었다.
- **Dreaming 충돌·무관**: 충돌 원문은 `500토큰` 문장을 `200토큰`으로 바꾸는 `conflict` 제안 1건으로 격리됐고, 충돌하지 않는 네 문장만 자동 추가됐다(v8). 제안을 수락하자 그 문장과 출처만 바뀌었고(v9) 바로 아래 `[1]번:` 메모는 그대로였다. 무관 원문은 원문 1건을 읽고 문서·제안을 만들지 않았다.
- **로컬 파일 추적**: 컴파일한 `01-chunking-notes.md`의 `500토큰`을 `300토큰`으로 고치자 원문이 v2가 되고 재구성 제안이 생겼다. 같은 원문 버전에서 나온 문장 단위 `conflict` 제안 2건은 재구성 제안으로 대체돼 거절 처리됐다. 가져오기만 하고 컴파일하지 않은 `02-not-compiled.md`는 고쳐도 v1 그대로였다. 재구성 제안을 거절한 뒤 Dreaming을 다시 돌려도 제안이 다시 생기지 않았다.
- **문서 다듬기**: 자동 1건과 수동 1건을 수락했다(v7, v11). 두 번 모두 메모 두 줄과 사용자 소제목·목록이 남았고, 글자 `[3]`이 든 사용자 수정 문장은 글자 그대로 `user_edited=true`였다. 번호가 다시 매겨진 뒤에도 문장마다 원래 근거 청크를 가리켰다(v11은 11문장 모두 대조). 수락 뒤 한 번 더 다듬은 제안에도 메모·소제목이 한 번씩만 들어 있었다. v11에는 `[^6]` 문장 아래 코드 블록이 생겼고 `chunks[1]`은 코드로 보였다.
- **챗봇·내보내기**: `권장 청크 크기는?`에 3.3 s 만에 근거 답변과 인용 1건(`문서 청킹 / 개요`)이 나왔고, `개요`에 있는 `[1]번:` 메모 때문에 인용이 더 붙지 않았다. `.md` 내보내기는 본문 `[^n]`과 출처 목록 `### [^n] …`의 번호가 1~11로 짝이 맞았고, `.zip`에는 문서 2건과 `index.md`가 들어 있었다.

확인하지 못한 것과 관찰:

- 모델이 원문의 표, 링크가 든 문장, `참고문헌 [1]번 실험` 문장을 본문에 옮기지 않았다. 그래서 표 데이터 행의 출처 버튼, 링크 URL을 인용문으로 쓰는 검증, 원문에서 온 글자 `[1]`의 처리는 실키로 확인하지 못했다.
- URL 원문 재수집, Windows·Linux 번들, `gpt-6-luna` 외 모델, 반복 실행에 따른 통과율 분포는 확인하지 않았다. 표본은 문서 2건, 1회 실행이다.
- GMS 키에서 "LLM 모델" 칸을 비우면 기본값은 `claude-haiku-5-5`다(`backend/wiki/credentials.py` `DEFAULT_CHAT_MODELS`). 이번 실행은 칸에 `gpt-6-luna`를 적었다.
- 원문이 바뀌면 재구성 제안을 수락하기 전까지 옛 버전을 인용한 문장과 새 버전에서 추가된 문장이 한 문서에 함께 남는다(v10에 `500토큰은 84%`와 `300토큰은 84%`가 같이 있었다).
- 컴파일 결과의 `## 관련 개념` 소제목은 내용 없이 비어 있었다.

### 12.8 전체 초기화의 앱 데이터 삭제 (`feat/T41-reset-wipes-app-data`)

설정의 "전체 초기화"가 설정값만 되돌리던 것을, 저장할 때 앱이 만든 데이터도 함께 지우도록 바꿨다. 셸이 sidecar를 멈추고 앱 데이터 폴더의 `wikify.sqlite3`·`search.sqlite3`(`-wal`·`-shm` 포함)와 `media/`를 지우면 첫 화면을 새로 읽으면서 빈 DB로 엔진이 다시 켜지고 첫 실행 안내가 다시 뜬다. 사용자가 고른 로컬 폴더의 `.md` 파일, 내려받은 임베딩 모델(`models/`), `settings.json`은 지우지 않는다. 백엔드 API와 DB 스키마는 바꾸지 않았다.

삭제 전 확인은 창을 따로 띄우지 않고 설정 창 안의 안내 문구와 "모두 삭제하고 저장" 단추로 한다. 기존의 키 삭제 확인(`window.confirm`)은 번들에서 응답을 기다리지 않았을 것으로 보여 함께 없앴다. dialog 플러그인의 초기화 스크립트(`init-iife.js`)가 `window.confirm`을 비동기 함수로 바꾸는데, 당시 `src-tauri/capabilities`에는 `dialog` 권한이 없었다. 이는 소스에서 읽은 것이다. 편집 취소가 묻지 않고 초안을 버리는 것은 `v0.1.8` 번들에서 재현했고, #94가 권한을 넣고 응답을 기다리게 고친 뒤 `v0.1.13`에서 창이 뜨는 것을 확인했다(§13).

| 확인 항목 | 방법 | 결과 |
| --- | --- | --- |
| 지우는 범위 | `cargo test`의 `reset_data_removes_only_app_stores` | DB·색인·WAL 파일과 `media/`만 사라지고 `models/`·`settings.json`·폴더 안의 `.md`는 남음. 이미 빈 폴더에서 다시 불러도 실패하지 않음 |
| 셸 단위 테스트 | `cd src-tauri && cargo test` (빈 `binaries/wikify-backend` 자리 표시 폴더로 빌드) | 8 passed |
| 설정 IPC | 같은 실행의 `settings_ipc_keeps_secrets_out_of_json` | `reset_data` 필드를 받아도 `settings.json`에 키가 들어가지 않음 |
| 프론트엔드 | `npm run lint`, `npx prettier --check src`, `npm run build` | 모두 통과 |

#### 실제 번들 확인 (v0.1.8 데스크톱 번들, macOS arm64, 2026-12-22 KST)

릴리스 `v0.1.8`(`f829c6a`)의 `Wikify_0.1.8_aarch64.dmg`를 체크섬 확인 뒤 설치해 실제 앱 창을 조작했다. 임시 폴더의 `.md` 1건을 가져와 `gpt-6-luna`로 컴파일하고(1차 통과), 앱 데이터 폴더의 `media/notion_images/`에 확인용 파일 1개를 넣은 상태에서 시작했다.

| 단계 | 확인한 것 |
| --- | --- |
| 초기화 전 | 원문 1 · 청크 2 · 위키 문서 1 · 버전 1 · 출처 5 · 작업 2, `settings.json`에 모델과 로컬 폴더 |
| "전체 초기화"만 누름 | 설정 창에 `저장하면 수집한 원문과 위키 문서를 모두 삭제합니다. 로컬 폴더의 .md 파일은 지우지 않습니다.`가 뜨고 저장 단추가 `모두 삭제하고 저장`으로 바뀜 |
| "닫기"로 취소 | 행 수·`settings.json`·`media/` 그대로, 엔진 계속 동작, 위키 문서가 열림. 설정을 다시 열면 단추가 `저장`으로 돌아옴 |
| "모두 삭제하고 저장" (키 유지) | 부트 화면을 거쳐 5초 뒤 엔진이 응답했고 첫 실행 안내 화면으로 이동. 새 `wikify.sqlite3`에 마이그레이션 28건, 원문·청크·문서·버전·출처·제안·작업·챗 기록 0건, 기본 스키마 3건 |
| 지워진 것 | 이전 `wikify.sqlite3`, `search.sqlite3`, `media/` |
| 남은 것 | 임시 폴더의 `.md`(SHA-256 동일), `models/`, Keychain 항목. `settings.json`은 `{}`(기본값) |

확인하지 못한 것:

- "저장된 키 유지"를 끄고 Keychain 키까지 지우는 경로는 실행하지 않았다(`v0.1.13`에서 확인, §13).
- 로컬 임베딩(`EMBEDDING_BACKEND=local`)을 쓰는 상태에서의 초기화와 Linux 번들은 확인하지 않았다.
- Windows에서 sidecar를 멈춘 직후 DB 파일 삭제가 잠금 없이 되는지는 확인하지 않았다. 삭제가 실패하면 설정 창에 저장 실패가 뜨고 엔진은 멈춘 채 남는다. 앱을 다시 실행하면 엔진이 켜지고, 초기화는 다시 해야 한다.

---

## 13. 데스크톱 자동 실행과 MVP 3 실제 앱 확인 (v0.1.13, macOS arm64, 2026-12-22~23 KST)

릴리스 `v0.1.13`(`7c3dcff`, PR #96까지 포함)을 `v0.1.8` 위에 덮어 설치하고 실제 앱 창을 조작해 24개 항목을 확인했다. 모두 통과했다. 항목별 방법·통과 기준·결과·캡처, 찾은 문제 10개, 확인하지 못한 것, Windows에서 같은 시험을 하는 프롬프트는 [DESKTOP_VERIFICATION.md](DESKTOP_VERIFICATION.md)에 있다.

아래는 아직 보지 못한 것 가운데 가장 큰 세 가지다.

- 새 글이 있는 자동 실행과 자동 실행 중의 Notion 재조회. 수동 Dreaming으로만 확인했다.
- 자정을 넘기거나 잠자기에서 깨어난 뒤의 자동 실행.
- Windows와 Linux 설치 파일.
