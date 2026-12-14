# ADR 0003: 구독 요금제는 프록시가 아니라 공식 CLI를 감싸서 쓴다

- **상태**: 채택 (홍석진, 2026-12-11) — **2026-12-14 재점검 기준 비활성 실험 기능으로 보류**. 기본값은 꺼짐이며, 12/18 시연과 포트폴리오 주 경로는 BYOK API 키(`docs/adr/0002-byok-llm-keys.md`) 단일 경로만 사용한다.
- **작성**: 홍석진(팀원 2)
- **검토 요청**: 최수빈(`infra/`: CLI 설치·로그인 볼륨·운영에서 끄기), 김혜현(설정 화면의 공급자 선택)
- **관련 문서**: `docs/adr/0002-byok-llm-keys.md`(BYOK), `docs/SPEC.md` §5·§7.2, `docs/DB_SPEC.md` §13
- **코드**: `backend/wiki/llm_cli.py`, `backend/wiki/credentials.py`(`CLI_PROVIDERS`), `backend/wiki/llm_settings.py`(`connect_subscription`)

---

## 1. 배경

사용자는 Claude·Codex 구독 요금제도 API처럼 쓰고 싶다고 했습니다(2026-12-11). 흔한 방법은 로컬 프록시입니다. 예를 들어 CLIProxyAPI는 CLI 로그인 세션을 OpenAI 호환 API 주소로 바꿔 줍니다. 처음에는 이 방식(OpenAI 호환 주소 등록)을 구현했지만, 약관과 보안을 조사한 뒤 사용자가 "프록시 말고 더 안전한 CLI 래퍼 방식"으로 결정했습니다. 조사는 2026-12-11에 1차 출처를 읽고 인용을 다시 확인한 것입니다. 법률 판단이 아니라 문서에 적힌 내용만 옮깁니다.

## 2. 결정

- 백엔드가 서버에 설치·로그인된 **공식 CLI를 서브프로세스로 실행**합니다. Claude는 `claude -p`, Codex는 `codex exec`입니다. 토큰을 꺼내거나 저장하지 않고, 앱은 프롬프트를 넘기고 결과 JSON만 받습니다.
- 연결은 `POST /api/llm-settings/providers/ {subscription: "claude" | "codex"}`이고, 저장되는 공급자 값은 `claude_cli`, `codex_cli`입니다. 다른 연결(API 키)과 함께 둘 수 있고, 기본·라이트 모델을 맡을 수 있습니다. 연결할 때 키를 받지 않습니다.
- 운영자가 `LLM_SUBSCRIPTION_CLIS`에 적은 것만 켜집니다. 기본은 꺼짐입니다. 등록한 뒤 운영자가 끄면 호출이 `LLM_KEY_INVALID`로 거부되고, 그 연결은 기본·라이트로 고를 수 없습니다. 다음에 연결을 추가하거나 끊을 때 그 연결이 맡던 기본·라이트는 쓸 수 있는 가장 오래된 연결로 넘어갑니다.
- 구독 CLI에는 임베딩이 없습니다. 구독만 연결하면 검색은 키워드 경로로 가고, 임베딩이 되는 API 키 연결이 함께 있으면 그 키가 임베딩을 맡습니다(ADR 0001 A′, ADR 0002와 같은 규칙).

## 3. 약관에서 확인한 것 (2026-12-11, 법률 판단 아님)

**Anthropic** (`https://code.claude.com/docs/en/legal-and-compliance`)
- "OAuth authentication is intended exclusively for purchasers of Claude Free, Pro, Max, Ultra, Team, and Enterprise subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications."
- "Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users. Moreover, developers may not collect, store, or intermediate Claude.ai credentials or session tokens"
- 반면 같은 페이지는 "Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription"이라고도 적습니다. Help Center(`https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan`)는 "Claude Agent SDK, claude -p, and third-party app usage still draw from your subscription limits"라고 적습니다.
- 2026-03-01 스냅샷에 있던 "Using OAuth tokens … in any other product, tool, or service — including the Agent SDK — is not permitted" 문장은 현재 페이지에 없습니다. 그래서 개인이 공식 CLI를 자기 스크립트에서 쓰는 범위는 문서로 모호합니다.
- Consumer Terms(`https://www.anthropic.com/legal/consumer-terms`)는 API 키를 쓰거나 "where we otherwise explicitly permit it"인 경우가 아니면 봇·스크립트로 접근하는 것을 금지합니다.

