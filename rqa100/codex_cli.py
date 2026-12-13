"""Isolated calls to the codex CLI (the second judge).

Each call runs in a fresh empty temp directory with the user's config.toml and
rules ignored (so no MCP servers such as the user's Exa server), every
tool-providing feature disabled, web search off, a read-only sandbox, no
session files, and the prompt on stdin. The JSONL event stream is checked:
any tool/command/search/file event voids the call (it is never used).
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

MODEL = "gpt-6.1-terra"
EFFORT = "high"
DISABLED_FEATURES = (
    "shell_tool", "unified_exec", "apps", "plugins", "remote_plugin", "browser_use", "browser_use_external",
    "browser_use_full_cdp_access", "in_app_browser", "computer_use", "image_generation", "view_image", "hooks",
    "skill_search", "skill_mcp_dependency_install", "tool_suggest", "sleep_tool", "multi_agent", "goals",
    "code_mode_host", "memories",
)
# event item types that mean the model did something other than answer
_TOOL_ITEMS = {"command_execution", "mcp_tool_call", "web_search", "file_change", "tool_call", "function_call",
               "local_shell_call", "computer_call", "image_generation_call", "custom_tool_call", "patch_apply"}
_STRIP_ENV_SUFFIXES = ("_API_KEY",)


class JudgeIsolationError(RuntimeError):
    pass


class JudgeCallError(RuntimeError):
    pass


@dataclass
class CodexResult:
    text: str
    structured: dict | None
    model: str
    effort: str
    usage: dict
    started_at: str
    latency_s: float
    event_types: list


def common_flags(model: str = MODEL, effort: str = EFFORT) -> list[str]:
    flags = ["-c", f'model="{model}"', "-c", f'model_reasoning_effort="{effort}"', "-c", 'web_search="disabled"',
             "-c", "mcp_servers={}", "-c", "skills.include_instructions=false", "-c", "skills.bundled.enabled=false"]
    for f in DISABLED_FEATURES:
        flags += ["--disable", f]
    return flags


def build_command(workdir: str, schema_path: str | None, out_path: str, model: str = MODEL, effort: str = EFFORT) -> list[str]:
    cmd = ["codex", "exec", "--ignore-user-config", "--ignore-rules", "--ephemeral", "--skip-git-repo-check",
           "-s", "read-only", "-C", workdir, "--json", "-o", out_path] + common_flags(model, effort)
    if schema_path:
        cmd += ["--output-schema", schema_path]
    return cmd + ["-"]


_HOME: str | None = None
_HOME_LOCK = threading.Lock()


def judge_home() -> str:
    """A private CODEX_HOME for this process: only a link to the user's
    auth.json, so no user config, skills, rules, memories or sessions."""
    global _HOME
    with _HOME_LOCK:
        return _HOME or _make_home()


def _make_home() -> str:
    global _HOME
    if _HOME is None:
        _HOME = tempfile.mkdtemp(prefix="rqa100-codexhome-")
        os.chmod(_HOME, 0o700)
        src = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"
        os.symlink(src, Path(_HOME) / "auth.json")
        atexit.register(shutil.rmtree, _HOME, True)
    return _HOME


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.endswith(_STRIP_ENV_SUFFIXES) and k != "VIRTUAL_ENV"}
    env["CODEX_HOME"] = judge_home()
    venv = os.environ.get("VIRTUAL_ENV")
    if venv and "PATH" in env:
        env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not p.startswith(venv))
    return env


def check_events(stdout: str) -> tuple[list[str], dict]:
    """Event types seen, usage; raises if any tool-like item appears."""
    types, usage = [], {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = ev.get("type", "")
        types.append(t)
        item = ev.get("item") or {}
        itype = item.get("type") or item.get("item_type") or ""
        if itype:
            types.append(f"item:{itype}")
        if itype in _TOOL_ITEMS:
            raise JudgeIsolationError(f"codex judge emitted a {itype} item")
        if t in ("turn.completed",) and isinstance(ev.get("usage"), dict):
            usage = ev["usage"]
        if t in ("error", "turn.failed"):
            raise JudgeCallError(f"codex error event: {json.dumps(ev)[:300]}")
    return types, usage


def call(system: str, prompt: str, schema: dict | None = None, *, model: str = MODEL, effort: str = EFFORT,
         timeout_s: int = 1800, retries: int = 3, backoff_s: float = 30.0) -> CodexResult:
    full = f"{system}\n\n---\n\n{prompt}"
    last: Exception | None = None
    for attempt in range(retries + 1):
        started = datetime.now(timezone.utc).isoformat()
        t0 = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix="rqa100-codex-") as d:
                work = Path(d) / "work"
                work.mkdir()
                schema_path = None
                if schema is not None:
                    schema_path = str(Path(d) / "schema.json")
                    Path(schema_path).write_text(json.dumps(schema))
                out_path = str(Path(d) / "last.txt")
                p = subprocess.run(build_command(str(work), schema_path, out_path, model, effort), input=full,
                                   capture_output=True, text=True, cwd=str(work), env=_env(), timeout=timeout_s)
                types, usage = check_events(p.stdout)
                if p.returncode != 0:
                    raise JudgeCallError(f"codex exit {p.returncode}: {p.stderr[-300:]}")
                text = Path(out_path).read_text() if Path(out_path).exists() else ""
            structured = None
            if schema is not None:
                try:
                    structured = json.loads(text)
                except json.JSONDecodeError as e:
                    raise JudgeCallError(f"codex output is not JSON: {text[:200]}") from e
            return CodexResult(text=text, structured=structured, model=model, effort=effort, usage=usage,
                               started_at=started, latency_s=round(time.monotonic() - t0, 3), event_types=types)
        except JudgeIsolationError:
            raise
        except (JudgeCallError, subprocess.TimeoutExpired) as e:
            last = e
            if attempt < retries:
                time.sleep(backoff_s * (2 ** attempt))
    raise JudgeCallError(f"codex failed after {retries + 1} attempts: {last}")
