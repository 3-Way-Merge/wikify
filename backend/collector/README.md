# `collector/` 인계 노트 (소유: 최수빈, MVP 1 추가 구현: 홍석진)

12/14 MVP 1 시연 일정을 맞추려고 홍석진이 아래 읽기 API와 Google 로그인을 더했습니다(AGENTS.md §2.4). 수집(Notion·URL·PDF·텍스트)과 원문 저장은 최수빈의 기존 구현 그대로입니다.

## 1. 이번에 더한 것

| 엔드포인트 | 위치 | 비고 |
| --- | --- | --- |
| `GET /api/sources/` | `views.SourceListView` | 등록순(`collected_at`, `id`), `latest_version_no`는 annotation(쿼리 수 일정) |
| `DELETE /api/sources/{source_document_id}/?orphans=hide\|purge` | `views.SourceDetailView`, `services.delete_source` | 미인용 원문은 행 삭제, 인용된 원문은 `archived_at` 숨김 + 관련 위키 재구성 제안 Job. 이 원문만 인용한 문서는 숨기거나 이력째 지움(`docs/SPEC.md` §4.4). 숨긴 원문은 목록에서 빠지고 다시 수집되지 않음 |
| `GET /api/chunks/{chunk_id}/` | `views.ChunkDetailView` | `version_collected_at` = 그 청크가 속한 `source_version.created_at` |
| `GET/POST /api/topics/`, `DELETE /api/topics/{topic_id}/` | `views.TopicListView`·`TopicDetailView`, `services.create_topic` | 같은 `(keyword, channel)`은 `409 DUPLICATE_TOPIC`(DB 제약으로 판정) |
| `POST /api/auth/google/` | `auth/views.py`, `auth/google.py` | 코드 교환 → id_token 클레임 확인 → 허용 이메일 확인 → 서명 토큰 발급 |
| Bearer 인증 클래스 | `auth/authentication.py` | `config/settings.py`의 `DEFAULT_AUTHENTICATION_CLASSES`에 `DevBypassAuthentication` 다음으로 연결 |

## 2. Google 로그인