**OpenAI** (`https://learn.chatgpt.com/docs/auth.md`)
- Codex CLI는 ChatGPT 로그인(구독)과 API 키(사용량 과금)를 모두 지원합니다. 다만 "Use API key authentication for programmatic Codex CLI workflows, such as CI/CD"라고 안내합니다.

**Google**: Gemini CLI 문서는 OAuth를 제3자 도구로 쓰는 것을 "a violation of applicable terms and policies"로 명시합니다. 그래서 Gemini 구독 CLI는 넣지 않습니다.

**이 프로젝트에 대한 해석**
- 여러 사용자에게 운영자 한 사람의 구독을 중계하는 구조는 Anthropic 문구("on behalf of their users")와 정면으로 부딪힙니다. 그래서 운영 서버에서는 끄고, 자기 컴퓨터에서 자기 구독으로 쓰는 개인 사용에만 켭니다.
- 프록시 중 CLIProxyAPI는 공식 CLI를 감싸지 않습니다. 자체 OAuth 흐름으로 토큰을 받아 저장하고 API를 직접 부르며, Claude Code가 아닌 요청을 Claude Code처럼 위장하는 기능이 있습니다(저장소 v8.1.20 소스 기준). 이는 위의 "collect, store, or intermediate" 금지에 해당할 수 있어 채택하지 않았습니다.

## 4. 보안: 끌 수 있는 도구를 끈다

CLI는 셸·파일 편집 같은 도구를 쓰는 에이전트입니다. 이 앱은 수집한 웹 기사와 개인 필기를 프롬프트에 넣습니다. 도구가 켜져 있으면 기사 속 문장이 호스트에서 명령을 실행시키는 프롬프트 인젝션 경로가 됩니다. 실제로 조사한 일부 CLI 래핑 프록시는 `--permission-mode acceptEdits`나 `--dangerously-skip-permissions`로 실행합니다. 그래서 다음처럼 실행합니다(플래그는 설치된 Claude Code 2.1.341, codex-cli 0.177.0의 `--help`와 `codex debug prompt-input`으로 확인).

- **Claude**: `claude -p --output-format json --tools "" --safe-mode --strict-mcp-config --disable-slash-commands --no-session-persistence --model … --system-prompt … --json-schema …`
  - `--tools ""`: 내장 도구 없음.
  - `--safe-mode`: CLAUDE.md·스킬·플러그인·훅·MCP 서버 같은 사용자 설정을 끕니다. 도움말에 따르면 인증·모델 선택은 그대로 동작합니다.
  - `--bare`는 쓰지 않습니다. 도움말에 "OAuth and keychain are never read"라고 적혀 있어 구독 로그인을 쓸 수 없습니다.
- **Codex**: `codex exec --skip-git-repo-check --ephemeral --ignore-user-config --ignore-rules --sandbox read-only --disable=<기능> … -C … -m … --output-schema … -o … -`
  - 끄는 기능(`llm_cli.CODEX_DISABLED_FEATURES`): `shell_tool`·`unified_exec`·`apps`·`browser_use`·`browser_use_external`·`in_app_browser`·`tool_suggest`·`view_image`·`multi_agent`·`image_generation`·`computer_use`·`goals`·`sleep_tool`. 사용자 config(MCP 서버)와 규칙은 읽지 않습니다.
  - **끌 수 없이 남는 도구**: 0.177.0에서 `exec`(코드 모드)와 `spawn_agent`(하위 에이전트)는 기능 플래그로 사라지지 않습니다. 읽기 전용 샌드박스가 파일 쓰기와 네트워크를 막지만, 샌드박스 안에서 파일 읽기는 됩니다. 임시 디렉터리에서 실행하더라도 서버 파일을 읽어 출력에 담을 수 있다는 뜻이라 운영 서버에서 켜지 않는 이유가 하나 더 생깁니다.
  - **연결 전 검사(fail closed)**: 연결할 때 같은 플래그로 `codex debug prompt-input`을 빈 임시 `CODEX_HOME`에서 실행해 모델에 보일 도구 목록을 뽑습니다(모델은 부르지 않음). 셸·웹 검색·브라우저·이미지 도구가 다시 보이거나, 모르는 기능 이름으로 Codex가 실행을 거부하거나(`Unknown feature flag`), 목록을 읽지 못하면 연결하지 않습니다(`llm_cli.codex_tools_safe`).
