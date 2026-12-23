# `collector/` 모듈 안내

수집(Notion·URL·PDF·텍스트)과 원문 저장은 최수빈의 구현에서 시작했습니다. 12/14 MVP 1 시연 때 홍석진이 아래 읽기 API와 Google 로그인을 더했고, MVP 3에서 토픽 수집(PR #89), Notion 풀페이지 DB와 이어 찾기(#92·#93), 매일 재조회(#95)가 들어왔습니다.

## 1. 이번에 더한 것

| 엔드포인트 | 위치 | 비고 |
| --- | --- | --- |
| `GET /api/sources/` | `views.SourceListView` | 등록순(`collected_at`, `id`), `latest_version_no`는 annotation(쿼리 수 일정) |
| `DELETE /api/sources/{source_document_id}/?orphans=hide\|purge` | `views.SourceDetailView`, `services.delete_source` | 미인용 원문은 행 삭제, 인용된 원문과 토픽이 모은 글은 `archived_at` 숨김 + 관련 위키 재구성 제안 Job. 이 원문만 인용한 문서는 숨기거나 이력째 지움(`docs/SPEC.md` §4.4). 숨긴 원문은 목록에서 빠지고 다시 수집되지 않음 |
| `GET /api/chunks/{chunk_id}/` | `views.ChunkDetailView` | `version_collected_at` = 그 청크가 속한 `source_version.created_at` |
| `GET/POST /api/topics/`, `DELETE /api/topics/{topic_id}/` | `views.TopicListView`·`TopicDetailView`, `services.create_topic` | 같은 `(keyword, channel)`은 `409 DUPLICATE_TOPIC`(DB 제약으로 판정). `rss`는 `feed_url`이 필수 |
| `POST /api/topics/collect/` | `views.TopicCollectView`, `topic/services.py` | 활성 토픽을 모두 수집하는 `topic` Job. 피드·중복·`.md` 사본 규칙은 `docs/SPEC.md` §4.6 |
| `POST /api/sources/research/` | `views.ResearchDraftView`, `ingest/research.py` | 채팅 주제 조사(URL·Wikipedia·DuckDuckGo·News RSS) 및 원문용 Markdown(`.md`) 초안 생성 `collect` Job (`docs/SPEC.md` §4.7) |
| `GET /api/sources/research/{draft_id}/` | `views.ResearchDraftDetailView`, `ingest/research.get_research_draft` | 인증된 생성 요청자만 메모리의 초안 조회(`Cache-Control: no-store`). 다른 사용자·만료·미존재는 `404` |
| `POST /api/auth/google/` | `auth/views.py`, `auth/google.py` | 코드 교환 → id_token 클레임 확인 → 허용 이메일 확인 → 서명 토큰 발급 |
| Bearer 인증 클래스 | `auth/authentication.py` | `config/settings.py`의 `DEFAULT_AUTHENTICATION_CLASSES`에 `DevBypassAuthentication` 다음으로 연결 |

## 2. Google 로그인

- 흐름: 프론트엔드가 Google 인가 화면(`response_type=code`, `scope=openid email profile`)으로 보내고, `/auth/google/callback`에서 받은 `code`와 `redirect_uri`를 이 API로 넘깁니다. 백엔드는 `https://oauth2.googleapis.com/token`에서 코드를 바꾸고, 받은 id_token의 `iss`·`aud`·`exp`·`email_verified`를 확인합니다. 토큰 엔드포인트에서 TLS로 직접 받은 id_token이라 서명 검증은 하지 않습니다(OIDC Core 3.1.3.7).
- 허용 이메일: `AUTH_ALLOWED_EMAILS`(쉼표 구분). 비어 있으면 아무도 로그인하지 못합니다. 목록 밖 계정은 `403 FORBIDDEN`이고, 요청마다 다시 확인하므로 목록에서 빼면 기존 토큰도 바로 막힙니다.
- 토큰: `django.core.signing`으로 서명한 `{"uid": ...}`, 12시간(`ACCESS_TOKEN_TTL_SECONDS`). 새 의존성은 없습니다.
- 설정: `.env`에 `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `AUTH_ALLOWED_EMAILS`, `VITE_GOOGLE_OAUTH_CLIENT_ID`(앞 ID와 같은 값)를 적습니다. Google Cloud 콘솔 절차는 `.env.example`의 주석에 있습니다. 실제 Google로 끝까지 로그인해 본 적은 아직 없습니다(테스트는 Google 응답을 가짜로 바꿔 확인).
- `DEV_BYPASS_AUTH=true`면 지금처럼 `demo@local`로 통과합니다. `DJANGO_DEBUG=false`인데 켜져 있으면 서버가 기동하지 않습니다(`config/settings.py`). 그래서 운영 서버에서는 "데모 모드로 들어가기"를 쓸 수 없고 Google 로그인만 됩니다.

## 3. 테스트

조사 초안은 요청자별 Job으로 격리하고, DB `Job.result_summary`에는 `stage`, `draft_id`, `web_search_requested`, `web_search_used`, `sources_count`만 남깁니다. 본문·제목·요약·topic·URL은 락으로 보호한 프로세스 메모리에 30분·최대 100개만 보관하며 조회·등록 시 만료 항목을 정리합니다. 상한이면 가장 오래된 초안을 버리고 프로세스 종료 시 모두 사라집니다. Job 완료 후 소유자 전용 GET으로 초안을 받아 사용자가 원문 등록을 눌러야 DB에 저장됩니다. 여러 서버 프로세스 사이에는 초안을 공유하지 않습니다.

검색어에서 입력 URL을 제거한 뒤 비면 명시 URL만 수집하고 검색 API는 부르지 않습니다. 모델의 참고 자료 섹션은 제거하고 실제 수집 URL로만 다시 구성합니다. 조사 입력의 500자 제한은 보류 질문 전환과 직접 입력에 동일하게 적용합니다. 회귀 테스트는 `tests/test_research_draft.py`와 `frontend/src/components/ChatPanel.test.js`(`cd frontend` 후 `node --test src/components/ChatPanel.test.js`)에 있습니다.

```bash
cd backend && pytest collector
```

## 4. 로컬 폴더 Markdown 수집 (Wikify 전환 Run 1, 12/14 홍석진)

허용된 로컬 폴더의 `.md`를 `local_file` 원문으로 가져옵니다. API 경로는 `docs/SPEC.md` §2, 분류 규칙과 결과 요약은 아래 4.2, 실행 위치 결정은 `docs/adr/0004-local-first-execution.md`, 켜는 방법은 `infra/README.md` §2에 있습니다.

### 4.1 위치

| 무엇 | 위치 |
| --- | --- |
| 스캔·분류·저장 엔진 | `ingest/local_folder.py` (`allowed_folders`, `get_folder`, `collect_local_folder`) |
| 엔드포인트 | `views.LocalFolderListView`(`GET /api/sources/local-folders/`), `views.LocalFolderCollectView`(`POST /api/sources/local/`), `services.start_local_folder_collect` |
| 설정 | `config/settings.py`의 `LOCAL_SOURCE_ROOTS`(`<폴더ID>=<컨테이너 안 절대 경로>`, 쉼표 구분, 비우면 꺼짐), `LOCAL_SOURCE_MAX_FILES=100`, `LOCAL_SOURCE_MAX_TOTAL_BYTES=20MiB`. 파일당 1MiB는 `ingest/extractors.MAX_TEXT_BYTES` |
| 모델 | `SourceDocument.SourceType.LOCAL_FILE`(`migrations/0002_source_type_local_file.py`) |
| Dreaming 연동 | `run_dreaming()`이 `LOCAL_SOURCE_ROOTS`에서 위키가 인용한(컴파일한) 문서의 파일만 다시 읽어 `content_hash`로 비교하고, `select_sources()`도 그 문서만 포함 |
| 화면 | `frontend/src/components/SourceAddForm.vue`의 "로컬 폴더" 탭, `CitationInspector.vue`의 메타 줄(유형·버전) |
| 테스트 | `tests/test_local_folder_api.py`, `tests/test_local_folder_engine.py`, `wiki/tests/test_dreaming_local.py`, `wiki/tests/test_jobs.py`(Job 실행기의 결과 저장 실패·로그 경로 2개) |

### 4.2 계약 요약

- 클라이언트는 서버가 내려준 폴더 ID만 보냅니다. 등록되지 않은 ID, 경로 문자열, 꺼진 상태는 모두 `400 INVALID_SOURCE_INPUT`("등록되지 않은 로컬 폴더입니다.", `detail: {}`)이고 입력값을 되싣지 않습니다. 인증은 기본값(`DEFAULT_PERMISSION_CLASSES`)을 따릅니다.
- 가져오기는 `202` + 수집 Job입니다. `result_summary.counts`는 `scanned = created + updated + unchanged + restored_unsupported + excluded + failed`가 언제나 성립합니다. `source_document_ids`에는 이번 Job이 새 버전을 만든 문서만 들어가고, 화면은 이것을 컴파일 후보로 미리 고릅니다.
- **파일 정체성:** `external_id = "local:" + sha256("<폴더ID>/<NFC로 정규화한 상대 경로>")`. 파일 이름을 바꾸거나 옮기면 다른 문서가 됩니다. 파일을 읽어 `content_hash`가 직전 버전과 같으면 `unchanged`, 다르면 같은 문서에 새 `version_no`를 만듭니다(`ingest/storage.save_source_version` 재사용).
- **제외·실패:** 심볼릭 링크, UTF-8로 디코딩되지 않는 이름(`invalid_name`), 일반 파일이 아닌 항목, 숨김 파일·디렉터리, `.md`가 아닌 파일, 1MiB 초과, NFC 상대 경로가 같은 파일들(`name_conflict`), 스캔 상한 초과는 내용을 읽기 전에 "제외"합니다. 삭제해 숨긴 문서의 파일도 "제외"(`archived`)로 세고 새 버전을 만들지 않습니다. UTF-8이 아님, 빈 본문, 읽기·저장 오류는 "실패"입니다.
- **노출 금지:** 절대 경로와 파일 본문은 목록·가져오기 응답, `result_summary`, `error_message`, 오류 메시지, 로그 어디에도 싣지 않습니다. 항목은 상대 경로로만 가리킵니다. `original_url`은 `null`이고 `file://` 링크를 만들지 않습니다.
- **변경 감지와 Dreaming:** 가져오기는 컴파일 Job을 만들지 않고 LLM·임베딩을 부르지 않습니다. 단, 등록된 로컬 `.md` 폴더는 Dreaming 실행 시 기본적으로 변경 감지(재스캔)되고 `archived`가 아닌 `local_file` 버전은 `select_sources()`와 Compaction 리매핑에 포함됩니다.

### 4.3 정해 둔 한계 (Run 2 이후)

1. **복원 미지원:** 파일을 예전 내용으로 되돌리면(A → B → A) 새 버전을 만들지 않고 `restored_unsupported`로 세기만 합니다. DB의 최신 버전은 B로 남아 로컬 파일과 다를 수 있고, 화면에 그 안내가 나옵니다(코드의 `shortcut:` 주석). 같은 내용의 버전을 재사용하고 현재 버전을 `SourceDocument`에서 가리키는 구조는 Run 2의 과제입니다.
2. **상한:** 상한은 정렬된 상대 경로 순서로 적용되어 같은 폴더에서는 언제나 같은 파일이 빠집니다. 재스캔해도 상한 뒤의 파일은 계속 빠지고, 이미 수집한 파일도 앞쪽에 새 파일이 생기면 상한에 걸려 갱신되지 않습니다(12/14 구현 후 기준선에서 `bulk/` 아래 101개를 넣자 기존 `rag-notes.md`·`tokenizer.md`가 `scan_limit`으로 제외됨). 증분 동기화는 Run 2의 과제입니다.
3. **목록 첫 페이지 50건 (해소):** 원문 화면이 `apiAll`로 모든 쪽을 읽습니다.
4. **Dreaming 연동 (M9.5 해소):** 등록된 로컬 `.md` 폴더는 Dreaming 시 기본적으로 재스캔·증분 처리되며 숨긴(`archived`) 문서만 제외됩니다.
5. **UTF-8이 아닌 파일 이름(Linux 호스트):** 해결됨. 그런 이름은 규칙 2(`invalid_name`)로 제외하고 디렉터리면 안으로 내려가지 않으며, `issues`에는 깨진 바이트를 U+FFFD로 바꿔 싣습니다. 공용 Job 실행기(`wiki/jobs.py`의 `_run`)는 결과 저장 예외도 `failed`로 끝내 `running`으로 남기지 않습니다. 남은 일: macOS(APFS)는 그런 이름을 만들 수 없어 테스트는 `os.scandir`를 바꿔 확인했고, 실제 Linux 파일 시스템에서는 확인하지 않았습니다.
6. **NFC/NFD 이름 충돌:** 파일끼리는 해결됨. NFC 상대 경로가 같은 파일은 규칙 7(`name_conflict`)로 정렬·상한보다 먼저 모두 제외하고, 이미 수집된 문서와 버전은 바꾸지 않습니다. 남은 일: 파일과 디렉터리가 NFC로 같은 이름이 되는 경우는 규칙 7(파일끼리) 밖이라 다루지 않습니다. 실제 Linux 파일 시스템의 NFC·NFD 쌍둥이 파일로는 확인하지 않았습니다(테스트는 `os.scandir`를 바꿔 흉내 냄).
7. **디렉터리 교체 경쟁:** 스캔 중 디렉터리를 심볼릭 링크로 바꾸는 경쟁은 `realpath`·`samestat` 확인으로 좁힐 뿐 막지는 못합니다. 경쟁에 이기면 허용 루트 밖의 파일을 읽을 수 있습니다. 마운트의 `:ro`는 쓰기만 막고 이 읽기는 막지 못합니다.

### 4.4 테스트

```bash
cd backend && pytest collector/tests/test_local_folder_api.py collector/tests/test_local_folder_engine.py wiki/tests/test_dreaming_local.py
cd backend && pytest wiki/tests/test_jobs.py
```

## 5. M8 Notion 선택 수집

동기 POST /api/sources/notion/preview/는 페이지나 풀페이지 DB 주소를 받아 요청당 20초 안에 루트 포함 깊이 0~3(개수 상한 없음), `child_page`·`child_database` 행의 페이지 메타데이터만 돌려준다. 다 찾지 못하면 서명한 next_cursor를 주고, 화면이 그 값으로 자동으로 이어 찾는다. Notion이 조회를 거절해 건너뛴 하위 DB는 skipped_database_ids로 화면에 알린다. Job과 원문을 저장하지 않는다. POST /api/sources/notion/에 selected_page_ids를 주면 해당 페이지만 수집한다. 읽지 못한 페이지는 result_summary.failed_page_ids에 남기고 나머지는 저장한다. 빈 배열·null은 거절하고 생략 시 기존 재귀 수집을 유지한다(`child_database` 속성 표는 부모 페이지 본문·청크로 포함하고, 본문·하위 페이지 없는 단순 DB 행은 별도 원문으로 분리하지 않음). 미변경 스킵은 services.py의 수정 분·동기화 블록·이미지·DB 블록 조건을 따른다. Notion API 요청은 ingest/notion.py의 `_notion_request` 한 곳을 거쳐 프로세스 공용 간격(0.38초)과 429 재시도를 따른다(docs/SPEC.md §4.5). NOTION_API_TOKEN이 있으면 Dreaming이 시작할 때 이미 수집한 페이지만 다시 읽는다(services.py `_refresh_notion_pages`, docs/SPEC.md §4.2-1).