- 흐름: 프론트엔드가 Google 인가 화면(`response_type=code`, `scope=openid email profile`)으로 보내고, `/auth/google/callback`에서 받은 `code`와 `redirect_uri`를 이 API로 넘깁니다. 백엔드는 `https://oauth2.googleapis.com/token`에서 코드를 바꾸고, 받은 id_token의 `iss`·`aud`·`exp`·`email_verified`를 확인합니다. 토큰 엔드포인트에서 TLS로 직접 받은 id_token이라 서명 검증은 하지 않습니다(OIDC Core 3.1.3.7).
- 허용 이메일: `AUTH_ALLOWED_EMAILS`(쉼표 구분). 비어 있으면 아무도 로그인하지 못합니다. 목록 밖 계정은 `403 FORBIDDEN`이고, 요청마다 다시 확인하므로 목록에서 빼면 기존 토큰도 바로 막힙니다.
- 토큰: `django.core.signing`으로 서명한 `{"uid": ...}`, 12시간(`ACCESS_TOKEN_TTL_SECONDS`). 새 의존성은 없습니다.
- 설정: `.env`에 `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `AUTH_ALLOWED_EMAILS`, `VITE_GOOGLE_OAUTH_CLIENT_ID`(앞 ID와 같은 값)를 적습니다. Google Cloud 콘솔 절차는 `.env.example`의 주석에 있습니다. 실제 Google로 끝까지 로그인해 본 적은 아직 없습니다(테스트는 Google 응답을 가짜로 바꿔 확인).
- `DEV_BYPASS_AUTH=true`면 지금처럼 `demo@local`로 통과합니다. `DJANGO_DEBUG=false`인데 켜져 있으면 서버가 기동하지 않습니다(`config/settings.py`). 그래서 운영 서버에서는 "데모 모드로 들어가기"를 쓸 수 없고 Google 로그인만 됩니다.

## 3. 남은 일 (2026-12-15 기준)

1. `POST /api/internal/topics/collect/`와 토픽 자동 수집(arXiv·RSS). 기존 `backend/dags/`(Airflow)는 로컬 단순화(Option C) 과정에서 제거했으며, 토픽 수집 실행은 추후 백엔드 서비스·내부 엔드포인트로 연결 예정. 토픽 등록·목록 화면(S08)은 동작합니다.
2. Notion 증분 수집(`last_edited`)·이미지 재조회.
3. `news` 채널: 모델 선택지에는 있지만 쓸 수 있는 소스가 정해지지 않았습니다. 팀이 빼기로 하면 모델 선택지·serializer·화면 select를 함께 바꿉니다.

## 4. 테스트

```bash
cd backend && pytest collector    # 읽기 API 16개, Google 로그인 16개 포함
```

## 5. 로컬 폴더 Markdown 수집 (Wikify 전환 Run 1, 12/14 홍석진)

허용된 로컬 폴더의 `.md`를 `local_file` 원문으로 가져옵니다. 계약의 기준은 `docs/SPEC.md` §7.1 "로컬 폴더 수집"(분류 규칙 1~16, 사유 코드, `result_summary`)과 §8.2(Dreaming 제외)이고, 실행 위치 결정은 `docs/adr/0004-local-first-execution.md`, 켜는 방법은 `infra/README.md` §1.1입니다.

### 5.1 위치

| 무엇 | 위치 |
| --- | --- |
| 스캔·분류·저장 엔진 | `ingest/local_folder.py` (`allowed_folders`, `get_folder`, `collect_local_folder`) |
| 엔드포인트 | `views.LocalFolderListView`(`GET /api/sources/local-folders/`), `views.LocalFolderCollectView`(`POST /api/sources/local/`), `services.start_local_folder_collect` |
| 설정 | `config/settings.py`의 `LOCAL_SOURCE_ROOTS`(`<폴더ID>=<컨테이너 안 절대 경로>`, 쉼표 구분, 비우면 꺼짐), `LOCAL_SOURCE_MAX_FILES=100`, `LOCAL_SOURCE_MAX_TOTAL_BYTES=20MiB`. 파일당 1MiB는 `ingest/extractors.MAX_TEXT_BYTES` |
| 모델 | `SourceDocument.SourceType.LOCAL_FILE`(`migrations/0002_source_type_local_file.py`) |
| Dreaming 연동 | `run_dreaming()`이 `LOCAL_SOURCE_ROOTS`에서 위키가 인용한(컴파일한) 문서의 파일만 재스캔(`mtime_ns`·`size` 선필터)하고, `select_sources()`도 그 문서만 포함 |
| 화면 | `frontend/src/components/SourceAddForm.vue`의 "로컬 폴더" 탭, `CitationInspector.vue`의 메타 줄(유형·버전) |
| 테스트 | `tests/test_local_folder_api.py`, `tests/test_local_folder_engine.py`, `wiki/tests/test_dreaming_local.py`, `wiki/tests/test_jobs.py`(Job 실행기의 결과 저장 실패·로그 경로 2개) |

### 5.2 계약 요약

- 클라이언트는 서버가 내려준 폴더 ID만 보냅니다. 등록되지 않은 ID, 경로 문자열, 꺼진 상태는 모두 `400 INVALID_SOURCE_INPUT`("등록되지 않은 로컬 폴더입니다.", `detail: {}`)이고 입력값을 되싣지 않습니다. 인증은 기본값(`DEFAULT_PERMISSION_CLASSES`)을 따릅니다.
- 가져오기는 `202` + 수집 Job입니다. `result_summary.counts`는 `scanned = created + updated + unchanged + restored_unsupported + excluded + failed`가 언제나 성립합니다. `source_document_ids`에는 이번 Job이 새 버전을 만든 문서만 들어가고, 화면은 이것을 컴파일 후보로 미리 고릅니다.
- **파일 정체성:** `external_id = "local:" + sha256("<폴더ID>/<NFC로 정규화한 상대 경로>")`. 파일 이름을 바꾸거나 옮기면 다른 문서가 됩니다. `mtime_ns`·`size`가 직전 버전과 같고 수정 후 1초 이상 지났으면 파일을 다시 읽지 않고 `unchanged`로 건너뛰며, 바뀌었으면 `content_hash`로 판정해 같은 문서에 새 `version_no`를 만듭니다(`ingest/storage.save_source_version` 재사용).
- **제외·실패:** 심볼릭 링크, UTF-8로 디코딩되지 않는 이름(`invalid_name`), 일반 파일이 아닌 항목, 숨김 파일·디렉터리, `.md`가 아닌 파일, 1MiB 초과, NFC 상대 경로가 같은 파일들(`name_conflict`), 스캔 상한 초과는 내용을 읽기 전에 "제외"합니다. 삭제해 숨긴 문서의 파일도 "제외"(`archived`)로 세고 새 버전을 만들지 않습니다. UTF-8이 아님, 빈 본문, 읽기·저장 오류는 "실패"입니다.
- **노출 금지:** 절대 경로와 파일 본문은 목록·가져오기 응답, `result_summary`, `error_message`, 오류 메시지, 로그 어디에도 싣지 않습니다. 항목은 상대 경로로만 가리킵니다. `original_url`은 `null`이고 `file://` 링크를 만들지 않습니다.
- **변경 감지와 Dreaming:** 가져오기는 컴파일 Job을 만들지 않고 LLM·임베딩을 부르지 않습니다. 단, 등록된 로컬 `.md` 폴더는 Dreaming 실행 시 기본적으로 변경 감지(재스캔)되고 `archived`가 아닌 `local_file` 버전은 `select_sources()`와 Compaction 리매핑에 포함됩니다.

