# DB 명세서 (`docs/DB_SPEC.md`)

단일 진실 공급원(SoT)의 **총 11개 테이블** 명세입니다. 기본 SoT는 **SQLite 3**(WAL, `DB=sqlite`, 파일 하나)이고 비교·개발용으로 **PostgreSQL 16**(`DB=postgres`)을 씁니다. 같은 Django 모델·마이그레이션을 쓰며 타입은 PostgreSQL 기준으로 적습니다(SQLite는 `UUID`를 `char(32)`, `TIMESTAMPTZ`를 ISO 8601 UTC 문자열, `JSONB`를 JSON 텍스트로 저장).
- `collector` (`backend/collector/models.py`): `topic`, `source_document`, `source_version`, `source_chunk` (1~4)
- `wiki` (`backend/wiki/models.py`): `wiki_schema`, `wiki_page`, `wiki_version`, `wiki_citation`, `proposal`, `job` (5~10)
- `search_rag` (`backend/search_rag/models.py`): `chat_log` (11)

## 공통 DB 규칙
- **PK**: 전 테이블 `UUID`
- **시간**: 전 테이블 `TIMESTAMPTZ` (UTC 저장/전송, 프론트엔드만 KST 변환)
- **불변 테이블**: `source_version`, `wiki_version`, `wiki_citation`은 `UPDATE` 금지(변경 시 항상 새 `version_no` 추가). `wiki_version`·`wiki_citation` 행은 자동 경로(컴파일·Dreaming·Compaction)에서 지우지 않고, 사용자가 명시적으로 요청한 삭제(원문 완전 삭제, 전체 초기화)에서만 지웁니다(`AGENTS.md` §6.2)
- **원문 삭제**: 어떤 `wiki_citation`도 가리키지 않는 원문만 `source_chunk` → `source_version` → `source_document` 순으로 행을 지웁니다. 인용된 원문과 토픽이 모은 글(`topic_auto`)은 `source_document.archived_at`으로 숨기고 버전·청크·인용 행은 그대로 둡니다(`docs/SPEC.md` §4.4).
- **완전 삭제(유일한 이력 삭제)**: 원문 삭제에서 `orphans=purge`를 고르면 그 원문만 인용한 문서를 `proposal` → `wiki_citation` → `wiki_version` → `wiki_page` 순으로 지우고, 그 문서를 인용한 `chat_log`도 지웁니다. 그 뒤 이 원문과 지운 문서의 이력이 인용하던 숨긴 원문 중 가리키는 `wiki_citation`이 없는 원문은 원문 행과 그 원문을 인용한 `proposal`(상태 무관)도 지웁니다. SQLite는 완전 삭제 뒤 `VACUUM`과 `wal_checkpoint(TRUNCATE)`로 지운 행의 사본을 파일에서 없앱니다(`docs/SPEC.md` §4.4).
- **쓰기 잠금**: PostgreSQL은 행 잠금(`select_for_update`)과 `pg_advisory_xact_lock`, SQLite는 모든 쓰기 트랜잭션을 `BEGIN IMMEDIATE`로 시작해 DB 쓰기 잠금으로 직렬화합니다(SQLite는 `select_for_update`를 무시하므로 이것이 `409` 동시 편집 보호와 Job 중복 방지를 맡습니다).
- **검색 색인 별도 관리**: 최신 `wiki_page` 소제목(H2/H3) 단위 색인(SQLite `search.sqlite3` FTS5 + 768차원 float32 BLOB 기본, 또는 ES Nori + `dense_vector`)은 SoT에서 언제든 재구축 가능한 파생 저장소입니다(`docs/SPEC.md` §3).

---

## 1. `topic` *(MVP 3 · 관심 토픽 자동 수집)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 관심 토픽 식별자 |
| `keyword` | `VARCHAR(120)` | NO | - | `UNIQUE(keyword, channel)` |
| `channel` | `VARCHAR(24)` | NO | - | `news`, `rss`, `arxiv` |
| `exclude_rules` | `TEXT` | YES | - | 제외 단어(쉼표·줄바꿈 구분). 제목·요약에 들어 있는 글은 수집하지 않음 |
| `feed_url` | `TEXT` | YES | - | `rss` 채널의 피드 주소(http/https, 필수). 다른 채널은 NULL (키워드로 피드를 만듦) |
| `is_active` | `BOOLEAN` | NO | - | 기본 `true` |
| `created_at` | `TIMESTAMPTZ` | NO | - | UTC 저장 |
| `last_collected_at` | `TIMESTAMPTZ` | YES | - | 마지막으로 성공한 수집의 시작 시각. 다음 수집은 이 시각 7일 전 이후 글까지 새 글로 봄 (`docs/SPEC.md` §4.6) |

