# ADR 0005: 일상 증분 갱신(Dreaming)과 문서 다듬기·재구성(Compaction)을 분리한다

- **상태**: accepted (2026-12-14 구현, 2026-12-15 단순화 반영: `Proposal.candidate_json` Pydantic discriminated union 및 `WikiRelation` 제거)
- **작성**: 홍석진(팀원 2)
- **관련 문서**: `docs/SPEC.md` §4.2, `docs/DB_SPEC.md` §9·§10, `docs/PLAN.md`
- **코드**: `backend/wiki/compaction.py`, `backend/wiki/proposals.py`, `backend/wiki/services.py`, `backend/wiki/compiler/prompt.py`, `backend/wiki/sentences.py`, `backend/wiki/review/services.py`, `frontend/src/views/WorkspaceView.vue`, `frontend/src/views/ProposalsView.vue`

---

## 1. 배경

기존 Dreaming은 새 원문이 들어올 때마다 후보 위키 3개의 **전체 `body_md`와 전체 `sentences_json`을 이중(2×)으로 LLM에 주입**해 문장 단위 JSON 패치(`add`·`replace`·`delete`)를 생성했다. 이 방식에는 문서가 커지고 운영 기간이 길어질수록 두 가지 구조적 한계가 드러난다.

1. **입력 토큰 폭증**: 위키 문서가 방대해질수록 매 Dreaming 실행마다 무관한 섹션까지 본문·문장 목록을 중복 전송해 비용과 지연이 선형 이상으로 증가한다.
2. **문서 일관성 약화(패치 파편화)**: 문장 단위 `add`·`replace`·`delete`가 여러 차례 누적되면 같은 소제목 안에 중복·비슷한 서술이 이어 붙여져 글의 흐름과 구조 일관성이 점차 떨어진다.

---

## 2. 결정

위키 갱신 파이프라인을 **두 단계로 명확히 분리**한다.

### 2.1 일상 증분 갱신 (Dreaming — 자동)
- 지금처럼 문장 단위 패치(`add`·`replace`·`delete`)로 출처 무결성과 보호 규칙(`user_edited=True` 및 충돌·삭제의 `Proposal` 격리)을 지키며 안전하게 지식을 누적한다.
- 후보 문서 문맥은 `body_md`와 `sentences_json` 이중 전송을 없애고 **소제목별 `s{n}: 문장` 단일 표현**으로 압축한다.
- 문서 본문이 기준 길이(`WIKI_DREAMING_MAX_CANDIDATE_CHARS`, 기본 2,000자)를 초과하면 **전체 소제목 목차 + `search_wiki`로 매칭된 섹션만** 전달해 토큰을 상한 이내로 통제한다.

### 2.2 문서 다듬기·재구성 (Re-compile / Compaction — 수동 또는 일정 버전 누적 시)
- **트리거**:
  - **수동**: 사용자가 위키 화면에서 "문서 다듬기" 실행(`POST /api/wiki/pages/{page_id}/compact/`, `202` + `job_type="compact"`).
  - **자동 제안 생성**: Dreaming으로 갱신된 문서의 누적 버전 수(`versions_since_compaction >= WIKI_COMPACTION_VERSION_THRESHOLD`, 기본 5회) 또는 본문 길이(`>= WIKI_COMPACTION_CHAR_THRESHOLD`, 기본 4,000자)가 임계값에 도달하고 대기 중인 compaction 제안이 없을 때 Dreaming 말미에 자동 생성(실패해도 이미 커밋된 Dreaming 갱신은 롤백하지 않음).
- **입력 범위**: 현재 위키 버전의 `WikiCitation`에 **연결된 `SourceChunk`들만** 수집해 스키마 규칙·현재 본문과 함께 전달한다(무관한 대형 원문 청크 제외).
- **검증**: 컴파일과 동일한 **코드 기반 출처 무결성 검증(`verify_page`) + 실패 시 1회 수리 재프롬프트 + 내부 링크 삽입 후 마커 재검증**을 강제한다. 재실패 시 `CitationVerificationFailed`로 제안을 만들지 않는다.
- **사람 승인 필수**: 자동 덮어쓰기를 금지하고 `Proposal(reason="compaction", status="pending", candidate_json.op="compact")`로 저장한다. 사용자는 제안 검수 화면에서 `diff2html` 전체 Diff(`before_body_md` vs `after_body_md`)와 연결된 근거 원문을 확인한 뒤 수락/거절한다.
- **동시 편집 보호 및 카운터 리셋**: 문서 전체 재구성이므로 수락 시 `proposal.base_version_id != current.id`이면 `409 VERSION_CONFLICT`로 차단한다. 수락되면 새 불변 버전(`author_type="proposal_accept"`, `metadata_json.compacted_version=새 버전 번호`)을 만들고 ES를 재색인하며, 기존 `user_edited` 보호 플래그는 유지한다.

---

## 3. 검토한 대안

| 대안 | 판단 |
| --- | --- |
| **매 Dreaming마다 문서 전체를 다시 컴파일** | 기각. 새 원문 1건마다 전체 연결 청크를 매번 재전송해 토큰 비용이 과도하고, 사소한 보강에도 기존 문장이 통째로 흔들려 변경 추적이 어려움 |
| **문장 단위 JSON 패치만 영구 누적** | 기각. 문서가 방대해질수록 입력 토큰이 커지고, 패치 누적으로 소제목 구조와 서술 일관성이 저하됨 |
| **일상 증분(Dreaming) + 주기적·수동 재구성(Compaction) 2단계 분리** | **채택.** DB 스토리지 엔진의 Append-only Write + Compaction과 같은 원리로, 평소에는 저비용·고안정성 증분 패치를 유지하고 누적 시점에만 근거 검증 + 사람 Diff 승인으로 문서 품질을 회복 |

---

## 4. 결과

- **장점**:
  - Dreaming 후보 문맥 중복 제거 및 대형 문서 섹션 스코핑으로 일상 증분 갱신의 입력 토큰을 안정적으로 통제.
  - 패치가 쌓인 문서를 연결된 원문 청크 근거만으로 안전하게 재정돈하면서 출처 무결성과 사람 승인 원칙(`AGENTS.md` §7.2~§7.5)을 그대로 유지.
- **트레이드오프**:
  - Compaction은 문서 전체를 재작성하므로 기준 버전이 바뀌면(`base_version_id` 불일치) 문장 단위 병합 대신 `409`로 거절하고 재실행해야 한다.
  - 연결된 원문 청크가 0건인 문서(사용자가 모든 출처 마커를 지운 경우)는 출처 검증이 불가능하므로 `400 INVALID`로 Compaction을 시작하지 않는다.
