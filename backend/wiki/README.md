# `wiki/` — LLM Compile · Dreaming · Compaction · 버전/제안 엔진

원문을 출처 검증된 개념별 위키로 컴파일하고, 증분 갱신(Dreaming)과 재구성(Compaction)을 불변 이력으로 관리하는 핵심 앱입니다.

## 1. 구성 파일

| 파일 | 역할 |
| --- | --- |
| `models.py` | `WikiSchema`, `WikiPage`, `WikiVersion`(불변), `WikiCitation`(불변), `Proposal`, `Job` |
| `compiler/` | 스키마 기반 컴파일 서비스(`service.py`), 프롬프트(`prompt.py`), Pydantic 출력 모델(`output.py`), 내부 링크(`links.py`) |
| `validator/citations.py` | 코드 기반 출처 4단 검증 (`[^n]` 마커 누락·매핑·청크 실존·NFC 정규화 원문 구간 일치) |
| `services.py` | 직접 편집 `409` 보호(`save_user_edit`) 및 Dreaming 증분 갱신(`run_dreaming`: `add`는 직접 편집 문서에도 자동 / `replace·delete`는 대상 문장의 `user_edited`에 따라 `user_edited`·`conflict`·`delete` Proposal). 원문 v2가 인용 문단을 고치거나 지운 문서는 실행 끝에 재구성 제안 |
| `compaction.py` | 패치 누적·장문 문서 재구성(Compaction) 후 검증된 `Proposal(reason="compaction")` 생성. 원문 삭제 시 숨긴 원문을 뺀 재구성 제안(`recompact_without_archived_sources`)과 고아 문서 숨김·완전 삭제(`remove_orphan_pages`), 원문 새 버전에서 인용 근거를 모두 잃은 문서 바로 숨김(`hide_dreaming_orphan`)과 근거가 돌아온 숨긴 문서의 복원 제안(`orphans_with_returned_evidence`)도 여기서 처리 |
| `proposals.py` | `Proposal.candidate_json` Pydantic v2 discriminated union (`SentencePatchCandidate` \| `CompactionCandidate`) |
| `versions.py` | 위키 새 버전 단일 쓰기 경로(`create_version`), 행 잠금 + `transaction.on_commit` 검색 색인 갱신(`contracts.reindex_wiki_page`) |
| `review/` | 제안 수락·거절(문장 단위 재검증/`409`), 버전 롤백(숨긴 원문 인용 버전은 `409`), 삭제 원문에서 나온 대기 제안 정리, Dreaming이 숨긴 고아 문서 목록·완전 삭제/숨김 유지(`dreaming_orphans`·`decide_orphans`), 모닝 브리핑, 이슈 타임라인 |
| `credentials.py` | `.env` 키 접두사(`S16`=GMS, `sk-ant-`, `AIza`, `sk-proj-`) 기반 공급자·URL·모델 해석 |
| `jobs.py` · `locks.py` | `ThreadPoolExecutor` + `Job` 영속화, 중복 실행 차단(PG는 advisory lock, SQLite는 `transaction_mode="IMMEDIATE"` 쓰기 잠금), 고아 Job 정리(데스크톱은 켜질 때 `reconcile_interrupted_jobs`가 한 번에) |
| `scheduler.py` | 데스크톱 sidecar의 일일 자동 실행(토픽 수집 → `start_dreaming`)과 놓친 실행 보충. 판정은 `Job` 행만 읽음([ADR 0009](../../docs/adr/0009-local-catchup-scheduler-and-topic-feeds.md)) |

## 2. 실행 · 테스트

```bash
cd backend
# Dreaming 수동 실행 (UI 버튼 "Dreaming 실행" 또는 API)
curl -X POST http://localhost:8000/api/wiki/dreaming/run/

# 단위 테스트
POSTGRES_HOST=localhost SEARCH_BACKEND=db .venv/bin/pytest wiki -q
```