- **공통**
  - 빈 임시 디렉터리에서 실행하고 끝나면 지웁니다.
  - 환경변수는 `PATH`·`HOME`·`USER`·`LANG`·`LC_ALL`·`TMPDIR`·`CLAUDE_CONFIG_DIR`·`CODEX_HOME`만 넘깁니다. `FERNET_KEY`·DB 비밀번호 같은 서버 비밀이 새지 않게 하고, `ANTHROPIC_API_KEY`·`OPENAI_API_KEY`가 넘어가 구독 대신 API 과금으로 바뀌는 일도 막습니다.
  - CLI 출력은 오류 응답에 싣지 않습니다. 로그인 문제면 `LLM_KEY_INVALID`, 그 밖(사용량 한도·과부하·시간 초과)은 `503`입니다. Claude는 결과 문구로 판정합니다. Codex는 stderr에 프롬프트 원문을 그대로 내므로 낱말로 판정하지 않고, 실패하면 `codex login status`를 다시 불러 로그인 상태로 판정합니다.

## 5. 검토한 선택지

| 안 | 판단 |
| --- | --- |
| 통합 프록시(CLIProxyAPI 등)를 OpenAI 호환 주소로 등록 | 채택하지 않음. 토큰 수집·저장·위장이 약관 금지 문구에 걸릴 수 있고, 기본 설정이 모든 인터페이스에 바인딩되며 키 목록이 비면 인증 없이 열립니다. 사용자 지정 주소를 받으면 SSRF 방어(정확한 origin 허용 목록)도 따로 지켜야 합니다 |
| CLI 래핑 프록시(claude -p·codex app-server를 HTTP로 노출) | 채택하지 않음. 같은 일을 프록시 프로세스를 하나 더 띄워서 합니다. 구현마다 도구 허용, 스키마 강제 여부가 다릅니다(조사한 것 중 일부는 `response_format`을 무시합니다) |
| **백엔드가 공식 CLI를 직접 서브프로세스로 실행** | **채택.** 도구 차단·환경변수 정리·스키마 강제를 우리 코드에서 직접 정합니다. 추가 서버나 포트가 없습니다 |
| Agent SDK를 파이썬에서 직접 호출 | 보류. SDK도 구독 사용량을 쓰며 같은 약관이 적용됩니다. CLI 플래그로 충분하고 의존성이 늘지 않습니다 |

## 6. 결과

**좋아지는 점**
- 토큰을 앱이 다루지 않습니다. 로그인은 공식 CLI가 갖고, 앱은 결과만 받습니다.
- Claude는 내장 도구가 없고, Codex는 셸이 꺼지고 읽기 전용 샌드박스라 수집한 문서로 인한 명령 실행·쓰기 경로가 없습니다(Codex의 읽기 경로는 §4).

**남는 점**
- 백엔드 프로세스가 CLI를 찾을 수 있고 로그인돼 있어야 합니다. 로컬에서 `runserver`를 호스트에서 돌리면 그대로 됩니다. Docker로 돌리면 이미지에 CLI를 설치하고 로그인 정보(`~/.claude`, `~/.codex`)를 볼륨으로 넣어야 합니다(`infra/`, 최수빈).
- CLI 호출은 느립니다. 조사한 래퍼의 실측으로 요청당 수 초에서 수십 초입니다. 시간 제한은 600초입니다.
- 구독 사용량 한도에 걸리면 `503`입니다. 같은 Claude 계정으로 Claude Code를 쓰고 있으면 한도를 함께 씁니다.
- 구독만 연결하면 검색은 키워드 전용입니다.

## 7. 확인하지 못한 것

- 실제 CLI 호출은 하지 않았습니다(구독 사용량을 씀). 테스트는 `subprocess.run`을 가짜로 바꿔 인자·환경·출력 처리만 검증했습니다.
  - `claude -p --output-format json --json-schema`의 결과 위치(`structured_output` 필드)는 SDK 결과 메시지 형식에서 추정한 것입니다. 없으면 `result` 문자열을 JSON으로 읽습니다.
  - Codex에서 `--disable`로 끈 기능 이름이 버전에 따라 바뀌면 연결 전 검사에서 거부됩니다. 이미 연결된 뒤 Codex를 올리면 실행이 실패할 수 있습니다(503).
  - Codex 구독에서 쓸 수 있는 모델 이름(`gpt-6-luna`·`gpt-6-sol`)은 [미확인]입니다.
- `claude auth status`가 로그아웃 상태에서 0이 아닌 종료 코드를 내는지는 로그인된 상태에서만 확인했습니다(종료 코드 0).
