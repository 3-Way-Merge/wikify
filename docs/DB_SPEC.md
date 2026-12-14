# DB 명세서 (`docs/DB_SPEC.md`)

> 원본 산출물: `docs/LLM_Wiki_프로젝트산출물_12월20일계획_v2.xlsx` (`6. DB모델링`, `7. DB명세서` 기준)
> 단일 진실 공급원(SoT)인 PostgreSQL 16의 **총 13개 테이블** 명세입니다. 모델은 앱별로 나눠 둡니다(`docs/SPEC.md` §6.1): 1~4번은 `backend/collector/models.py`, 5~10번과 12·13번은 `backend/wiki/models.py`, 11번은 `backend/search_rag/models.py`. Day 1(T02)의 최초 작성과 통합 마이그레이션은 홍석진(팀원 2)이 수행합니다.

## 공통 DB 규칙
- **PK**: 전 테이블 `UUID`
- **시간**: 전 테이블 `TIMESTAMPTZ` (UTC 저장/전송, 프론트엔드만 KST 변환)
- **불변 테이블**: `source_version`, `wiki_version`은 절대 `UPDATE` 금지 (변경 시 항상 새 `version_no` 추가)
- **Elasticsearch 별도 관리**: 최신 `wiki_page` 소제목(H2/H3) 단위 텍스트(Nori) + 임베딩 벡터(`dense_vector`) 인덱스 필드는 `docs/SPEC.md` §6.2, 매핑 JSON은 `docs/contracts/`로 관리

---

## 1. `topic` *(MVP 3 · 관심 토픽 자동 수집)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 관심 토픽 식별자 |
| `keyword` | `VARCHAR(120)` | NO | - | `UNIQUE(keyword, channel)` |
| `channel` | `VARCHAR(24)` | NO | - | `news`, `rss`, `arxiv` (지연 시 1채널 축소 가능) |
| `exclude_rules` | `TEXT` | YES | - | 제외 조건 프롬프트 (LLM 신규성 필터링 주입) |
| `is_active` | `BOOLEAN` | NO | - | 기본 `true` |
| `created_at` | `TIMESTAMPTZ` | NO | - | UTC 저장 |

## 2. `source_document` *(원문 문서 · RawDocument)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 원문 문서 식별자 |
| `topic_id` | `UUID` | YES | FK | `topic.id` (수동 입력 시 NULL) |
| `source_type` | `VARCHAR(24)` | NO | - | `notion`, `url`, `pdf`, `text`, `topic_auto`, `local_file` (`local_file`: 허용 폴더의 Markdown 파일, `docs/SPEC.md` §7.1. 선택지만 더하는 `AlterField` 마이그레이션이고 열 타입과 기존 행은 그대로) |
| `external_id` | `VARCHAR(255)` | NO | - | Notion 32자리 소문자 hex 페이지 ID, 정규화 URL(scheme/host 소문자·fragment 제거·255자 초과 거절), 또는 단발 해시 ID(`text:<SHA-256>`, `pdf:<SHA-256>`; 단발 text/pdf 수정본은 새 문서로 생성, 동일 문서 새 버전 `v2`는 `notion`·`url` 기준), 또는 로컬 파일 ID(`local:` + `sha256("<폴더 ID>/<relative_path>")` 소문자 hex, 70자 고정. `relative_path`는 허용 루트 기준 POSIX `/` 구분·NFC 정규화 상대 경로. 정체성이 내용이 아니라 경로라서 내용이 바뀌면 같은 문서의 새 버전, 절대 경로는 넣지 않음) · `UNIQUE(source_type, external_id)` |
| `title` | `TEXT` | NO | - | 원문 제목 |
| `original_url` | `TEXT` | YES | - | 원본 Notion/뉴스/논문 URL (스니펫 팝오버 링크) |
| `collected_at` | `TIMESTAMPTZ` | NO | - | 최초 수집 시각 (UTC) |

## 3. `source_version` *(불변 원문 버전 · UPDATE 금지)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 불변 원문 버전 ID |
| `document_id` | `UUID` | NO | FK | `source_document.id` |
| `version_no` | `INTEGER` | NO | - | `UNIQUE(document_id, version_no)` |
| `content_hash` | `VARCHAR(64)` | NO | - | LF(`\n`) 정규화(CRLF·단독 CR → LF, 임의 trim/공백 축약 없음) 후 UTF-8 SHA-256 해시 · `UNIQUE(document_id, content_hash)` |
| `body_md` | `TEXT` | NO | - | 수집 당시 Markdown 스냅샷 (UPDATE 금지) |
| `metadata_json` | `JSONB` | YES | - | 원천 블록 정보 및 로컬 이미지 경로 (**API 토큰 등 자격정보 절대 제외**) |
| `created_at` | `TIMESTAMPTZ` | NO | - | 버전 생성 시각 (UTC) |

