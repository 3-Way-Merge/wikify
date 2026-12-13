import json
import subprocess
from pathlib import Path

import pytest
from pydantic import BaseModel

from config.exceptions import ServiceUnavailable
from wiki import llm, llm_cli
from wiki.errors import LlmKeyInvalid, LlmOutputInvalid
from wiki.models import LlmCredential

MESSAGES = [("system", "규칙"), ("human", "원문"), ("human", "수리 요청")]


SERVER_SECRETS = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "FERNET_KEY",
    "POSTGRES_PASSWORD",
    "LLM_API_KEY",
    "DJANGO_SECRET_KEY",
    "INTERNAL_API_TOKEN",
    "NOTION_API_TOKEN",
)


class Answer(BaseModel):
    text: str


@pytest.fixture
def runs(monkeypatch, settings):
    """subprocess.run을 가짜로 바꾸고 인자·환경·입력을 기록한다. 응답은 테스트가 정한다."""
    settings.CLAUDE_CLI_PATH, settings.CODEX_CLI_PATH = "/opt/claude", "/opt/codex"
    for name in SERVER_SECRETS:
        monkeypatch.setenv(name, "server-secret")
    calls, replies = [], []

    def fake_run(args, **kwargs):
        calls.append({"args": args, **kwargs})
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(args, kwargs)
        stdout, returncode, stderr = reply
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)

    monkeypatch.setattr(llm_cli.subprocess, "run", fake_run)
    return calls, replies


def _claude_reply(**envelope):
    body = {"type": "result", "subtype": "success", "is_error": False, "result": ""} | envelope
    return (json.dumps(body), 0, "")


def test_claude_runs_without_tools_or_user_config_and_reads_structured_output(runs):
    calls, replies = runs
    replies.append(_claude_reply(structured_output={"text": "답"}))

    answer = llm_cli.invoke("claude_cli", "claude-sonnet-5-5", MESSAGES, Answer)

    assert answer == Answer(text="답")
    args = calls[0]["args"]
    # 내장 도구 없음(--tools ""), 사용자 설정·MCP·슬래시 명령·세션 저장 끔
    assert args[:-6] == [
        "/opt/claude",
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
    assert args[-6:-1] == [
        "--model",
        "claude-sonnet-5-5",
        "--system-prompt",
        "규칙",
        "--json-schema",
    ]
    assert json.loads(args[-1])["required"] == ["text"]
    assert calls[0]["input"] == "원문\n\n---\n\n수리 요청"


def test_cli_gets_only_allowlisted_env_in_an_empty_temp_dir(runs):
    calls, replies = runs
    replies.append(_claude_reply(structured_output={"text": "답"}))

    llm_cli.invoke("claude_cli", "claude-haiku-5-5", MESSAGES, Answer)

    env, cwd = calls[0]["env"], calls[0]["cwd"]
    assert "server-secret" not in env.values()
    # 목록에 비밀이 섞이면 실패하도록 목록 자체를 고정한다
    assert llm_cli.ENV_ALLOWLIST == (
        "PATH",
        "HOME",
        "USER",
        "LANG",
        "LC_ALL",
        "TMPDIR",
        "CLAUDE_CONFIG_DIR",
        "CODEX_HOME",
    )
    assert set(env) <= set(llm_cli.ENV_ALLOWLIST)
    assert Path(cwd).name.startswith("wiki-llm-") and not Path(cwd).exists()  # 끝나면 지운다


def test_claude_result_text_is_parsed_when_structured_output_is_missing(runs):
    calls, replies = runs
    replies.append(_claude_reply(result='{"text": "글로 온 JSON"}'))
    assert llm_cli.invoke("claude_cli", "m", MESSAGES, Answer).text == "글로 온 JSON"


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (_claude_reply(is_error=True, subtype="error", result="Please run /login"), LlmKeyInvalid),
        (
            _claude_reply(is_error=True, subtype="error", result="usage limit reached"),
            ServiceUnavailable,
        ),
        (("not json", 1, "Invalid API key · Please log in"), LlmKeyInvalid),
        (_claude_reply(result="그냥 글"), LlmOutputInvalid),
        (_claude_reply(structured_output={"wrong": 1}), LlmOutputInvalid),
        (subprocess.TimeoutExpired("claude", 600), ServiceUnavailable),
        (FileNotFoundError("claude"), LlmKeyInvalid),
    ],
)
def test_claude_failures_map_to_fixed_errors(runs, reply, error):
    calls, replies = runs
    replies.append(reply)
    with pytest.raises(error):
        llm_cli.invoke("claude_cli", "m", MESSAGES, Answer)


