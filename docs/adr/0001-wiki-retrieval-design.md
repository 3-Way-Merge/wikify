# ADR 0001: 위키 검색 설계 — 컴파일된 위키 섹션을 하이브리드로 검색하고, 임베딩은 보조로 둔다

- **상태**: 채택. §6의 보완안 3건도 2026-12-11 홍석진이 채택해 명세에 반영했습니다(`docs/SPEC.md` §5, §6.2, §7.3). 구현과 임계값 보정은 `search_rag` 담당자(김혜현)가 맡습니다.
- **날짜**: 2026-12-11
- **작성**: 홍석진(팀원 2)
- **검토 요청**: 김혜현(`search_rag/`, T16·T17·T24), 최수빈(`infra/`, 운영 ES 이미지)
- **관련 명세**: `docs/SPEC.md` FR-17~20, §4(10문항 평가), §5(임베딩 설정과 폴백), §6.2(`wiki_sections`), §7.3(`/api/chat/`), `AGENTS.md` §3(스택), §6.1(`search_wiki` 계약), §7.6(근거 부족 보류)
- **이 문서를 읽을 사람**: 검색·재색인·RAG 챗봇·10문항 평가를 구현하는 팀원과 그 에이전트. 구현 전에 §4, §6, §8을 먼저 읽습니다.

---

## 1. 배경

2026-12-11 팀 내부 논의에서 두 질문이 나왔습니다.

1. 컴파일과 Dreaming으로 위키가 이미 구조화되고 링크까지 걸리는데, kNN 코사인 검색을 위해 굳이 임베딩을 해야 하는가?
2. 어차피 임베딩을 할 거라면, 원문 문서를 전부 임베딩해 벡터 DB에 넣는 일반 RAG와 무엇이 다른가?

이 프로젝트에서 검색(`search_wiki`)을 쓰는 곳은 세 군데이고, 요구가 서로 다릅니다.

| 소비자 | 질의 | 필요한 것 |
| --- | --- | --- |
| RAG 챗봇(FR-19) | 사용자의 짧은 한국어 질문(영문 용어가 섞임) | 상위 섹션의 정확도, 그리고 근거가 없으면 답하지 않는 보류(`AGENTS.md` §7.6) |
| Dreaming 후보 탐색(FR-12, `backend/wiki/services.py`의 `_candidates`) | 새 원문의 제목과 앞 청크 3개를 이은 긴 텍스트. arXiv 초록은 영어 | 대조할 기존 위키 문서 3개를 놓치지 않는 재현율. 야간 배치라 지연은 상관없음 |
| 발표용 평가(FR-20) | 10문항 | keyword·vector·hybrid를 같은 스냅샷에서 비교할 수 있어야 함 |

