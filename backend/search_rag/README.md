# `search_rag/` 인계 노트 (소유: 김혜현, MVP 1 구현: 홍석진)

12/14 MVP 1 시연 일정을 맞추려고 홍석진이 이 디렉터리를 먼저 구현했습니다(AGENTS.md §2.4). 아래 계약과 테스트를 지키면 내부 구현은 자유롭게 바꿔도 됩니다.

## 1. 지금 동작하는 것

| 기능 | 위치 | 계약 |
| --- | --- | --- |
| 위키 검색 `search_wiki(query, top_k, mode)` | `contracts.py` | `docs/SPEC.md` §6.2 필드(`wiki_page_id`, `version_id`, `section_title`, `content`, `score`, `citations[]`) |
| 재색인 `reindex_wiki_page(wiki_page_id)` | `contracts.py` | 지금은 할 일이 없음(검색이 질의마다 DB를 읽음) |
| `POST /api/chat/` · `GET /api/chat/logs/` | `chatbot.py`, `views.py`, `urls.py` | `docs/SPEC.md` §7.3, `docs/contracts/api_examples.json` |

- **검색**: 최신 위키 버전 본문을 H2/H3 소제목 단위 섹션으로 잘라(첫 소제목 앞 글은 페이지 제목 섹션) 질의마다 BM25(k1 1.2, b 0.75)를 직접 계산합니다. 페이지·소제목 제목 토큰은 두 번 셉니다. 섹션 본문에 있는 `[n]` 마커로 `s{n}` 문장의 `WikiCitation`을 모아 `citations`로 돌려줍니다.
- **챗봇**: 1차 관문은 최고 점수가 `RAG_SCORE_THRESHOLD_KEYWORD` 미만이거나 결과가 없으면 보류(값이 비면 전부 보류)입니다. 2차 관문은 답변 LLM(`wiki.llm.invoke_structured`, 출력 `LlmChatAnswer`)이 `insufficient`를 내거나 답의 `[n]`이 근거 섹션으로 이어지지 않으면 보류입니다. 답의 마커는 응답 `citations` 순서로 다시 매겨 `[n]` → `citations[n-1]`이 되게 합니다. 보류 문구는 "현재 위키에서 근거를 찾지 못했습니다."입니다. 답변·보류 모두 `ChatLog`에 남깁니다.
- **Mock**: `USE_MOCK_LLM=true`면 챗봇은 LLM을 부르지 않고 1위 근거 섹션의 첫 문장에 `[1]`을 붙여 답합니다. 2차 관문이 없어서, 제목 단어 하나만 겹치는 무관한 질문("하이브리드 자동차 연비는?" 2.4점)에도 답합니다. Mock으로 시연할 때는 대본의 질문만 씁니다.

## 2. 임시 구현과 교체 지점

| 임시 구현 (`shortcut:` 주석) | 바꿀 때 |
| --- | --- |
| DB BM25 검색 (형태소 분석 없이 토큰 원형과 조사를 뗀 형태를 함께 셈, 임베딩 없음) | T16 ES Nori + `dense_vector`: `contracts.py`의 두 함수 **안만** 바꿉니다. 시그니처·반환 필드는 그대로 둡니다(`wiki/`가 이 함수만 부릅니다, AGENTS.md §6.1) |
| `vector`·`hybrid`도 keyword로 계산(SPEC §5는 임베딩이 없을 때 `vector`는 오류, `hybrid`는 경고 로그 뒤 keyword라고 정함. 지금은 둘 다 말없이 keyword) | ES 하이브리드를 붙이면 `chatbot._passes_score_gate`가 `vector`·`hybrid`에 `RAG_SCORE_THRESHOLD_VECTOR`를 쓰게 바꿉니다. `hybrid` 판정에 쓸 vector 점수를 결과에 함께 실어야 합니다(SPEC §7.3) |
| `reindex_wiki_page`가 빈 함수 | ES 색인을 넣을 때 구현합니다. 시드 위키를 처음 넣은 뒤에는 `python manage.py reindex_wiki`로 한 번 다시 색인합니다 |
| 인용 섹션마다 첫 인용 하나만 응답에 실음 | 문장 단위로 정확한 인용을 보이고 싶으면 `chatbot._cite`를 바꿉니다 |

- 임계값 `RAG_SCORE_THRESHOLD_KEYWORD=1.0`(`.env.example`)은 DB BM25 기준입니다. Dreaming까지 끝난 시연 위키에서 답할 수 있는 질문은 2.0~9.4점, 단어가 하나도 겹치지 않는 질문(카페·날씨·파이썬)은 결과 0건이었습니다(12/14, 조사를 뗀 형태와 원형을 함께 세는 토크나이저 기준). ES BM25로 바꾸면 점수 범위가 달라지므로 다시 정합니다(SPEC §7.3, ADR 0001 §6.1의 5+5 개발 세트).

## 3. 남은 일 (김혜현)

1. T16: ES Nori + `dense_vector` 색인·하이브리드 검색, 매핑 파일(`docs/contracts/`)
2. FR-20 10문항 검색 비교 평가(keyword · vector · hybrid)
3. 실제 LLM으로 `LlmChatAnswer` 구조화 출력이 공급자별로 되는지 확인(테스트는 Mock과 `invoke_structured` 패치로만 확인함)

## 4. 테스트

```bash
cd backend && pytest search_rag    # 검색 계약 4개 + 챗봇 API 16개
```

`wiki/tests/test_demo_path.py`는 실제 `search_wiki`로 시연 대본 2·4·5행을 돌립니다. 검색을 바꾼 뒤에도 이 테스트가 통과해야 Dreaming이 돕니다.
