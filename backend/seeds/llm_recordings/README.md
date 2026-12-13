# 실제 LLM 출력 녹화 (`USE_MOCK_LLM=true` 시연용)

`USE_MOCK_LLM=true`일 때 Mock LLM(`backend/wiki/compiler/mock.py`)은 이 폴더의 녹화를 먼저 재생하고, 맞는 녹화가 없으면 기계적 Mock으로 넘어갑니다.

- **파일 이름**: `compile-<이름>.json`(컴파일 출력 `LlmCompileResult`), `dreaming-<이름>.json`(원문 1건의 Dreaming 출력 `LlmDreamingResult`).
- **재생 조건**: 녹화 안의 모든 `quote_text`와 `input_quote`가 지금 입력 청크 본문에서 찾아질 때만 재생합니다. 청크 ID는 환경마다 다르므로, 인용문으로 찾은 청크 ID로 바꿔 씁니다. 파일 이름 순서로 처음 맞는 녹화를 씁니다.
  - `input_quote`: `record_llm`이 넣는 입력 표식(제목 청크를 뺀 첫 청크의 첫 문장)입니다. 인용이 하나도 없는 녹화(노이즈 무시, `relevant=false`)도 이 표식으로 어느 원문의 녹화인지 알아봅니다.
  - `rules_hash`: 녹화할 때 쓴 스키마 규칙(`rules_json`)의 지문입니다. 같은 원문이라도 다른 프리셋으로 컴파일·Dreaming하면 재생하지 않습니다. 지금 녹화 4건은 모두 프리셋 `개념 위키`입니다.
  - `target_texts`: `record_llm`이 넣는 교체·삭제 대상 문장의 당시 텍스트(`slug#s{n}` → 문장)입니다. 지금 위키의 같은 번호 문장이 이와 다르면(예: fixture 위키) 엉뚱한 문장을 바꾸지 않도록 녹화를 쓰지 않습니다.
  - 녹화가 지금 DB와 맞지 않아 검증에 실패하면(예: 편집·롤백으로 교체 대상 문장이 사라짐) 수리 단계에서는 같은 녹화를 다시 틀지 않고 기계적 Mock으로 넘어갑니다.
- **Dreaming 후보**: 녹화가 가리키는 문서가 지금 `search_wiki` 결과에 없어도 후보로 넣습니다. 그래서 검색 결과가 녹화 때와 달라도 같은 시나리오(보강 자동 반영·충돌 제안·노이즈 무시)를 재현합니다. 다만 Dreaming은 후보를 찾으려고 먼저 `search_wiki`를 부르므로, 그 함수가 동작해야(김혜현의 DB Mock 또는 ES) 녹화까지 갑니다. 지금 `search_rag/contracts.py`는 `NotImplementedError`라 Dreaming Job은 `INTERNAL_ERROR`로 끝납니다(2026-12-11 스모크로 확인).

## 들어 있는 녹화 (2026-12-10, `claude-sonnet-5-5`)

시연 대본(빈 위키에서 원문 01·02 컴파일 → 밤사이 원문 03~05 Dreaming)을 그대로 녹화했습니다. Dreaming 녹화 3건은 `compile-initial`을 재생해 만든 위키에서 녹화했으므로, **그 위키 상태에서만 재생**됩니다(`target_texts`). fixture 위키(`loaddata demo`)에서는 Dreaming 녹화 대신 기계적 Mock이 돕니다. 위키 없이 시작하려면 `loaddata demo_sources`를 씁니다.

| 파일 | 입력 | 결과 | 토큰(입력/출력) |
| --- | --- | --- | --- |
| `compile-initial.json` | 원문 01·02, 프리셋 `개념 위키`, 위키 없음 | 문서 6개: `rag`, `embedding`, `chunking`, `bm25`, `vector-search`, `hybrid-search` | 4,122 / 13,892 |
| `dreaming-03-reinforce.json` | 원문 03, 후보 `hybrid-search` | `hybrid-search`에 문장 2개 추가(자동), s5 교체 제안, 새 문서 `rrf` | 4,288 / 3,954 |
| `dreaming-04-conflict.json` | 원문 04, 후보 `chunking` | `chunking`에 문장 3개 추가(자동), s4 "500토큰→200토큰" 교체 제안, s6 삭제 제안 | 4,156 / 2,041 |
| `dreaming-05-noise.json` | 원문 05, 후보 없음 | `relevant=false`(무시) | 3,424 / 25 |

Mock 모드로 이어 돌리면 컴파일 문서 6개, Dreaming은 읽은 원문 3·자동 보강 문서 2·새 문서 1·제안 3이고, 제안 3건은 모두 수락됩니다. 네 번 호출한 비용은 단가(입력·출력 100만 토큰당 $2/$10) 기준 약 $0.23입니다.

## 녹화 방법

실제 LLM을 한 번 호출하므로 `USE_MOCK_LLM=false`와 `LLM_API_KEY`가 필요하고 호출 비용이 듭니다. 출처 검증을 통과한 출력만 저장하고 DB는 바꾸지 않습니다. `backend/`에서 실행합니다.
- 컴파일 녹화는 시연 대본처럼 **위키가 없는** DB에서 합니다. 개발 DB를 건드리지 않도록 별도 DB(`POSTGRES_DB=<임시 이름>`)에 `migrate` → `loaddata demo_sources`(사용자·프리셋·원문 01·02만)를 적재한 뒤 녹화합니다.
- Dreaming 녹화는 그 DB에서 `USE_MOCK_LLM=true`로 컴파일 녹화를 한 번 재생해 위키를 만든 뒤 합니다.

```bash
# 초기 컴파일: 원문 01·02 + 프리셋 `개념 위키`
python manage.py record_llm compile --name initial \
  --documents 00000002-0000-4000-8000-000000000001 00000002-0000-4000-8000-000000000002 \
  --schema 00000005-0000-4000-8000-000000000001

# Dreaming: 위 녹화를 재생해 만든 위키에서, 원문 버전마다 후보 문서 slug를 직접 준다
python manage.py loaddata dreaming
python manage.py record_llm dreaming --name 03-reinforce \
  --source-version 00000003-0000-4000-8000-000000000003 --candidates hybrid-search
```

검증에 실패하면 오류 목록을 출력하고 저장하지 않습니다. 같은 이름으로 다시 실행하면 덮어씁니다.