### 5.3 정해 둔 한계 (Run 2 이후)

1. **복원 미지원:** 파일을 예전 내용으로 되돌리면(A → B → A) 새 버전을 만들지 않고 `restored_unsupported`로 세기만 합니다. DB의 최신 버전은 B로 남아 로컬 파일과 다를 수 있고, 화면에 그 안내가 나옵니다(코드의 `shortcut:` 주석). 같은 내용의 버전을 재사용하고 현재 버전을 `SourceDocument`에서 가리키는 구조는 Run 2의 과제입니다(`docs/PLAN.md` §5.4).
2. **상한:** 상한은 정렬된 상대 경로 순서로 적용되어 같은 폴더에서는 언제나 같은 파일이 빠집니다. 재스캔해도 상한 뒤의 파일은 계속 빠지고, 이미 수집한 파일도 앞쪽에 새 파일이 생기면 상한에 걸려 갱신되지 않습니다(12/14 구현 후 기준선에서 `bulk/` 아래 101개를 넣자 기존 `rag-notes.md`·`tokenizer.md`가 `scan_limit`으로 제외됨). 증분 동기화는 Run 2의 과제입니다.
3. **목록 첫 페이지 50건:** 원문 화면은 `GET /api/sources/`의 첫 페이지 50건만 읽습니다(`SourcesView.vue`의 `shortcut:` 주석). 원문이 50건을 넘으면 새로 가져온 로컬 문서가 자리표시 제목 "로컬 문서"(버전 `-`)로 남고, 새로 고침한 뒤에는 목록 머리의 건수도 "50건"으로 보입니다(같은 기준선에서 원문 108건일 때 재현).
4. **Dreaming 연동 (M9.5 해소):** 등록된 로컬 `.md` 폴더는 Dreaming 시 기본적으로 재스캔·증분 처리되며 숨긴(`archived`) 문서만 제외됩니다.
5. **UTF-8이 아닌 파일 이름(Linux 호스트):** 해결됨. 그런 이름은 규칙 2(`invalid_name`)로 제외하고 디렉터리면 안으로 내려가지 않으며, `issues`에는 깨진 바이트를 U+FFFD로 바꿔 싣습니다. 공용 Job 실행기(`wiki/jobs.py`의 `_run`)는 결과 저장 예외도 `failed`로 끝내 `running`으로 남기지 않습니다. 남은 일: macOS(APFS)는 그런 이름을 만들 수 없어 테스트는 `os.scandir`를 바꿔 확인했고, 실제 Linux 파일 시스템에서는 확인하지 않았습니다.
6. **NFC/NFD 이름 충돌:** 파일끼리는 해결됨. NFC 상대 경로가 같은 파일은 규칙 7(`name_conflict`)로 정렬·상한보다 먼저 모두 제외하고, 이미 수집된 문서와 버전은 바꾸지 않습니다. 남은 일: 파일과 디렉터리가 NFC로 같은 이름이 되는 경우는 규칙 7(파일끼리) 밖이라 다루지 않습니다. 실제 Linux 파일 시스템의 NFC·NFD 쌍둥이 파일로는 확인하지 않았습니다(테스트는 `os.scandir`를 바꿔 흉내 냄).
7. **디렉터리 교체 경쟁:** 스캔 중 디렉터리를 심볼릭 링크로 바꾸는 경쟁은 `realpath`·`samestat` 확인으로 좁힐 뿐 막지는 못합니다. 경쟁에 이기면 허용 루트 밖의 파일을 읽을 수 있습니다. 마운트의 `:ro`는 쓰기만 막고 이 읽기는 막지 못합니다.

