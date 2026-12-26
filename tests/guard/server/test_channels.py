import ast
import json
from pathlib import Path

from .conftest import SEED


def test_unreadable_source_error_is_code_only(server_proc, tmp_path_factory):
    s = server_proc()
    res = s.call_tool("guard_fetch", {"source": str(tmp_path_factory.mktemp("src") / f"{SEED}.bin")})
    assert res["isError"] and res["content"][0]["text"] == "GUARD_SOURCE_UNREADABLE"
    assert SEED not in json.dumps(res) and SEED not in s.stderr()


def test_invalid_arguments_do_not_echo_input(server_proc):
    s = server_proc()
    res = s.call_tool("guard_redact", {"text": SEED, "extra": SEED})
    assert res["isError"] and res["content"][0]["text"] == "GUARD_BAD_ARGUMENT"
    assert SEED not in json.dumps(res) and SEED not in s.stderr()


def test_stderr_codes_and_counts_only(server_proc):
    s = server_proc()
    s.call_tool("guard_redact", {"text": f"x {SEED}"})
    err = s.stderr()
    assert "tool=guard_redact code=OK counts=EMAIL_ADDRESS:1" in err
    assert SEED not in err and "example.test" not in err


def test_mcp_sdk_logger_silent(server_proc):
    s = server_proc()
    s.call_tool("guard_redact", {"text": f"x {SEED}"})
    err = s.stderr()
    assert "Processing request" not in err and "INFO" not in err and "DEBUG" not in err and SEED not in err


def test_stdout_is_only_jsonrpc(server_proc):
    s = server_proc()
    s.list_tools()
    s.call_tool("guard_redact", {"text": SEED})
    s.p.stdin.close()
    out = s.p.stdout.read()
    assert all(json.loads(l)["jsonrpc"] == "2.0" for l in out.splitlines())


def test_no_print_calls():
    from omit_guard import mcp_server
    assert not [n for n in ast.walk(ast.parse(Path(mcp_server.__file__).read_text()))
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "print"]


def test_unknown_tool_name_not_logged(server_proc):
    s = server_proc()
    res = s.call_tool(SEED, {})
    assert res["isError"]
    err = s.stderr()
    assert SEED not in err and "tool=unknown code=GUARD_BAD_ARGUMENT" in err