def test_codex_runs_read_only_without_tools_and_reads_the_last_message(runs):
    calls, replies = runs

    def write_last_message(args, kwargs):
        schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
        assert schema["additionalProperties"] is False  # OpenAI strict 스키마
        Path(args[args.index("-o") + 1]).write_text('{"text": "코덱스"}', encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")

    replies.append(write_last_message)

    assert llm_cli.invoke("codex_cli", "gpt-6-luna", MESSAGES, Answer).text == "코덱스"
    args = calls[0]["args"]
    disabled = [a.removeprefix("--disable=") for a in args if a.startswith("--disable=")]
    assert args[:8] == [
        "/opt/codex",
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--sandbox",
        "read-only",
    ]
    assert disabled == [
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
    assert args[8 + len(disabled) :] == [
        "-C",
        calls[0]["cwd"],
        "-m",
        "gpt-6-luna",
        "--output-schema",
        args[args.index("--output-schema") + 1],
        "-o",
        args[args.index("-o") + 1],
        "-",
    ]
    assert calls[0]["input"].startswith("규칙\n\n---\n\n원문")


def test_codex_without_last_message_is_invalid_output(runs):
    calls, replies = runs
    replies.append(("", 0, ""))
    with pytest.raises(LlmOutputInvalid):
        llm_cli.invoke("codex_cli", "gpt-6-luna", MESSAGES, Answer)


@pytest.mark.parametrize(("login_code", "error"), [(0, ServiceUnavailable), (1, LlmKeyInvalid)])
def test_codex_failure_is_judged_by_login_status_not_stderr(runs, login_code, error):
    # codex는 stderr에 프롬프트를 그대로 내므로, 원문에 "login"이 있어도 로그인 문제로 보지 않는다
    calls, replies = runs
    replies.extend([("", 1, "user: please login to continue"), ("", login_code, "")])
    with pytest.raises(error):
        llm_cli.invoke("codex_cli", "gpt-6-luna", MESSAGES, Answer)
    assert calls[1]["args"][1:] == ["login", "status"]


def _prompt_input(*tool_names):
    tools = [{"type": "function", "name": name} for name in tool_names]
    items = [{"type": "message", "role": "user"}, {"type": "additional_tools", "tools": tools}]
    return (json.dumps(items), 0, "")


@pytest.mark.parametrize(
    ("reply", "safe"),
    [
        (_prompt_input("exec", "spawn_agent"), True),
        (_prompt_input("exec", "view_image"), False),  # 끈 도구가 다시 보이면 거부
        (_prompt_input("shell_command"), False),
        (("[]", 0, ""), False),  # 도구 목록을 못 찾으면 거부
        (("error: Unknown feature flag goals", 2, ""), False),  # 기능 이름이 없어진 Codex
        (("not json", 0, ""), False),
        (('{"type": "additional_tools"}', 0, ""), False),
    ],
)
def test_codex_tools_check_fails_closed(runs, reply, safe):
    calls, replies = runs
    replies.append(reply)

    assert llm_cli.codex_tools_safe() is safe
    args, env = calls[0]["args"], calls[0]["env"]
    assert args == ["/opt/codex", "debug", "prompt-input", *llm_cli.CODEX_FEATURE_FLAGS, "ping"]
    assert env["CODEX_HOME"] == calls[0]["cwd"]  # 사용자 설정 없이 빈 임시 홈에서 본다


@pytest.mark.parametrize(("returncode", "ok"), [(0, True), (1, False)])
def test_login_check_uses_status_commands(runs, returncode, ok):
    calls, replies = runs
    replies.extend([("", returncode, ""), ("", returncode, "")])
    for provider, command in (
        ("claude_cli", ["auth", "status"]),
        ("codex_cli", ["login", "status"]),
    ):
        if ok:
            llm_cli.check_login(provider)
        else:
            with pytest.raises(LlmKeyInvalid):
                llm_cli.check_login(provider)
        assert calls[-1]["args"][1:] == command


@pytest.mark.django_db
def test_registered_cli_routes_llm_calls_to_the_wrapper(settings, monkeypatch):
    settings.LLM_SUBSCRIPTION_CLIS = ["claude_cli"]
    LlmCredential.objects.create(
        provider="claude_cli", main_model="claude-sonnet-5-5", light_model="claude-sonnet-5-5"
    )
    seen = []
    monkeypatch.setattr(llm_cli, "invoke", lambda *args: seen.append(args) or Answer(text="ok"))

    assert llm.invoke_structured(MESSAGES, Answer).text == "ok"
    assert seen[0][:2] == ("claude_cli", "claude-sonnet-5-5")

    settings.LLM_SUBSCRIPTION_CLIS = []  # 운영자가 끄면 등록돼 있어도 부르지 않는다
    with pytest.raises(LlmKeyInvalid):
        llm.invoke_structured(MESSAGES, Answer)