## 4. `source_chunk` *(인용 가능한 원문 구간)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 인용 가능한 원문 구간 ID |
| `source_version_id` | `UUID` | NO | FK | `source_version.id` |
| `locator` | `VARCHAR(255)` | NO | - | Notion 블록 ID 또는 문단·페이지 위치 · `UNIQUE(source_version_id, locator)` |
| `body_text` | `TEXT` | NO | - | 출처 코드 검증·스니펫 표시용 원문 |
| `ordinal` | `INTEGER` | NO | - | 본문 내 구간 순서 |

## 5. `wiki_schema` *(정리 규칙 버전)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 정리 규칙 버전 ID |
| `name` | `VARCHAR(100)` | NO | - | 스키마명 (이슈 브리핑·논문 리서치·개념 위키·커스텀 등) |
| `mode` | `VARCHAR(16)` | NO | - | `preset` 또는 `chat` |
| `revision` | `INTEGER` | NO | - | 규칙 개정 번호 |
| `rules_json` | `JSONB` | NO | - | 분류 기준, 카테고리, 목차, 질문 보존, 문서 간 관계 유형 등 규칙. 키 구조는 `docs/SPEC.md` §8.3 |
| `created_at` | `TIMESTAMPTZ` | NO | - | 생성 시각 (UTC) |

## 6. `wiki_page` *(개념별 위키 문서)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 위키 문서 식별자 |
| `slug` | `VARCHAR(255)` | NO | - | 문서 URL·`[[내부링크]]` 키 · `UNIQUE` · 생성 후 변경 금지(`docs/SPEC.md` §8.1) |
| `title` | `TEXT` | NO | - | 개념·토픽 제목 |
| `current_version_no` | `INTEGER` | NO | - | 현재 활성 위키 버전 번호 (`wiki_version`과 일치) |
| `user_edited` | `BOOLEAN` | NO | - | 기본 `false`, `true`이면 Dreaming 자동 덮어쓰기 차단(Proposal 강제) |
| `updated_at` | `TIMESTAMPTZ` | NO | - | 최근 갱신 시각 (UTC) |

## 7. `wiki_version` *(불변 위키 버전 이력 · UPDATE 금지)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 위키 버전 식별자 |
| `wiki_page_id` | `UUID` | NO | FK | `wiki_page.id` |
| `schema_id` | `UUID` | NO | FK | `wiki_schema.id` |
| `version_no` | `INTEGER` | NO | - | `UNIQUE(wiki_page_id, version_no)` |
| `body_md` | `TEXT` | NO | - | 렌더링·편집용 Markdown 본문 (ES 소제목 단위 색인 원천) |
| `sentences_json` | `JSONB` | NO | - | 본문 출처 마커 `[n]`과 1:1로 대응하는 출처 단위 목록(`s{n}`, 규약은 `docs/SPEC.md` §8.1). 문장 ID, 본문, 작성 주체(`user_edited`) — LLM 문장은 출처 필수. 구조: `[{"sentence_id": "s1", "text": "...", "user_edited": false}]` (출처는 `wiki_citation`이 가진다) |
| `change_summary` | `TEXT` | YES | - | 변경 요약 (모닝 브리핑·이슈 타임라인 표시) |
| `author_type` | `VARCHAR(16)` | NO | - | `llm`, `user`, `proposal_accept`, `rollback` |
| `metadata_json` | `JSONB` | NO | - | 기본 `{}`. 태그·추출 링크·미해소 질문(`open_questions`) 등 확장 속성 슬롯 (**API 토큰 등 자격정보 절대 제외**). MVP 1~3에서는 `category`(`docs/SPEC.md` §8.1)만 저장하고, 없으면 빈 객체. `source_version.metadata_json`과 이름을 맞춤 |
| `created_at` | `TIMESTAMPTZ` | NO | - | 버전 생성 시각 (UTC) |