제약은 아래와 같습니다.
- 8GB 서버 한 대(ES 힙 1g, `mem_limit` 2g), 단일 사용자, 기능 동결 12/18
- 검색 엔진은 Elasticsearch 단일 노드 + Nori로 이미 정해져 있음
- 임베딩 API는 쓸 수 있지만 선택 사항(`gemini-embedding-2`, 전용 키 `EMBEDDING_API_KEY`, PR #22)
- Plan B는 PostgreSQL `pgvector`
- 규모: 시드 위키는 5문서, H2 14개, 본문 약 1,720자이고, 운영하면서 수십~수백 문서로 늘어날 것으로 예상

## 2. 검토한 선택지

| 안 | 내용 |
| --- | --- |
| **A** | 현행 명세. 위키 섹션을 ES에 색인하고 Nori BM25 + `dense_vector` kNN 하이브리드로 검색. 임베딩 필수 |
| **B** | A와 같은 색인. 임베딩은 선택이고, 기본은 BM25에 LLM 질의 확장을 더함. 임베딩 공급자가 있으면 벡터를 섞음 |
| **C** | 키워드 전용. BM25 + LLM 질의 확장 + 컴파일 단계에서 만든 문서별 별칭·키워드. 벡터 없음 |
| **D** | 구조 우선·에이전트형. LLM이 위키 목차(제목·별칭·관계)에서 문서를 고르고 섹션을 읽음. BM25는 보조, 관계 1-hop 확장은 선택 |
| **E** | Long context. 작은 위키 전체를 프롬프트에 넣음(프롬프트 캐싱). 검색 색인 없음 |
| **F** | 일반 청크 RAG. 원문 `source_chunk`를 임베딩해 벡터 저장소에서 검색 |

## 3. 평가 기준과 점수

평가 기준과 가중치는 개인 선호가 아니라 저장소의 기획 문서(`README.md` 1절, `docs/proposal/`, SPEC FR-17~20, `AGENTS.md` §6·§7)에서 뽑았습니다.

| 기준 | 가중치 | 이유 |
| --- | --- | --- |
| 계약·경계 보존(`search_wiki`·`reindex_wiki_page` 시그니처, Plan B 교체 가능성) | 5 | Day 1에 잠근 계약이고, Dreaming·편집·수락·롤백 호출부가 여기에 기댑니다 |
| 근거 없는 질문 보류의 신뢰도 | 5 | 서비스의 핵심 약속인 '출처를 믿을 수 있는 위키'를 받칩니다(`AGENTS.md` §7.6, 시연의 카페 질문) |
| 한국어 + 영문 용어 질의의 섹션 단위 Hit@3 | 5 | FR-18 수용 조건이고, FR-20 비교표의 지표입니다 |
| Dreaming 후보 재현율(긴 질의, 영어 → 한국어) | 4 | 후보 3개에서 빠진 문서에는 보강도 충돌 제안도 생기지 않습니다 |
| 8GB 메모리 적합성과 Plan B 동등성 | 4 | IT08 합격 조건이 OOM 없음입니다 |
| 일정·소유권 안에서 구현할 수 있는가 | 4 | T16(12/11~14)과 T17·T24를 한 사람이 맡습니다 |
| 세 모드를 비교·측정할 수 있는가 | 3 | 발표 산출물(FR-20)입니다 |
| 최신성, 재구축, 장애 시 우아한 저하 | 3 | 저장 직후 재색인, ES 재구축, 임베딩 장애 시 키워드 폴백 |

가중 합계는 만점 150점입니다.

| A | B | D | C | E | F |
| --- | --- | --- | --- | --- | --- |
| 126 | 107 | 89 | 75 | 65 | 53 |

아래 세 기준의 가중치는 평가 에이전트가 추정한 값입니다.
- 일정·소유권 안에서 구현할 수 있는가
- 세 모드를 비교·측정할 수 있는가
- 최신성, 재구축, 장애 시 우아한 저하

그래서 위 세 기준을 빼고 앞의 네 기준만으로 다시 계산해도 순위가 같은지 확인했습니다. 결과는 A 85, B 71, D 59였습니다.

## 4. 결정

**현행 명세(A)를 유지하고, §6의 세 가지를 보완합니다(A′).**

1. **검색 대상은 컴파일된 위키 섹션입니다.** 최신 위키 버전의 H2/H3 섹션 하나가 ES 문서 한 건이고, 섹션마다 검증된 인용이 붙습니다. 원문 청크를 주 검색 대상으로 바꾸지 않습니다(§5.1).
2. **기본 검색은 Nori BM25 + dense kNN 하이브리드입니다.** `search_wiki`의 `mode` 기본값은 `hybrid`입니다.
3. **임베딩은 품질과 평가에 필요한 구성요소이지, 없으면 서비스가 멈추는 의존성이 아닙니다.** 임베딩을 만들 수 없으면 키워드 검색으로 내려가는 현행 규칙(SPEC §5, PR #22)을 유지합니다.
4. **보류 판정은 RRF 점수에 걸지 않습니다**(§6.1).

## 5. 근거

### 5.1 왜 원문 청크 RAG(F)가 아닌가

이유는 "위키가 더 정확하게 검색된다"가 아닙니다. 그 근거는 약합니다. 강한 하이브리드 RAG에 컴파일 구조를 더한 통제 실험에서 정확도 이득이 없었다는 보고가 있고, 측정 가능한 이득은 "구조와 토큰 절약"이었다는 정리도 있습니다[R1]. 차이는 **무엇을 근거로 믿을지를 컴파일 단계에서 정한다**는 데 있습니다.

| 원문 청크 RAG | 이 프로젝트 |
| --- | --- |
| 노이즈 원문도 색인됩니다. 시드 05 '성수동 카페 방문 후기'는 `source_chunk`에 실제로 들어 있습니다 | Dreaming이 관련 없는 원문을 걸러서 위키에 들어가지 않습니다 |
| 승인되지 않은 주장(원문 04의 "200토큰")과 기존 주장이 함께 검색됩니다 | 충돌은 Proposal로 가고, 사람이 수락한 내용만 현재 버전에 들어갑니다. 이전 버전은 이력과 타임라인에 남습니다 |
| 답변 문장과 근거가 맞는지는 생성 단계에 맡깁니다 | 위키 문장마다 코드로 검증한 인용이 있어서, 답변 → 위키 문장 → 원문 구간으로 두 단계를 추적할 수 있습니다 |
| 사용자 편집은 검색 대상이 아닙니다 | 사용자가 고친 내용(`user_edited`)도 위키의 일부로 검색됩니다 |
| 질의할 때마다 한영을 넘나들며 매칭해야 합니다 | 영어 원문은 컴파일할 때 한 번 한국어 위키로 정리됩니다(영문 용어는 남음) |

같은 방향의 간접 근거도 있습니다. 요약 기반 검색은 long-context와 비슷한 성능을 냈고, 청크 기반 검색은 뒤처졌습니다[R2].

반대쪽 비용도 받아들입니다. 컴파일에서 빠진 세부 정보(숫자·날짜)를 물으면 이 설계는 답하지 않고 보류합니다. 원문 청크 RAG라면 답했을 질문입니다. 섹션의 인용에서 원문을 꺼낼 수 있으므로 필요해지면 "위키 섹션 → 원문 청크" 2단 검색을 추가할 수 있습니다. 이번 범위에는 넣지 않습니다.

### 5.2 임베딩과 BM25가 각자 맡는 일

| 역할 | 맡는 쪽 | 근거 |
| --- | --- | --- |
| 정확한 용어·수치 일치(RRF, k=60, 500토큰), 결정적 동작, 외부 의존 없음, 임베딩 장애 때의 폴백 | BM25(Nori) | Anthropic도 임베딩만으로는 정확한 일치를 놓친다고 봅니다[R3]. 한국어 BM25는 형태소 분석 방식에 따라 크게 달라집니다[R11] |
| 바꿔 말한 질문, 언어가 다른 입력(특히 Dreaming에서 영어 arXiv → 한국어 위키) | dense | 한국어 질의로 영어 문서를 찾는 MKQA에서 Recall@100이 BM25 27.9, BGE-M3 dense 71.6입니다[R9]. 방향은 반대이지만 같은 교차 언어 문제입니다 |
| 보류 판정의 보조 신호 | dense(+ LLM 2차 관문) | ES cosine `_score`는 (1+cos)/2라 범위가 정해져 있습니다[R14]. BM25 점수는 같은 질의·같은 색인 안에서만 비교할 수 있어서[R15], 고정 임계값이 흔들립니다(이 부분은 추론) |
| FR-20 비교표의 vector·hybrid 열 | dense | 명세 |

임베딩이 있다고 해서 이긴다는 보장은 없습니다.
- **모델 편차가 큽니다**: Ko-StrategyQA 리더보드(2024-07, NDCG@10)에서 bge-m3는 79.4, text-embedding-3-large는 73.7, text-embedding-3-small은 56.3입니다[R10].
- **결합에도 비용이 있습니다**: 가장 좋은 결합 방식도 질의의 13~48%에서 정답을 '그 질의에 더 나았던 단일 검색기'보다 아래로 밀었습니다. dense 단독과 비교하면 8~21%입니다[R13].

따라서 `gemini-embedding-2`가 이 코퍼스에서 BM25보다 나은지는 §8의 평가로 확인합니다.

### 5.3 외부 사례 요약

**임베딩 없이 가는 쪽**
- **Karpathy의 LLM Wiki 패턴**: index 파일을 따라 내려가는 방식이 "~100 sources, ~hundreds of pages" 규모에서 잘 되고 "avoids the need for embedding-based RAG infrastructure"라고 합니다. 검색 도구(qmd: BM25·vector·rerank)는 위키가 커질 때를 위한 선택 사항으로만 제안합니다[R4].
- **코드 도구들의 벡터 인덱스 포기**: Claude Code는 초기 RAG를 버리고 에이전트형 검색(glob/grep)으로 바꿨습니다. 근거는 본인 말로 "mostly vibes"이고, 대가는 지연과 토큰입니다[R5]. Cline은 인덱스를 두지 않고[R6], Sourcegraph Cody는 임베딩을 BM25 변형으로 바꿨습니다. Cody의 이유는 품질보다 운영·보안·규모였습니다[R7].
- **개인 노트 도구**: Obsidian Copilot v3는 인덱스 없는 키워드 검색이 기본이고, 의미 검색은 선택입니다[R8].
- **위키 전체를 프롬프트에 넣는 방법**: 지식베이스가 20만 토큰 미만이면 전체를 프롬프트에 넣으라는 권고도 있습니다[R3].

**임베딩이나 정교한 검색이 필요하다는 쪽**
- **하이브리드의 효과**: Anthropic Contextual Retrieval의 top-20 검색 실패율은 아래와 같습니다. 일반 임베딩과 일반 BM25를 함께 쓴 수치는 따로 없고, "임베딩만 쓰는 것보다 낫다"는 정성적 서술만 있습니다[R3].

  | 구성 | 실패율 |
  | --- | --- |
  | 일반 임베딩 | 5.7% |
  | Contextual Embeddings | 3.7% |
  | + Contextual BM25 | 2.9% |
  | + rerank | 1.9% |

- **index 탐색의 한계**: 실무 보고에 따르면 100~200쪽을 넘으면 index 탐색이 어렵고, 원문을 넣을 때도 고칠 페이지를 찾으려면 검색이 필요합니다[R12]. 이 프로젝트의 Dreaming 후보 탐색이 바로 그 문제입니다.
- **학계의 구조화 RAG**: GraphRAG, RAPTOR, LightRAG, HippoRAG는 모두 임베딩을 씁니다. HippoRAG 2는 구조를 덧붙인 RAG가 단순 사실 질의에서는 일반 RAG보다 떨어진다고 지적합니다[R16].

**질의 확장**: LLM 질의 확장(HyDE, query2doc)은 BM25를 3~15% 끌어올렸다는 보고가 있습니다. 다만 검색기가 강할수록 확장의 이득이 줄거나 손해가 된다는 대규모 평가도 있습니다[R17].

## 6. 보완안 (채택 — 2026-12-11 명세 반영)

### 6.1 보류 판정을 모드별 신호와 LLM 2차 관문으로

RRF 점수는 순위에서 나오므로, 질문과 상관없이 1위 점수가 늘 같습니다. 그래서 RRF 점수로는 "최고 점수 < 임계값" 규칙이 동작하지 않습니다.

**1차 관문**
- keyword: 결과가 0건이거나 최상위 BM25 `_score`가 `RAG_SCORE_THRESHOLD_KEYWORD` 미만
- vector: 최상위 cosine `_score`가 `RAG_SCORE_THRESHOLD_VECTOR` 미만
- hybrid: 순서는 결합으로 정하되 판정은 vector 점수로 합니다. 임베딩이 없어 keyword로 내려갔으면 keyword 기준을 씁니다.

**2차 관문**: 답변 LLM의 출력 스키마에 "근거 부족" 판정을 넣습니다. 답변의 인용이 반환된 섹션의 `citations`로 이어지지 않으면 보류합니다.

이렇게 두 겹으로 두는 이유는 두 가지입니다.
- 원시 점수 크기에 임계값을 거는 방식은 추론이 필요한 질의에서 약합니다[R18].
- 강한 모델도 컨텍스트가 불충분할 때 답을 보류하지 않고 틀린 답을 내는 경우가 많습니다[R19].

**임계값 정하는 법**: 평가 10문항으로 조정하지 않습니다. 답이 있는 질문 5개와 근거 없는 질문 5개로 별도 개발용 세트를 만들어 정하고, `.env`에 기록합니다. 환경변수 두 개(`RAG_SCORE_THRESHOLD_KEYWORD`, `RAG_SCORE_THRESHOLD_VECTOR`)는 `backend/config/settings.py`와 `.env.example`에 넣었습니다.

모드별 신호를 실제로 쓰는 곳은 `search_rag` 내부(챗봇)입니다. 그래서 이 보완에 `contracts.py`의 시그니처와 반환 필드 변경은 필요 없습니다. §6.2에서 반환 `score`의 의미를 정의하는 것으로 충분합니다.

### 6.2 색인 텍스트 정리

- 본문의 출처 마커 `[n]`은 지우고, 내부 링크 `[[slug|표시제목]]`은 표시제목만 남긴 뒤 색인합니다.
- 임베딩 입력은 `title: {페이지 제목} > {소제목} | text: {본문}` 형식으로 만듭니다. Contextual Retrieval[R3]과 같은 발상을 추가 LLM 호출 없이 쓰는 것입니다.
- 필요하면 `page_title`(text, Nori) 필드를 추가해 BM25에서 가중치를 줍니다. 반환 필드는 바꾸지 않습니다.
- SPEC §6.2와 `contracts.py` docstring에 모드별 `score`의 의미를 적습니다. keyword는 BM25 `_score`, vector는 cosine `_score`, hybrid는 결합 점수입니다.

### 6.3 결합 방식과 라이선스

자체 관리형 ES의 무료(Basic) 라이선스에서는 `rrf`·`linear` retriever가 Enterprise 기능이라 쓸 수 없다는 보고가 있습니다(ES 9.0.1)[R20]. 이 프로젝트가 쓰는 8.15.3에서는 직접 확인하지 않았습니다. 그래서 둘 중 하나를 고릅니다.
- **(a) 한 요청에 `query`와 `knn`을 함께 넣고 boost로 가중합**: Basic에서 쓸 수 있습니다.
- **(b) BM25 top-N과 kNN top-N을 따로 질의해 앱에서 RRF(k=60)로 결합**: 코드 수십 줄입니다.

## 7. 채택하지 않거나 미룬 것

| 안 | 판단 | 다시 볼 조건 |
| --- | --- | --- |
| B를 챗봇 기본으로 | 채택하지 않음. 질의 확장은 지연과 결과 변동을 늘리고, 강한 검색기에서는 이득이 작거나 손해이며[R17], BM25 점수 분포를 흔들어 보류 보정을 어렵게 합니다 | 평가에서 바꿔 말한 질문의 Hit@3가 낮게 나올 때 |
| B의 LLM 번역 질의 확장을 Dreaming 대체 경로로 | 보류(대비책) | 임베딩을 쓸 수 없는 동안 영어 원문에서 후보를 놓칠 때 |
| C(키워드 전용) | 채택하지 않음. FR-17~20, `AGENTS.md` §3·§7.6을 다시 합의해야 하고, 동결 전에 그럴 근거가 없습니다 | 임베딩 공급자를 쓸 수 없게 될 때 |
| D(목차 기반 에이전트 탐색) | 동결 이후 실험 | Dreaming 후보 재현율 점검(§8)에서 hybrid가 부족할 때 |
| E(위키 전체를 프롬프트에) | 답변 품질 상한을 보는 대조군으로만 사용. 입력이 길수록 성능이 떨어진다는 보고가 있습니다[R21] | 위키가 수천 토큰 규모로 유지되고 대조 결과가 압도적일 때 |
| F(원문 청크 RAG) | 결정 대상이 아니라 "왜 위키로 컴파일하는가"를 보여 주는 오프라인 대조군 | — |
| ES ELSER(학습형 sparse) | 영어 권장 모델이고 유료 구독이나 체험판이 필요해 8GB Basic 단일 노드에 맞지 않습니다[R22] | — |

## 8. 검증 계획 (10문항 평가, T24)

평가 하나로 세 가지를 같은 스냅샷에서 판정합니다.
1. 챗봇 기본 모드는 무엇으로 할지
2. 보류 관문이 실제로 동작하는지
3. 컴파일된 위키 검색이 원문 청크 RAG보다 믿을 만한지

- **문항 파일**: `search_rag` 소유로 저장소에 커밋합니다. 문항마다 아래를 적습니다.
  - `id`, `question`, `type`
  - `gold_wiki_slug`·`gold_section_title`
  - `gold_source_chunk_ids`
  - `expected_refusal`
  - Hit 판정: 상위 3개 섹션 중 하나가 정답 섹션이거나, 그 섹션의 `citations`에 정답 청크가 있으면 성공입니다.
- **구성**

  | 문항 | 유형 |
  | --- | --- |
  | Q01~Q03 | 정확한 용어·수치 질문. 'RRF'는 원문 03이 Dreaming으로 반영된 뒤에만 생기므로, Dreaming → 재색인 → 검색이 이어지는지도 함께 봅니다 |
  | Q04~Q06 | 위키와 단어가 겹치지 않게 바꿔 말한 질문 |
  | Q07~Q08 | 영문 용어 질문 또는 한영 혼용 질문 |
  | Q09 | 주제 밖 질문("성수동 카페 영업시간은?") |
  | Q10 | 주제는 가깝지만 위키에 근거가 없는 질문(예: ColBERT late interaction) |

- **실행**:
  - 같은 DB 스냅샷, 같은 모델, temperature 0으로 `retrieval_mode`를 keyword, vector, hybrid로 바꿔 가며 돌립니다.
  - Q01~Q08은 Hit@3로, Q09~Q10은 보류 문구와 `citations: []`로 판정합니다.
  - 지연은 `search_wiki`만 잰 retrieval_ms와 `chat_log.latency_ms`를 나눠 기록합니다.
  - 평가 전에 `embedding`이 있는 섹션 수가 전체 섹션 수와 같은지 확인합니다(SPEC §5).
- **Dreaming 후보 재현율 점검**(10문항과 별개):
  - 원문 03·04·05로 `_candidates`를 세 모드에서 돌립니다. 03은 `hybrid-search`, 04는 `chunking`이 상위 3개에 들어야 합니다.
  - arXiv 영어 초록이 있으면 1~2건을 더해 교차 언어 재현율을 비교합니다.
- **대조군(선택, 오프라인)**:
  - (a) 같은 임베딩으로 원문 청크 top-3 cosine RAG(F)를 같은 정답 청크 기준으로 잽니다.
  - (b) 위키 전체를 프롬프트에 넣은 long-context(E)로 답변 품질의 상한을 봅니다.
- **결정 규칙(미리 확정)**:
  - Q09·Q10을 모두 보류한 모드 중 Hit@3가 가장 높은 모드를 챗봇 기본값으로 합니다.
  - 8문항에서 1문항 차이(12.5%p) 이내면 동률로 보고 명세값 `hybrid`를 유지합니다.
  - Dreaming 점검에서 hybrid가 keyword보다 나쁘면 Dreaming 쪽만 따로 검토합니다.

## 9. 결과

**좋아지는 점**
- 현행 명세와 T16 범위를 거의 그대로 둡니다.
- 새로 만들 것은 결합 코드, 임계값 환경변수 2개, 평가 문항 파일 정도입니다.
- 임베딩 장애가 서비스 중단으로 번지지 않습니다.
- 발표에서 "왜 일반 RAG가 아닌가"를 수치(F 대조군)로 보일 수 있습니다.

**나빠지거나 남는 점**
- 임베딩 공급자 키 하나와 재색인할 때의 임베딩 호출이 남습니다. 무료 등급은 입력이 공급자의 제품 개선에 쓰이므로, 실제 필기를 넣기 전에 유료 등급으로 바꾸거나 다른 공급자를 씁니다.
- 컴파일에서 빠진 세부 정보는 답하지 않습니다(§5.1).
- Plan B(`pgvector`)로 바꿀 때 keyword 모드를 무엇으로 구현할지 정해지지 않았습니다. PostgreSQL 기본 전문 검색은 한국어 형태소 분석을 지원하지 않습니다. `pg_trgm` 등 후보는 [미확인]입니다.

## 10. 확인하지 못한 것

- `gemini-embedding-2`의 한국어 검색 품질과 cosine 점수 분포(실제 호출 전)
- 시드 섹션이 14개뿐이라, 세 모드의 Hit@3가 모두 천장에 붙어 비교표가 차이를 보이지 못할 수 있음. 1문항 차이는 잡음입니다.
- 내부 추정: 문자 2-gram으로 BM25를 흉내 낸 실험에서 한국어 직접 질문은 상위 3개에 들었고, 영어 질의는 점수가 0이었습니다. 실제 Nori가 아니므로 참고만 합니다.
- ES 8.15.3 Basic에서 `rrf` retriever가 막히는지(근거는 9.x 사례)
- 2026년 논문 일부는 초록만 확인했습니다([R13], [R18]).
- OKF 통제 실험의 원문(SSRN)은 직접 열지 않았고 정리 글[R1]로 확인했습니다.

## 11. 함께 보고하는 명세·코드 불일치

- **`citations`의 `collected_at`**: `docs/SPEC.md` §6.2는 `citations`에 `collected_at`을 넣고 "`search_wiki`의 반환 항목은 이 필드명을 그대로 쓴다"고 정합니다. 그런데 `backend/search_rag/contracts.py` docstring 예시에는 `collected_at`이 없습니다. 어느 쪽에 맞출지는 `search_rag` 담당자가 정합니다.
- **ES 매핑 파일**: `AGENTS.md` §1이 언급하는 `docs/contracts/es_wiki_sections_mapping.json`이 저장소에 없습니다.
- **운영 ES 이미지**: `infra/docker-compose.prod.yml`의 ES는 Nori 플러그인이 없는 기본 이미지입니다. 로컬 이미지(`infra/docker/elasticsearch.Dockerfile`)만 Nori를 설치하므로, 운영에서는 키워드·하이브리드 모두 한국어 분석이 동작하지 않습니다(T20, 최수빈).

## 12. 참고 자료

- [R1] dev.to, "Google's Open Knowledge Format: from a Karpathy tweet to a spec, and what the evidence says"(2026). OKF 정리와 SSRN 통제 실험 요약. https://dev.to/amananandrai/googles-open-knowledge-format-from-a-karpathy-tweet-to-a-spec-and-what-the-evidence-says-ol8
- [R2] Li et al., "Long Context vs. RAG for LLMs: An Evaluation and Revisits"(2024-12). https://arxiv.org/abs/2501.01880
- [R3] Anthropic, "Introducing Contextual Retrieval"(2024-09-19). https://www.anthropic.com/news/contextual-retrieval
- [R4] Andrej Karpathy, "llm-wiki" gist(2026-04). https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f · qmd: https://github.com/tobi/qmd
- [R5] Latent Space 인터뷰, Boris Cherny(2025-05). https://www.latent.space/p/claude-code · Anthropic, "Effective context engineering for AI agents"(2025-09-29). https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- [R6] Cline, "Why Cline doesn't index your codebase"(2025-05-27). https://cline.bot/blog/why-cline-doesnt-index-your-codebase-and-why-thats-a-good-thing
- [R7] Sourcegraph, "How Cody understands your codebase"(2024-02-15). https://sourcegraph.com/blog/how-cody-understands-your-codebase
- [R8] Obsidian Copilot 3.0.0 릴리스 노트. https://github.com/logancyang/obsidian-copilot/releases/tag/3.0.0
- [R9] Chen et al., BGE-M3(2024-02), Table 2 MKQA(한국어 질의 → 영어 문서, Recall@100). https://arxiv.org/abs/2402.03216
- [R10] Kor-IR, Ko-StrategyQA 리더보드(2024-07-03, NDCG@10). BM25 행은 없습니다. https://github.com/Atipico1/Kor-IR
- [R11] MinSync PR #166(2026-11-27): MIRACL-ko에서 BM25 토크나이저에 따라 nDCG@10이 0.349(simple)에서 0.499(kiwi)까지 달라짐. https://github.com/NomaDamas/MinSync/pull/166 · Nori `decompound_mode`·사용자 사전: https://www.elastic.co/docs/reference/elasticsearch/plugins/analysis-nori-tokenizer
- [R12] ranjankumar, "LLM Wiki: synthesis-time decision" https://ranjankumar.in/llm-wiki-synthesis-time-decision-rag-agentic-memory
- [R13] Chauhan & Agarwal, "The Fusion Tax"(2026-10). https://arxiv.org/abs/2610.30612 · Elastic BEIR 실험(RRF가 BM25 대비 평균 nDCG@10 +18%): https://www.elastic.co/search-labs/blog/improving-information-retrieval-elastic-stack-hybrid
- [R14] Elasticsearch `dense_vector` 문서(cosine `_score` = (1+cos)/2). https://www.elastic.co/docs/reference/elasticsearch/mapping-reference/dense-vector
- [R15] Lucene wiki, "ScoresAsPercentages". https://cwiki.apache.org/confluence/display/LUCENE/ScoresAsPercentages
- [R16] Microsoft GraphRAG https://microsoft.github.io/graphrag/ · RAPTOR https://arxiv.org/abs/2401.18059 · LightRAG https://github.com/HKUDS/LightRAG · HippoRAG 2 https://arxiv.org/abs/2502.14802
- [R17] HyDE https://arxiv.org/abs/2212.10496 · query2doc https://arxiv.org/abs/2303.07678 · Weller et al., "When do Generative Query and Document Expansions Fail?" https://arxiv.org/abs/2309.08541
- [R18] Holdcroft et al., "The Magnitude Mirage"(2026-09). https://arxiv.org/abs/2609.15578
- [R19] Joren et al., "Sufficient Context"(2024-11). https://arxiv.org/abs/2411.06037
- [R20] Elastic Discuss(2025-06-13, ES 9.0.1 Basic). https://discuss.elastic.co/t/use-of-retrievers-in-the-search-api/379145
- [R21] Chroma, "Context Rot"(2025-07-14). https://www.trychroma.com/research/context-rot
- [R22] Elastic ELSER 문서. https://www.elastic.co/docs/explore-analyze/machine-learning/nlp/ml-nlp-elser
