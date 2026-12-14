# 공용 계약 (`docs/contracts/`)

파트 사이에 맞춰야 하는 요청·응답 예시를 둡니다.

- `api_examples.json`: `snake_case` 기준 REST API 요청·응답 예시
  - 최상위 키는 `docs/SPEC.md` §7의 `"<METHOD> <경로>"` 29개이며 각 값에는 `examples` 배열(`[{"name", "request", "status", "body", ...}]`)이 들어 있습니다. `backend/wiki/tests/test_api_examples.py`가 키 목록과 형식을 검사합니다.
  - 요청 본문이 JSON이 아닌 경우(예: PDF 업로드) 예시 객체에 `"content_type": "multipart/form-data"`를 명시합니다. 생략하면 `application/json`으로 봅니다.
- 검색 함수 계약(`search_wiki`, `reindex_wiki_page`)은 코드가 기준입니다: `backend/search_rag/contracts.py`. ES 인덱스 필드는 `docs/SPEC.md` §6.2에 있고, 매핑 파일은 ES 구현(T16) 때 만듭니다.
