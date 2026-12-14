# Post-MVP 아카이브 및 추후 구현 목록 (`docs/ARCHIVE_POST_MVP.md`)

> 2026-12-14 포트폴리오·MVP 최적화 과정에서 **지금 당장 필요하지 않거나 과도한 방어/확장 코드**를 본 코드베이스와 핵심 명세에서 덜어내고, MVP 이후 고도화 시 다시 꺼내 쓸 수 있도록 설계·규칙·구현 메모를 모아 둔 아카이브입니다.

---

## 1. 구독 요금제 CLI 래퍼 (`claude -p` / `codex exec`) — 구 ADR 0003
- **원래 목적**: API 키 외에 로컬에 로그인된 Claude Code / Codex 공식 CLI를 서브프로세스로 호출해 개인 구독 한도를 활용.
- **아카이빙 사유**: 실제 호출 미검증, 공급자 약관상 회색지대, 프롬프트 인젝션 방어용 플래그·`codex debug prompt-input` fail-closed 검사 등 핵심 AI/Data 파이프라인과 무관한 복잡도(~550줄)가 큼. MVP 및 포트폴리오는 BYOK API 키(`docs/adr/0002-byok-llm-keys.md`) 단일 경로로 통일.
- **추후 재도입 시 참고 포인트**:
  - `ENV_ALLOWLIST`만 전달해 `FERNET_KEY`·DB 비밀번호·`OPENAI_API_KEY` 누출 방지.
  - 빈 임시 디렉터리에서 실행, Claude는 `--tools "" --safe-mode --strict-mcp-config --disable-slash-commands`, Codex는 `--sandbox read-only --ignore-user-config --ignore-rules` + 도구 목록 fail-closed 확인.
  - 상세 약관 조사 원문은 `docs/adr/0003-subscription-cli-wrapper.md` 참조.

---

## 2. BYOK 동적 `/models` API 조회 및 문자열 필터링
- **원래 목적**: API 키 연결 시 OpenAI(`/v1/models`), Anthropic(`/v1/models`), Gemini(`/v1beta/models`)를 5초 타임아웃으로 조회해 최신 채팅 모델 목록을 받아오고, 음성·이미지·실시간 전용 모델 문자열(`audio`, `realtime`, `tts`, `image`, `live`, `computer-use` 등)을 걸러냄.
- **아카이빙 사유**: 공급자별 응답 스키마·필터 규칙 유지보수 부담이 크고, 개인용 로컬 앱에서는 코드 내 검증된 모델 카탈로그(`CHAT_MODELS`)만으로 충분.
- **추후 재도입 시 참고**: `LlmCredential.listed_models` 컬럼은 그대로 두고, 필요 시 모델 목록 조회 API 클라이언트만 다시 연결하면 된다.

---

## 3. 로컬 폴더 스캐너 엔터프라이즈 OS 보안 방어 & Run 2~5 확장
- **덜어낸 방어 코드(구 `SPEC.md` §7.1 16단계 규칙 중 저빈도 엣지케이스)**:
  - Linux 비-UTF-8 바이트 파일명 감지(`invalid_name`) 및 U+FFFD 치환.
  - macOS NFD vs Linux NFC 쌍둥이 파일 동시 존재 충돌(`name_conflict`) 사전 검출.
  - `os.open(..., O_RDONLY | O_NOFOLLOW)` + `samefile` TOCTOU 디렉터리 교체 방어, 읽기 전후 2중 바이트 상한 검증.
  - 현재 MVP 코드는 허용 폴더 ID 검증 + `realpath` 경계 확인 + 숨김/심볼릭링크/비-`.md` 제외 + UTF-8 읽기 + `content_hash` 저장의 핵심 흐름만 유지.
