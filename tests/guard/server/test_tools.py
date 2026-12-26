import ast
import json
import re
from importlib.metadata import version
from pathlib import Path

from .conftest import SEED


def _mod():
    from omit_guard import mcp_server
    return mcp_server


def test_mcp_version_pinned():
    toml = (Path(__file__).resolve().parents[3] / "packages/omit-guard/pyproject.toml").read_text()
    assert '"mcp>=1.27,<2"' in toml
    major, minor = (int(x) for x in version("mcp").split(".")[:2])
    assert major == 1 and minor >= 27


def test_lists_exactly_four_tools(server_proc):
    names = [t["name"] for t in server_proc().list_tools()]
    assert sorted(names) == ["guard_fetch", "guard_policy", "guard_redact", "guard_status"]


def test_no_reveal_or_trace_tool(server_proc):
    blob = json.dumps(server_proc().list_tools()).lower()
    for word in ("reveal", "trace", "restore", "unmask", "policy_remove"):
        assert word not in blob


def test_schemas_closed():
    for t in _mod().TOOLS:
        assert t.inputSchema["additionalProperties"] is False
    assert {t.name: t.inputSchema.get("required") for t in _mod().TOOLS} == {
        "guard_fetch": ["source"], "guard_redact": ["text"], "guard_policy": ["add"], "guard_status": None}


def test_redact_round(env):
    err, out = _mod().handle_call("guard_redact", {"text": f"mail {SEED}"}, session_key="c1test")
    assert not err and SEED not in out["text"] and out["counts"]["EMAIL_ADDRESS"] == 1


def test_fetch_shape_through_seam(env, monkeypatch):
    from omit_guard import api
    from omit_guard.types import FetchResult
    monkeypatch.setattr(api, "fetch", lambda s, *, session_key, types=None: FetchResult(
        "to <EMAIL_ADDRESS_1>", {"EMAIL_ADDRESS": 1}, "a.txt", "text"))
    err, out = _mod().handle_call("guard_fetch", {"source": "x"}, session_key="c1test")
    assert not err and set(out) == {"text", "counts", "source_label", "kind"}


def test_status_fields(env):
    err, out = _mod().handle_call("guard_status", {}, session_key="c1test")
    assert set(out) == {"tier", "names", "types", "gate", "gate_note", "limits", "tier_fell_back"}


def test_status_note_says_strong_is_proxy_only(env, monkeypatch):
    from omit_guard import gate
    assert "wrapped by omit-guard proxy" in gate.note_for("claude-code")
    assert gate.note_for("codex") is None


def test_status_gate_from_host_table(env, monkeypatch):
    monkeypatch.setattr("omit_guard.gate.gate_for", lambda h: {"mcp": "Strong"} if h == "hostx" else {"mcp": "Unverified"})
    m = _mod()
    assert m.build_status(session_key="c1test", host="hostx")["gate"] == {"mcp": "Strong"}
    assert m.build_status(session_key="c1test", host=None)["gate"] == {"mcp": "Unverified"}


def test_names_missing_redact_fails_closed(names_missing, server_proc):
    s = server_proc()
    res = s.call_tool("guard_redact", {"text": SEED})
    assert res["isError"] and res["content"][0]["text"] == "GUARD_NAMES_MODEL_MISSING"
    assert SEED not in json.dumps(res)
    assert json.loads(s.call_tool("guard_status", {})["content"][0]["text"])["names"] == "missing"


def test_names_missing_fetch_fails_closed(names_missing, server_proc, tmp_path_factory):
    f = tmp_path_factory.mktemp("src") / "a.txt"
    f.write_text(SEED)
    res = server_proc().call_tool("guard_fetch", {"source": str(f)})
    assert res["isError"] and res["content"][0]["text"] == "GUARD_NAMES_MODEL_MISSING"


def test_server_module_never_imports_human_only_api():
    tree = ast.parse(Path(_mod().__file__).read_text())
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"trace", "trace_all", "policy_remove"}


def test_startup_installs_bundled_model_when_missing(names_missing, monkeypatch, tmp_path):
    from omit_guard import names
    seen = []
    monkeypatch.setattr(names, "install_local", lambda p: seen.append(p))
    monkeypatch.setenv("OMIT_GUARD_BUNDLED_MODEL", str(tmp_path / "w.whl"))
    _mod()._install_bundled_model()
    assert seen == [tmp_path / "w.whl"]


def test_startup_skips_install_when_not_missing(monkeypatch, tmp_path):
    from omit_guard import names
    seen = []
    monkeypatch.setattr(names, "install_local", lambda p: seen.append(p))
    monkeypatch.setenv("OMIT_GUARD_BUNDLED_MODEL", str(tmp_path / "w.whl"))
    _mod()._install_bundled_model()
    assert seen == []


def test_startup_bundled_model_failure_stays_missing_and_fails_closed(names_missing, server_proc, tmp_path):
    s = server_proc({"OMIT_GUARD_BUNDLED_MODEL": str(tmp_path / "absent.whl")})
    res = s.call_tool("guard_redact", {"text": SEED})
    assert res["isError"] and res["content"][0]["text"] == "GUARD_NAMES_MODEL_MISSING"


def test_status_types_include_policy_add(env):
    m = _mod()
    assert "ORG" not in m.handle_call("guard_status", {}, session_key="c1test")[1]["types"]
    m.handle_call("guard_policy", {"add": ["ORG"]}, session_key="c1test")
    assert "ORG" in m.handle_call("guard_status", {}, session_key="c1test")[1]["types"]
    assert "ORG" not in m.handle_call("guard_status", {}, session_key="other1")[1]["types"]