## 8. `wiki_citation` *(문장-원문 출처 매핑)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 출처 매핑 ID |
| `wiki_version_id` | `UUID` | NO | FK | `wiki_version.id` |
| `sentence_id` | `VARCHAR(64)` | NO | - | `sentences_json` 내 문장 ID 존재 검증 |
| `source_chunk_id` | `UUID` | NO | FK | `source_chunk.id` |
| `quote_text` | `TEXT` | NO | - | `source_chunk.body_text` 일치 코드 검증 및 스니펫용 인용문 |

## 9. `proposal` *(Dreaming 변경 제안)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 변경 제안 ID |
| `wiki_page_id` | `UUID` | NO | FK | `wiki_page.id` |
| `base_version_id` | `UUID` | NO | FK | `wiki_version.id` (제안 생성 기준 버전) |
| `reason` | `VARCHAR(24)` | NO | - | `conflict`, `delete`, `user_edited` |
| `candidate_json` | `JSONB` | NO | - | 기존 문장, 제안 변경안, 근거 출처 목록. 구조: `{"before_text": "...", "after_text": "...", "citations": [{"source_chunk_id": "...", "quote_text": "..."}], "op": "add\|replace\|delete", "sentence_id": "s2", "section_title": "...", "change_summary": "...", "source_version_id": "..."}`. `op`·`sentence_id`(add는 `null`)·`section_title`·`change_summary`는 수락 시 반영 위치와 새 버전 요약에 쓰고, `source_version_id`는 제안을 만든 원문 버전(Dreaming 처리 기록)입니다(`docs/SPEC.md` §8.2, §8.4). `add`의 `before_text`와 `delete`의 `after_text`는 빈 문자열 |
| `status` | `VARCHAR(16)` | NO | - | `pending`, `accepted`, `rejected` (수락 시 대상 문장이 제안 당시와 같은지 재검증 + ES 재색인) |

## 10. `job` *(비동기 작업 상태 · `job_id` 폴링)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 비동기 작업 ID (`job_id`) |
| `job_type` | `VARCHAR(24)` | NO | - | `collect`, `compile`, `dreaming`, `reindex`, `topic` |
| `input_hash` | `VARCHAR(64)` | NO | - | 입력·규칙·모델 기반 중복 방지 키 |
| `status` | `VARCHAR(16)` | NO | - | `queued`, `running`, `succeeded`, `failed` |
| `result_summary` | `JSONB` | YES | - | 읽은 원문 수, 보강 수, 제안 수 집계 (모닝 브리핑 데이터 소스). 수집: `{"documents_collected", "versions_created", "source_document_ids"}`, 로컬 폴더 수집(`docs/SPEC.md` §7.1): 위 세 키에 `{"folder_id", "counts", "limit_reached", "issues", "issues_truncated"}`를 더함 (`counts`는 `{"scanned", "created", "updated", "unchanged", "restored_unsupported", "excluded", "failed"}`이고 `scanned`는 나머지 여섯의 합. 앞의 세 키는 이번 Job이 새 원문 버전을 만든 문서만 셈: `source_document_ids`는 신규·변경 문서 ID를 `relative_path` 순서로, `documents_collected`·`versions_created`는 `created + updated`. `issues`는 제외·실패·복원(미지원) 항목만 `[{"relative_path", "outcome", "reason"}]`로 `relative_path` 순서 최대 100개, 넘치면 `issues_truncated: true`. `outcome`은 `excluded`·`failed`·`restored_unsupported`, `reason`은 분류 규칙의 사유 코드. `limit_reached`는 사유 `scan_limit`이 하나라도 있으면 `true`. 절대 경로와 파일 본문은 넣지 않음), 컴파일: `{"sources_read", "pages_created", "pages_updated", "wiki_page_ids", "failed_pages", "schema_id"}` (`wiki_page_ids`는 이번 결과 문서 전체, `failed_pages`는 `[{"slug", "error_code"}]`), Dreaming: `{"sources_read", "pages_created", "pages_updated", "proposals_created", "source_version_ids", "failed_source_version_ids", "wiki_version_ids", "schema_id"}` (`source_version_ids`는 처리를 마친 원문 버전, `wiki_version_ids`는 자동 반영으로 만든 버전), 재색인: `{"reindexed", "failed", "embedding_model"}` (`failed`는 `"slug: 예외 종류"` 문자열 배열, `embedding_model`은 색인에 쓴 임베딩 모델 또는 `null`) |
| `error_message` | `TEXT` | YES | - | 실패 사유 코드·설명 (**토큰 등 자격정보 절대 제외**) |
| `started_at` | `TIMESTAMPTZ` | YES | - | 작업 시작 시각 (UTC) |
| `finished_at` | `TIMESTAMPTZ` | YES | - | 작업 종료 시각 (UTC) |
| `created_at` | `TIMESTAMPTZ` | NO | - | Job 생성(대기 시작) 시각 (UTC). 실행 전에 프로세스가 재시작돼 `queued`로 남은 Job을 가려내는 데 씀 |

