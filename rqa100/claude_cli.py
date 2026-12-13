"""Isolated calls to the claude CLI (the main judge).

Every call runs in a fresh empty temp directory with no built-in tools, no MCP
servers, no skills or slash commands, safe mode (no user plugins, hooks,
CLAUDE.md or memory), our own system prompt and no session persistence. The
prompt goes in on stdin. The CLI's init event is checked: a call that starts
with any tool or MCP server, or whose output holds a tool_use block, is
rejected and never used.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

MODEL = "claude-opus-5-5"
EFFORT = "high"

# Environment variables the judge process never sees: vendor keys (irrelevant
# to a tool-less judge, removed anyway) and Anthropic credentials (so billing
# stays on the CLI login rather than silently switching to an API key).
_STRIP_ENV_SUFFIXES = ("_API_KEY",)
_STRIP_ENV_NAMES = {"VIRTUAL_ENV", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"}


class JudgeIsolationError(RuntimeError):
    """The CLI started with tools or MCP servers, or the model used a tool."""


class JudgeCallError(RuntimeError):
    """The CLI call failed (non-zero exit, API error, timeout, bad output)."""


@dataclass
class ClaudeResult:
    text: str
    structured: dict | None
    model: str
    effort: str
    usage: dict
    cost_usd: float | None
    duration_ms: int | None
    started_at: str
    latency_s: float
    claude_code_version: str | None
    init_check: dict = field(default_factory=dict)
    rate_limit: dict | None = None


def _judge_env() -> dict:
    env = {}
    for k, v in os.environ.items():
        if k in _STRIP_ENV_NAMES or k.endswith(_STRIP_ENV_SUFFIXES):
            continue
        env[k] = v
    # drop an activated venv from PATH (the launching shell had one)
    venv = os.environ.get("VIRTUAL_ENV")
    if venv and "PATH" in env:
        env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not p.startswith(venv))
    return env


def build_command(system: str, schema: dict | None, model: str = MODEL, effort: str = EFFORT) -> list[str]:
    cmd = [
        "claude", "-p",
        "--model", model,
        "--effort", effort,
        "--tools", "",
        "--strict-mcp-config",
        "--safe-mode",
        "--disable-slash-commands",
        "--system-prompt", system,
        "--no-session-persistence",
        "--output-format", "stream-json",
        "--verbose",
    ]
    if schema is not None:
        cmd += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
    return cmd


# With --json-schema the CLI adds one synthetic tool, StructuredOutput, which
# is only the channel the model returns its JSON through (no I/O, no search).
STRUCTURED_TOOL = "StructuredOutput"


def parse_stream(stdout: str, model: str, structured: bool = False) -> tuple[dict, list[dict], dict]:
    """Return (init, assistant_messages, result) and enforce isolation."""
    allowed = [STRUCTURED_TOOL] if structured else []
    init, result, assistants, rate = None, None, [], None
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            init = ev
        elif t == "assistant":
            assistants.append(ev)
        elif t == "result":
            result = ev
        elif t == "rate_limit_event":
            rate = ev.get("rate_limit_info")
    if init is None:
        raise JudgeCallError("no init event in CLI output")
    if init.get("tools") != allowed:
        raise JudgeIsolationError(f"judge started with tools: {init.get('tools')} (allowed: {allowed})")
    if init.get("mcp_servers") != []:
        raise JudgeIsolationError(f"judge started with MCP servers: {init.get('mcp_servers')}")
    if init.get("model") != model:
        raise JudgeCallError(f"judge ran model {init.get('model')!r}, expected {model!r}")
    for ev in assistants:
        for block in ev.get("message", {}).get("content", []) or []:
            btype = block.get("type")
            if btype == "tool_use" and block.get("name") in allowed:
                continue
            if btype in ("tool_use", "server_tool_use", "mcp_tool_use"):
                raise JudgeIsolationError(f"judge emitted a {btype} block ({block.get('name')})")
    if result is None:
        raise JudgeCallError("no result event in CLI output")
    usage = result.get("usage") or {}
    stu = usage.get("server_tool_use") or {}
    if (stu.get("web_search_requests") or 0) or (stu.get("web_fetch_requests") or 0):
        raise JudgeIsolationError(f"judge used server tools: {stu}")
    if rate is not None:
        result = dict(result, _rate_limit=rate)
    return init, assistants, result


def call(system: str, prompt: str, schema: dict | None = None, *, model: str = MODEL,
         effort: str = EFFORT, timeout_s: int = 1200, retries: int = 3,
         backoff_s: float = 20.0) -> ClaudeResult:
    """One isolated judge call. Transient failures are retried; isolation
    failures are never retried silently (they raise)."""
    cmd = build_command(system, schema, model, effort)
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        started = datetime.now(timezone.utc).isoformat()
        t0 = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix="rqa100-judge-") as cwd:
                p = subprocess.run(cmd, input=prompt, capture_output=True, text=True,
                                   cwd=cwd, env=_judge_env(), timeout=timeout_s)
            latency = time.monotonic() - t0
            init, _, result = parse_stream(p.stdout, model, structured=schema is not None)
            if result.get("is_error") or result.get("subtype") != "success":
                raise JudgeCallError(f"CLI error result: {str(result.get('result'))[:300]}")
            structured = result.get("structured_output")
            if schema is not None and not isinstance(structured, dict):
                raise JudgeCallError("no structured_output in result")
            return ClaudeResult(
                text=result.get("result") or "",
                structured=structured,
                model=model,
                effort=effort,
                usage=result.get("usage") or {},
                cost_usd=result.get("total_cost_usd"),
                duration_ms=result.get("duration_ms"),
                started_at=started,
                latency_s=round(latency, 3),
                claude_code_version=init.get("claude_code_version"),
                init_check={"tools": init.get("tools"), "mcp_servers": init.get("mcp_servers"),
                            "apiKeySource": init.get("apiKeySource"), "model": init.get("model")},
                rate_limit=result.get("_rate_limit"),
            )
        except JudgeIsolationError:
            raise
        except (JudgeCallError, subprocess.TimeoutExpired) as e:
            last_err = e
            if attempt < retries:
                time.sleep(backoff_s * (2 ** attempt))
    raise JudgeCallError(f"failed after {retries + 1} attempts: {last_err}")