### 5.4 담당자 검토 항목

**최수빈 (`collector/`, `infra/`)**

- [ ] `ingest/local_folder.py`의 분류 규칙과 사유 코드가 `docs/SPEC.md` §7.1 표와 맞는지
- [ ] 파일 정체성 규칙(폴더 ID + NFC 상대 경로)과 이름 변경 시 새 문서가 되는 동작을 받아들일지
- [ ] 위 5.3의 남은 일(비 UTF-8 이름의 실제 Linux 확인, 파일과 디렉터리의 NFC 충돌, 디렉터리 교체 경쟁)을 언제 고칠지
- [ ] `infra/docker-compose.yml`의 `${WIKIFY_INBOX_DIR:-../wikify/inbox}:/data/wikify/inbox:ro` 마운트와 `.env.example`의 `LOCAL_SOURCE_ROOTS`·`WIKIFY_INBOX_DIR` 설명, `.gitignore`의 `/wikify/`
- [ ] 운영 compose(T20)에는 이 마운트와 설정을 넣지 않는지(로컬 실행 전용)

**김혜현 (`frontend/`)**

- [ ] `SourceAddForm.vue`가 로컬 폴더 탭을 더해 289줄이 되었습니다(200줄 기준 초과). 탭별 컴포넌트로 나눌지
- [ ] 탭 순서 `[Notion][URL][PDF][텍스트][로컬 폴더]`, 결과 수 문구, 복원·상한 안내 문구
- [ ] `CitationInspector.vue`의 `TYPE_LABEL`이 `SourcesView.vue`와 같은 값을 따로 둡니다. 세 번째 사용처가 생기면 공용 모듈로 뺄지
- [ ] 위 5.3의 3(목록 첫 페이지 50건) 해결 방식
- [ ] 출처 패널의 "원문 구간을 불러오는 중입니다."가 live 영역 밖에 있고, 청크 조회 실패가 화면에 알려지지 않고 인용문만 보입니다(기존 동작, Run 1 접근성 확인에서 발견)
- [ ] 한 번에 많은 파일을 가져오면 화면이 그 문서들을 모두 컴파일 후보로 미리 고릅니다(101개 가져오기에서 100건 선택). 사용자가 버튼을 눌러야 컴파일되지만, 대량 선택을 그대로 둘지

### 5.5 테스트

```bash
cd backend && pytest collector/tests/test_local_folder_api.py collector/tests/test_local_folder_engine.py wiki/tests/test_dreaming_local.py   # 37개
cd backend && pytest wiki/tests/test_jobs.py   # 이 Run이 더한 2개 포함. 이 Run이 더한 테스트는 모두 39개(전체 598 = 559 + 39)
```

## 6. M8 Notion 선택 수집

동기 POST /api/sources/notion/preview/는 60초 안에 루트 포함 깊이 0~3(개수 상한 없음), `child_page`·`child_database` 행의 페이지 메타데이터만 돌려준다. Job과 원문을 저장하지 않는다. POST /api/sources/notion/에 selected_page_ids를 주면 해당 페이지만 수집한다. 빈 배열·null은 거절하고 생략 시 기존 재귀 수집을 유지한다(`child_database` 속성 표는 부모 페이지 본문·청크로 포함하고, 본문·하위 페이지 없는 단순 DB 행은 별도 원문으로 분리하지 않음). 미변경 스킵은 services.py의 수정 분·동기화 블록·이미지·DB 블록 조건을 따른다. Notion API 요청은 ingest/notion.py의 `_notion_request` 한 곳을 거쳐 프로세스 공용 간격(0.38초)과 429 재시도를 따른다(docs/SPEC.md §4.5).
