import json

import pytest

from rqa100 import claude_cli as cc

M = cc.MODEL


def _stream(tools, mcp=(), blocks=({"type": "text", "text": "ok"},), model=M, server_tools=None):
    init = {"type": "system", "subtype": "init", "tools": list(tools), "mcp_servers": list(mcp), "model": model}
    asst = {"type": "assistant", "message": {"content": list(blocks)}}
    usage = {"server_tool_use": server_tools or {"web_search_requests": 0, "web_fetch_requests": 0}}
    res = {"type": "result", "subtype": "success", "is_error": False, "result": "ok", "usage": usage}
    return "\n".join(json.dumps(x) for x in (init, asst, res))


def test_clean_stream_passes():
    cc.parse_stream(_stream([]), M)
    cc.parse_stream(_stream(["StructuredOutput"], blocks=[{"type": "tool_use", "name": "StructuredOutput"}]), M, structured=True)


@pytest.mark.parametrize("tools", [["Read"], ["WebSearch"], ["Bash", "StructuredOutput"]])
def test_any_real_tool_is_rejected(tools):
    with pytest.raises(cc.JudgeIsolationError):
        cc.parse_stream(_stream(tools), M, structured=True)


def test_structured_tool_not_allowed_without_schema():
    with pytest.raises(cc.JudgeIsolationError):
        cc.parse_stream(_stream(["StructuredOutput"]), M, structured=False)


def test_mcp_server_is_rejected():
    with pytest.raises(cc.JudgeIsolationError):
        cc.parse_stream(_stream([], mcp=[{"name": "exa", "status": "connected"}]), M)


@pytest.mark.parametrize("block", [{"type": "tool_use", "name": "WebFetch"}, {"type": "server_tool_use", "name": "web_search"}])
def test_tool_blocks_are_rejected(block):
    with pytest.raises(cc.JudgeIsolationError):
        cc.parse_stream(_stream(["StructuredOutput"], blocks=[block]), M, structured=True)


def test_server_tool_usage_is_rejected():
    with pytest.raises(cc.JudgeIsolationError):
        cc.parse_stream(_stream([], server_tools={"web_search_requests": 1}), M)


def test_wrong_model_is_an_error():
    with pytest.raises(cc.JudgeCallError):
        cc.parse_stream(_stream([], model="claude-sonnet-5-5"), M)


def test_command_pins_isolation_flags():
    cmd = cc.build_command("sys", {"type": "object"})
    for flag in ["--tools", "--strict-mcp-config", "--safe-mode", "--disable-slash-commands",
                 "--no-session-persistence", "--system-prompt", "--json-schema"]:
        assert flag in cmd
    assert cmd[cmd.index("--tools") + 1] == ""
    assert cmd[cmd.index("--model") + 1] == M and cmd[cmd.index("--effort") + 1] == cc.EFFORT


def test_judge_env_drops_keys(monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "y")
    env = cc._judge_env()
    assert "EXA_API_KEY" not in env and "ANTHROPIC_API_KEY" not in env