## 2. `source_document` *(원문 문서 · Bronze)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 원문 문서 식별자 |
| `topic_id` | `UUID` | YES | FK | `topic.id` (수동 입력 시 NULL) |
| `source_type` | `VARCHAR(24)` | NO | - | `notion`, `url`, `pdf`, `text`, `topic_auto`, `local_file` |
| `external_id` | `VARCHAR(255)` | NO | - | Notion hex ID, 정규화 URL, `text:`/`pdf:` SHA-256, `local:` 경로 해시, `topic_auto`의 `arxiv:<버전 뗀 id>`·정규화 링크(255자 초과 시 `sha256:` 해시) · `UNIQUE(source_type, external_id)` |
| `title` | `TEXT` | NO | - | 원문 제목 |
| `original_url` | `TEXT` | YES | - | 원본 URL (`local_file`·`text`는 NULL 가능) |
| `collected_at` | `TIMESTAMPTZ` | NO | - | 최초 수집 시각 (UTC) |
| `archived_at` | `TIMESTAMPTZ` | YES | - | 사용자가 삭제한 시각. 위키가 인용한 원문과 토픽이 모은 글은 행을 지우지 않고 이 값으로 숨김 (`docs/SPEC.md` §4.4) |

## 3. `source_version` *(불변 원문 버전 · UPDATE 금지)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 불변 원문 버전 ID |
| `document_id` | `UUID` | NO | FK | `source_document.id` |
| `version_no` | `INTEGER` | NO | - | `UNIQUE(document_id, version_no)` |
| `content_hash` | `VARCHAR(64)` | NO | - | LF(`\n`) 정규화 UTF-8 SHA-256 해시 · `UNIQUE(document_id, content_hash)` |
| `body_md` | `TEXT` | NO | - | 수집 당시 Markdown 스냅샷 |
| `metadata_json` | `JSONB` | YES | - | 블록 메타데이터 및 로컬 이미지 경로 (**자격정보 금지**) |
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
| `name` | `VARCHAR(100)` | NO | - | 스키마명 (`개념 위키`, `논문 리서치`, `이슈 브리핑` 등) |
| `mode` | `VARCHAR(16)` | NO | - | `preset` 또는 `chat` |
| `revision` | `INTEGER` | NO | - | 규칙 개정 번호 |
| `rules_json` | `JSONB` | NO | - | `classification_criteria`, `categories`, `sections`, `preserve_questions`, `summary_depth`(`concise`·`balanced`·`detailed`·`enriched`), `section_mode`, `focus_keywords` (`wiki/schema/rules.py`, 마지막 3개는 선택 키로 없으면 기본값) |
| `created_at` | `TIMESTAMPTZ` | NO | - | 생성 시각 (UTC) |

## 6. `wiki_page` *(개념별 위키 문서 · Gold)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 위키 문서 식별자 |
| `slug` | `VARCHAR(255)` | NO | - | 문서 URL·`[[내부링크]]` 키 · `UNIQUE` · 생성 후 변경 금지 |
| `title` | `TEXT` | NO | - | 개념·토픽 제목 |
| `current_version_no` | `INTEGER` | NO | - | 현재 활성 위키 버전 번호 (`wiki_version`과 일치) |
| `user_edited` | `BOOLEAN` | NO | - | 기본 `false`, 직접 편집하면 `true`(문서 표시). 본문이 있는 `true` 문서는 컴파일이 덮어쓰지 않고, 숨긴 문서를 되살리면 `false`로 돌아감. Dreaming 보호는 `sentences_json`의 문장별 `user_edited`로 판단 |
| `updated_at` | `TIMESTAMPTZ` | NO | - | 최근 갱신 시각 (UTC) |

## 7. `wiki_version` *(불변 위키 버전 이력 · UPDATE 금지 · 삭제는 사용자 요청만)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 위키 버전 식별자 |
| `wiki_page_id` | `UUID` | NO | FK | `wiki_page.id` |
| `schema_id` | `UUID` | NO | FK | `wiki_schema.id` |
| `version_no` | `INTEGER` | NO | - | `UNIQUE(wiki_page_id, version_no)` |
| `body_md` | `TEXT` | NO | - | 렌더링·편집·ES 섹션 색인 원천 Markdown 본문 |
| `sentences_json` | `JSONB` | NO | - | 본문 출처 마커 `[^n]`과 대응하는 `[{"sentence_id": "s1", "text": "...", "user_edited": false}]`. `user_edited=true` 문장은 Dreaming이 바꾸거나 지우지 않고(`user_edited` 제안) Compaction이 글자 그대로 보존 |
| `change_summary` | `TEXT` | YES | - | 변경 요약 |
| `author_type` | `VARCHAR(16)` | NO | - | `llm`, `user`, `proposal_accept`, `rollback` |
| `metadata_json` | `JSONB` | NO | - | 기본 `{}`. `category`, `compacted_version`, 버전 당시 제목 `title`(롤백이 되돌림, 이 키 전 버전에는 없음), Dreaming이 근거를 잃어 숨긴 버전의 `dreaming_orphan: true`·`source_title`, `summary_depth=enriched`의 원문 밖 보충 `supplement_md`(출처 검증·색인 대상 아님, 빈 본문 버전에는 없음) 저장 |
| `created_at` | `TIMESTAMPTZ` | NO | - | 버전 생성 시각 (UTC) |

