# 실행 계획 (`docs/PLAN.md`)

> 로컬 단독 실행(PostgreSQL 16 + Elasticsearch 8.15 Nori + Django + Vue 3) 기반 AI·데이터 파이프라인 로드맵입니다.

---

## 1. 현재 완료 상태

- **백엔드 코어 (`wiki/`, `collector/`, `search_rag/`)**:
  - 불변 원문(`SourceVersion`)·위키(`WikiVersion`, `WikiCitation`) 이중 수정 차단, 동시 편집 `409` 낙관적 잠금, `ThreadPoolExecutor` + advisory lock 기반 `Job` 엔진 구현 완료.
  - LLM Compile(4단 코드 출처 검증 + 1회 수리), Dreaming(문장 단위 증분 패치 + `add`/Proposal 분기 + 토큰 스코핑), Compaction(연결 청크 기반 재구성 + Diff 승인) 및 `Proposal.candidate_json` Pydantic discriminated union 적용 완료.
  - ES `wiki_sections`(Nori + 768차원 cosine `dense_vector` + Python RRF `k=60`) 및 2단계 RAG 보류 관문 구현, `eval_search` Nori 키워드 평가(`Hit@3=6/8`, `Refusal=2/2`, 평균 25ms) 검증 완료.
- **프론트엔드 (`frontend/`)**:
  - Vue 3 3단 워크스페이스, CodeMirror 6 편집기, `diff2html` 버전/Compaction Diff 검수, `[n]` 원문 인용 패널, 챗봇 패널, **"Dreaming 실행"** 1클릭 버튼 구현 및 Vite 프로덕션 빌드 검증 완료.
- **인프라·코드 다이어트**:
  - Airflow 3컨테이너(`dags/`), 미사용 DB BYOK 레이어, `/api/schemas/chat/`, `WikiRelation`, 중복 계약/에이전트 로그 문서를 정리해 PostgreSQL + Elasticsearch 2컨테이너 구성으로 단순화 완료.

---

## 2. 다음 마일스톤

| 단계 | 작업 | 완료 기준 |
| --- | --- | --- |
| **Step 1 (진행 중)** | **실제 GMS LLM/임베딩 E2E 검증** | ES 768차원 재색인 · `eval_search`(`keyword 6/8`, `vector 8/8`, `hybrid 8/8`, 보류 `2/2`, `RAG_SCORE_THRESHOLD_VECTOR=0.77`) 및 실시간 RAG 챗봇(`gpt-6-sol`) 검증 완료. 실키 기반 Compile·Dreaming·Compaction E2E 검증 남음 |
| **Step 2 (후속)** | **관심 토픽 자율 수집 파이프라인** | `collector`에 arXiv/RSS 수집기 + `light=True` LLM 신규성 필터 및 수집 실행 엔드포인트·UI 연결 |
| **Step 3 (선택 확장)** | **원문 드릴다운 & 경량 패키징** | 위키 요약으로 부족할 때 `wiki_citation` FK를 따라 `source_chunk`로 드릴다운하는 2단 RAG, 또는 `search_rag/contracts.py` 내부를 SQLite3 FTS5+BLOB / `pgvector`로 교체한 데스크톱 WebView 패키징 |

---

## 3. 비목표 (현재 범위 제외)

- 다중 사용자 회원가입 및 권한 관리, 지식 그래프 시각화 UI, 실시간 다중 동시 협업 편집, 중앙 호스팅 멀티테넌트 SaaS 운영.
