"""구독 요금제 연동: 서버에 설치·로그인한 공식 CLI를 서브프로세스로 실행한다 (docs/adr/0003).

토큰을 꺼내 쓰지 않고, 공식 CLI의 비대화형 모드(`claude -p`, `codex exec`)에 프롬프트를 넘겨
결과만 받는다. CLI는 도구를 쓰는 에이전트다. 수집한 웹 문서가 프롬프트에 들어가므로(프롬프트
인젝션), 끌 수 있는 도구·확장을 끄고 빈 임시 디렉터리에서, 서버 비밀이 없는 환경변수로 실행한다.
Claude는 내장 도구가 하나도 없다. Codex는 셸·웹·브라우저·이미지 읽기를 끄지만 기능 플래그로 끌 수
없는 도구(`exec` 코드 모드, 하위 에이전트)가 남는다. 읽기 전용 샌드박스가 쓰기를 막는다.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from openai.lib._pydantic import to_strict_json_schema
from pydantic import BaseModel, ValidationError

from config.exceptions import ServiceUnavailable
from wiki.errors import LlmKeyInvalid, LlmOutputInvalid

TIMEOUT_SECONDS = 600
LOGIN_CHECK_SECONDS = 15
# CLI에 넘기는 환경변수. 이것만 넘겨 서버 키(FERNET_KEY, DB 비밀번호 등)가 프롬프트 인젝션으로
# 새지 않게 하고,
# ANTHROPIC_API_KEY·OPENAI_API_KEY가 넘어가 구독 대신 API 과금으로 바뀌는 일도 막는다
ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "USER",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
)
# Claude: 내장 도구 없음, CLAUDE.md·훅·MCP·플러그인 같은 사용자 설정 끔
# (--safe-mode는 OAuth 로그인은 유지한다).
# --bare는 OAuth를 읽지 않아 구독에 쓸 수 없다
CLAUDE_FLAGS = [
    "-p",
    "--output-format",
    "json",
    "--tools",
    "",
    "--safe-mode",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--no-session-persistence",
]
# Codex: 읽기 전용 샌드박스에 셸·브라우저·앱·이미지 읽기·하위 에이전트 기능을 끄고,
# 사용자 config(MCP 서버 등)와 규칙을 읽지 않는다. 기능 이름은 codex-cli 0.177.0 기준이고,
# 모르는 이름이 있으면 Codex가 실행을 거부하므로 연결할 때 codex_tools_safe()로 확인한다
CODEX_DISABLED_FEATURES = [
    "shell_tool",
    "unified_exec",
    "apps",
    "browser_use",
    "browser_use_external",
    "in_app_browser",
    "tool_suggest",
    "view_image",
    "multi_agent",
    "image_generation",
    "computer_use",
    "goals",
    "sleep_tool",
]
CODEX_FEATURE_FLAGS = [f"--disable={feature}" for feature in CODEX_DISABLED_FEATURES]
CODEX_FLAGS = [
    "exec",
    "--skip-git-repo-check",
    "--ephemeral",
    "--ignore-user-config",
    "--ignore-rules",
    "--sandbox",
    "read-only",
    *CODEX_FEATURE_FLAGS,
]
# 모델에 보이는 도구 목록에 이 낱말이 나오면 막아야 할 도구가 다시 켜진 것으로 보고 연결하지 않는다
CODEX_FORBIDDEN_TOOLS = (
    "view_image",
    "web_search",
    "shell",
    "browser",
    "computer_use",
    "image_gen",
)
_AUTH_HINTS = ("login", "log in", "authenticat", "unauthorized", "401", "credential")


def invoke(provider: str, model: str, messages: list[tuple[str, str]], schema: type[BaseModel]):
    system = "\n\n".join(text for role, text in messages if role == "system")
    prompt = "\n\n---\n\n".join(text for role, text in messages if role != "system")
    with tempfile.TemporaryDirectory(prefix="wiki-llm-") as workdir:
        if provider == "claude_cli":
            data = _claude(model, system, prompt, schema, workdir)
        else:
            data = _codex(model, f"{system}\n\n---\n\n{prompt}", schema, Path(workdir))
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        raise LlmOutputInvalid() from exc


def check_login(provider: str) -> None:
    """CLI가 있고 로그인돼 있는지 본다. 모델을 부르지 않으므로 구독 사용량을 쓰지 않는다."""
    if provider == "claude_cli":
        args = [settings.CLAUDE_CLI_PATH, "auth", "status"]
    else:
        args = [settings.CODEX_CLI_PATH, "login", "status"]
    with tempfile.TemporaryDirectory(prefix="wiki-llm-") as workdir:
        result = _run(args, "", workdir, LOGIN_CHECK_SECONDS)
    if result.returncode != 0:
        raise LlmKeyInvalid()


def codex_tools_safe() -> bool:
    """같은 기능 플래그로 모델에 보일 도구 목록을 뽑아, 막아야 할 도구가 없는지 본다(fail closed).

    `codex debug prompt-input`은 모델을 부르지 않는다. 실행 때 `--ignore-user-config`로
    사용자 설정을 읽지 않으므로, 여기서도 빈 임시 CODEX_HOME에서 확인한다.
    Codex가 바뀌어 기능 이름이 없어졌거나 새 도구가 기본으로 켜지면 False다.
    """
    with tempfile.TemporaryDirectory(prefix="wiki-llm-") as workdir:
        args = [settings.CODEX_CLI_PATH, "debug", "prompt-input", *CODEX_FEATURE_FLAGS, "ping"]
        result = _run(args, "", workdir, LOGIN_CHECK_SECONDS, codex_home=workdir)
    if result.returncode != 0:
        return False
    try:
        items = json.loads(result.stdout)
    except ValueError:
        return False
    if not isinstance(items, list):
        return False
    tools = json.dumps(
        [i for i in items if isinstance(i, dict) and i.get("type") == "additional_tools"]
    )
    return tools != "[]" and not any(word in tools for word in CODEX_FORBIDDEN_TOOLS)


def _claude(model, system, prompt, schema, workdir) -> dict:
    args = [
        settings.CLAUDE_CLI_PATH,
        *CLAUDE_FLAGS,
        "--model",
        model,
        "--system-prompt",
        system,
        "--json-schema",
        json.dumps(schema.model_json_schema()),
    ]
    result = _run(args, prompt, workdir, TIMEOUT_SECONDS)
    try:
        envelope = json.loads(result.stdout)
    except ValueError as exc:
        raise _failure(result) from exc
    if result.returncode != 0 or envelope.get("is_error") or envelope.get("subtype") != "success":
        raise _failure(result, str(envelope.get("result", "")))
    structured = envelope.get("structured_output")
    if isinstance(structured, dict):
        return structured
    return _json_object(envelope.get("result"))


def _codex(model, prompt, schema, workdir: Path) -> dict:
    schema_file, output_file = workdir / "schema.json", workdir / "last-message.txt"
    # Codex 구조화 출력은 OpenAI strict 스키마(모든 키 필수, additionalProperties false)를 요구한다
    schema_file.write_text(json.dumps(to_strict_json_schema(schema)), encoding="utf-8")
    args = [
        settings.CODEX_CLI_PATH,
        *CODEX_FLAGS,
        "-C",
        str(workdir),
        "-m",
        model,
        "--output-schema",
        str(schema_file),
        "-o",
        str(output_file),
        "-",
    ]
    result = _run(args, prompt, str(workdir), TIMEOUT_SECONDS)
    if result.returncode != 0:
        # codex는 stderr에 프롬프트 전문을 내므로 낱말로 원인을 가리지 않는다.
        # 로그인 상태로 판정한다(로그아웃이면 check_login이 LlmKeyInvalid를 낸다)
        check_login("codex_cli")
        raise ServiceUnavailable()
    try:
        text = output_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise LlmOutputInvalid() from exc
    return _json_object(text)


def _run(args, stdin_text, workdir, timeout, codex_home=None) -> subprocess.CompletedProcess:
    env = {name: os.environ[name] for name in ENV_ALLOWLIST if name in os.environ}
    if codex_home is not None:
        env["CODEX_HOME"] = codex_home
    try:
        return subprocess.run(
            args,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=workdir,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:  # CLI가 설치되지 않았다
        raise LlmKeyInvalid() from exc
    except subprocess.TimeoutExpired as exc:
        raise ServiceUnavailable() from exc


def _failure(result: subprocess.CompletedProcess, message: str = "") -> Exception:
    """로그인 문제면 LLM_KEY_INVALID, 그 밖(사용량 한도·과부하 등)은 503.

    출력 내용은 오류 응답에 싣지 않는다.
    """
    text = f"{message}\n{result.stderr}".lower()
    if any(hint in text for hint in _AUTH_HINTS):
        return LlmKeyInvalid()
    return ServiceUnavailable()


def _json_object(text) -> dict:
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise LlmOutputInvalid() from exc
    if not isinstance(data, dict):
        raise LlmOutputInvalid()
    return data