## 8. `wiki_citation` *(문장-원문 출처 매핑 · 불변)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 출처 매핑 ID |
| `wiki_version_id` | `UUID` | NO | FK | `wiki_version.id` |
| `sentence_id` | `VARCHAR(64)` | NO | - | `sentences_json` 내 문장 ID |
| `source_chunk_id` | `UUID` | NO | FK | `source_chunk.id` |
| `quote_text` | `TEXT` | NO | - | `source_chunk.body_text` 일치 코드 검증 및 스니펫용 인용문 |

## 9. `proposal` *(Dreaming · Compaction 변경 제안)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 변경 제안 ID |
| `wiki_page_id` | `UUID` | NO | FK | `wiki_page.id` |
| `base_version_id` | `UUID` | NO | FK | `wiki_version.id` |
| `reason` | `VARCHAR(24)` | NO | - | `conflict`, `delete`, `user_edited`, `compaction` |
| `candidate_json` | `JSONB` | NO | - | `wiki/proposals.py` Pydantic v2 discriminated union (`op` 기준 분기):<br>• `SentencePatchCandidate` (`op: "add" \| "replace" \| "delete"`): `before_text`, `after_text`, `citations`, `sentence_id`, `section_title`, `change_summary`, `source_version_id`<br>• `CompactionCandidate` (`op: "compact"`): `before_body_md`, `after_body_md`, `sentences`, `citations`, `metadata`, `schema_id`, `change_summary`, `versions_since_compaction` |
| `status` | `VARCHAR(16)` | NO | - | `pending`, `accepted`, `rejected` |

## 10. `job` *(비동기 작업 상태 · `job_id` 폴링)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 비동기 작업 ID (`job_id`) |
| `job_type` | `VARCHAR(24)` | NO | - | `collect`, `compile`, `dreaming`, `compact`, `reindex`, `topic` |
| `input_hash` | `VARCHAR(64)` | NO | - | 중복 실행 방지 키 (PG `advisory_xact_lock`, SQLite `BEGIN IMMEDIATE`) |
| `status` | `VARCHAR(16)` | NO | - | `queued`, `running`, `succeeded`, `failed` |
| `result_summary` | `JSONB` | YES | - | 작업별 완료 요약 (`sources_read`, `pages_created`, `pages_updated`, `proposals_created`, `proposal_id`, 원문 삭제 재구성의 `wiki_page_ids`·`failed_pages`, 토픽 수집의 `topics`·`topics_failed`·`files` 등). 조사 초안은 `stage="research_draft"`, `draft_id`, `web_search_requested`, `web_search_used`, `sources_count`만 저장하며 본문·제목·입력 topic·URL은 저장하지 않음(`SPEC.md` §4.7) |
| `error_message` | `TEXT` | YES | - | `<CODE>: <default_detail>` 형식 (**자격정보 금지**) |
| `started_at` | `TIMESTAMPTZ` | YES | - | 작업 시작 시각 (UTC) |
| `finished_at` | `TIMESTAMPTZ` | YES | - | 작업 종료 시각 (UTC) |
| `created_at` | `TIMESTAMPTZ` | NO | - | Job 생성 시각 (UTC) |

## 11. `chat_log` *(RAG 챗봇 기록 & 검색 평가)*
| 컬럼명 | 타입 | Null | Key | 제약 · 비고 |
| --- | --- | --- | --- | --- |
| `id` | `UUID` | NO | PK | 질문 기록 ID |
| `question` | `TEXT` | NO | - | 사용자 질문 |
| `answer` | `TEXT` | YES | - | 근거 기반 답변 (근거 부족 시 `"현재 위키에서 근거를 찾지 못했습니다."`) |
| `citations_json` | `JSONB` | YES | - | 위키 섹션 ID 및 원문 chunk 인용 목록 |
| `retrieval_mode` | `VARCHAR(16)` | NO | - | `keyword`, `vector`, `hybrid` |
| `latency_ms` | `INTEGER` | YES | - | 검색+응답 소요 시간(ms) |
| `created_at` | `TIMESTAMPTZ` | NO | - | 질문 시각 (UTC) |
| `session_id` | `UUID` | YES | - | 대화 세션 표시(요청의 `session_id`). 세션 테이블·FK 없음 |

### M8 JSON 확장

Notion 신규 버전의 metadata_json.first_paragraph_ordinal은 첫 일반 문단 청크 순서이며 없으면 null이다. 선택 수집 Job은 기존 요약에 pages(각 page_id, source_document_id, source_version_id)와 skipped_page_ids를 더한다. Notion 수집 Job은 선택·재귀 모두 저장하지 못한 페이지의 failed_page_ids(없으면 빈 배열)를 더한다. 미리보기는 Job을 생성하지 않는다.

추천은 compile Job의 result_summary.stage가 recommend이며 rules_json은 사용자 확정 전 초안이다. categories.name의 계층 경로는 ` / `로 구분한다.