- **후속 Run 2~9 확장 백로그 (구 `PLAN.md` §5.4 · `WIKIFY_HANDOFF.md`)**:
  - **Run 2 (증분 동기화 & 동의 정책)**: 자동 폴더 감시, `A → B → A` 복원 시 불변 `SourceVersion` 재사용 및 현재 버전 포인터, `SourceDocument` 단위 명시적 Dreaming 자동 전송 동의·철회(기본 꺼짐), `SourcesView` 50건 페이지네이션 해소.
  - **Run 3 (로컬 내장 스케줄러)**: 로컬 Airflow 제거 후 내장 경량 스케줄러 + `Job` 테이블 전환, 절전·종료 복귀 시 놓친 Dreaming 1회 병합 실행.
  - **Run 4 (하드웨어 실행 등급)**: `Lite` / `Standard` / `Advance` 실행 등급 분리 및 하드웨어별 실측표.
  - **Run 5 (Markdown Export)**: `wikify/collected/`, `wikify/exports/`로 Frontmatter + 출처 각주 포함 단방향 내보내기.
  - **Run 6 (로컬 데몬 & CLI)**: 호스트 폴더 선택·권한 관리, DRF API 경유 CLI.
  - **Run 7 (읽기 전용 MCP 서버)**: 외부 AI 에이전트가 로컬 승인 위키·근거를 조회.
  - **Run 8 (Azure 역할 분리)**: Azure 공용 토픽 수집 멀티스텝 Airflow DAG + 커서 기반 로컬 동기화 + `DEV_BYPASS_AUTH` 제거.
  - **Run 9 (Desktop WebView)**: Electron / Tauri 패키징(기존 Vue UI 재사용).

---

## 4. URL 수집기 저수준 네트워크 방어 (DNS Rebinding IP Pinning / IDNA2008 / 수동 TLS SNI)
- **원래 목적**: 멀티테넌트 SaaS 웹 크롤러 수준으로 `validate_outbound_url`에서 확인한 IP를 직접 소켓에 고정(`_send_pinned`), `Host` 헤더와 `extensions={"sni_hostname": ...}`를 수동 주입하고 IDNA2008(`straße.de`) 표기 불일치까지 차단.
- **아카이빙 사유**: 단일 사용자 로컬 도구에서 본인이 붙여 넣은 기술 블로그 URL을 읽는 용도로는 과도한 복잡도. MVP는 `http/https` 스킴·userinfo 차단·사설/루프백 IP 차단 + `httpx` 타임아웃·바이트 상한 스트리밍으로 단순화.
- **추후 멀티테넌트 공개 서버 전환 시**: DNS rebinding 방지를 위해 IP pinning + 리다이렉트 hop별 재검증을 다시 적용한다.

---

## 5. 코어 저빈도 엣지케이스 아카이브
1. **출처 검증의 macOS NFD `O(n²)` 역추적 (`citations.py: _original_span`)**:
   - 원문이 macOS NFD 분해형일 때 NFC 정규화 매칭 좌표를 원본 바이트 위치로 역산하던 함수.
   - MVP는 NFC 정규화 본문 기준으로 매칭해 단순화한다. 원문 수집 단계(`normalization.py`)에서 NFC로 통일하면 역추적 자체가 불필요하다.
2. **내부 링크 후 가짜 마커 생성 방어 루프 (`compiler/service.py: _final_bodies`)**:
   - LLM이 없는 slug에 `[[[ghost|7]]]` 같은 깨진 링크를 출력했을 때, 표시제목(`7`)만 남기며 `[7]`이 출처 마커처럼 보이는 희귀 케이스를 막기 위해 `while True`로 문서를 탈락시키며 전체 링크를 다시 풀던 루프.
   - MVP는 단일 패스 `link_titles`로 단순화한다.
3. **시연 비상용 LLM 녹화 재생 인프라 (`record_llm.py`, `seeds/llm_recordings/`, `mock.py: replay`)**:
   - 실제 LLM 출력을 JSON으로 녹화해 두고 `input_quote`·`target_texts`·`rules_hash` 지문 비교로 청크 ID를 동적 치환 재생하던 인프라.
   - 코드 이해도를 떨어뜨려 제거하고, 테스트용 결정론적 기계적 Mock(`USE_MOCK_LLM=true`)과 실제 BYOK LLM 직접 시연으로 단순화한다.

---

## 6. SilverBullet.md 벤치마킹 Post-MVP 백로그 (구 `PLAN.md` §5.2)
- 역링크(Backlinks / Linked Mentions): `body_md`의 `[[slug]]` 참조 집계
- 가상 페이지 통합 탐색, 상단 상태 배너(보호 상태·대기 제안 건수)
- `409 Conflict` 시 `diff2html` 기반 병합 복구 UI
- Frontmatter 구조화 속성(`tags`, `key_entities`, `open_questions`) 확장
- 섹션 단위 Transclusion (`![[slug#section]]`), 선언적 MOC 위젯(`{{open_questions}}`)
- **2단 RAG 드릴다운**: 위키 섹션 검색으로 세부 수치가 부족할 때 `wiki_citation` FK를 따라 원문 `source_chunk` 재조회