## 11. `chat_log` *(RAG 챗봇 기록 & 검색 비교 평가)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 질문 기록 ID |
| `question` | `TEXT` | NO | - | 사용자 질문 |
| `answer` | `TEXT` | YES | - | 근거 기반 답변 (근거 부족 시 보류 안내) |
| `citations_json` | `JSONB` | YES | - | 위키 섹션 ID 및 원문 chunk 인용 목록 |
| `retrieval_mode` | `VARCHAR(16)` | NO | - | `keyword`, `vector`, `hybrid` |
| `latency_ms` | `INTEGER` | YES | - | 검색+응답 소요 시간(ms) |
| `created_at` | `TIMESTAMPTZ` | NO | - | 질문 시각 (UTC) |

## 12. `wiki_relation` *(문서 간 관계)*
`wiki_citation`처럼 위키 버전에 딸린 행입니다. 만든 뒤 `UPDATE`·`DELETE`하지 않고, 문서의 현재 관계는 현재 버전(`wiki_page.current_version_no`)의 행입니다. 유형의 의미와 저장 규칙은 `docs/SPEC.md` §8.1, §8.3이 기준입니다.

| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 관계 ID |
| `wiki_version_id` | `UUID` | NO | FK | `wiki_version.id` (관계를 가진 문서의 버전) |
| `target_page_id` | `UUID` | NO | FK | `wiki_page.id` (관계가 가리키는 문서) |
| `relation_type` | `VARCHAR(16)` | NO | - | `broader`, `prerequisite`, `contrasts` · `UNIQUE(wiki_version_id, target_page_id, relation_type)` |

## 13. `llm_credential` *(사용자가 연결한 LLM 공급자 · BYOK·구독 CLI)*
사용자가 연결한 LLM 공급자 하나가 한 행입니다(FR-21, `docs/SPEC.md` §5·§7.2, ADR 0002). 공급자마다 최대 1행이고, 같은 공급자를 다시 연결하면 키만 바꿉니다. 기본·라이트 모델은 연결 가운데 한 행씩이 맡습니다(`main_model`·`light_model`이 채워진 행이 전체에서 각각 하나). 연결·해제·모델 선택은 advisory lock(`llm_credential`) 안에서 합니다. 행이 없으면 서버 env(`LLM_API_KEY`)를 씁니다. 임베딩 모델은 저장하지 않고 연결된 공급자에서 정합니다(`backend/wiki/credentials.py`).

| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 연결 ID |
| `provider` | `VARCHAR(24)` | NO | UNIQUE | `openai`, `anthropic`, `gemini`, `gms`, `claude_cli`, `codex_cli` |
| `api_key_encrypted` | `TEXT` | YES | - | `FERNET_KEY`로 암호화한 키. 원문은 저장하지 않고, 이 값은 어떤 API 응답·로그·Job에도 내보내지 않음. 구독 CLI(`claude_cli`·`codex_cli`)는 키가 없어 `NULL` |
| `key_hint` | `VARCHAR(4)` | YES | - | 화면 표시용 끝 4자. 16자 미만 키는 `NULL` (자격 정보로 취급하지 않는 마스킹 값) |
| `listed_models` | `JSONB` | YES | - | 연결할 때 공급자의 모델 목록 API에서 불러온 채팅 모델 이름 배열. 목록 API가 없거나(GMS) 실패하면 `NULL`이고 코드 카탈로그를 씀 |
| `main_model` | `VARCHAR(100)` | YES | - | 이 연결이 기본 모델을 맡으면 그 모델. 전체에서 한 행만 채움 |
| `light_model` | `VARCHAR(100)` | YES | - | 이 연결이 라이트 모델을 맡으면 그 모델. 전체에서 한 행만 채움 |
| `created_at` | `TIMESTAMPTZ` | NO | - | 연결 시각 (UTC). 기본·라이트를 넘길 때 먼저 연결한 순서로 씀 |
| `updated_at` | `TIMESTAMPTZ` | NO | - | 마지막 변경(키 교체·모델 선택) 시각 (UTC) |
