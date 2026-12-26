import re

from tests.guard.adapters.hermes.conftest import HERMES_DIR, FakeCtx


def test_register_exposes_exactly_four_tools(ctx):
    assert set(ctx.tools) == {"guard_fetch", "guard_redact", "guard_policy", "guard_status"}
    assert not any("trace" in n or "reveal" in n or "restore" in n for n in ctx.tools)
    assert set(ctx.cli) == {"omit"}
    assert set(ctx.hooks) == {"transform_tool_result", "transform_llm_output"}


def test_manifest_matches_registration(ctx):
    text = (HERMES_DIR / "plugin.yaml").read_text()
    assert re.search(r"^name: omit-guard$", text, re.M)
    for n in ctx.tools:
        assert f"  - {n}" in text
    for h in ctx.hooks:
        assert f"  - {h}" in text


def test_no_restore_module():
    assert not (HERMES_DIR / "restore.py").exists()


def _install_names(tmp_path, monkeypatch, delay):
    import hashlib
    import json
    import sys
    import time
    import types
    import zipfile
    from omit_guard import names

    def load(path):
        time.sleep(delay)
        return types.SimpleNamespace(pipe=lambda texts: [types.SimpleNamespace(ents=[]) for _ in texts])
    monkeypatch.setitem(sys.modules, "spacy", types.SimpleNamespace(load=load))
    w = tmp_path / "m.whl"
    with zipfile.ZipFile(w, "w") as z:
        z.writestr("en_core_web_md/meta.json", json.dumps({"version": names.MODEL_VERSION}))
        z.writestr(f"en_core_web_md/en_core_web_md-{names.MODEL_VERSION}/config.cfg", "")
    monkeypatch.setattr(names, "MODEL_SHA256", hashlib.sha256(w.read_bytes()).hexdigest())
    names.install(consent=lambda u, s: True, from_wheel=w)
    (tmp_path / "names.json").write_text(json.dumps({"enabled": True}))
    names._reset_cache()
    return names


def test_cold_names_load_beyond_hook_timeout_withholds(gate, tmp_path, monkeypatch):
    _install_names(tmp_path, monkeypatch, 0.6)
    monkeypatch.setattr(gate, "HOOK_TIMEOUT_S", 0.2)
    assert gate.redact_result("t", {}, "hello") == "[omit-guard: redaction failed, content withheld]"


def test_register_warms_names_so_first_result_is_not_withheld(plugin, gate, tmp_path, monkeypatch):
    import threading
    names = _install_names(tmp_path, monkeypatch, 0.6)
    monkeypatch.setattr(gate, "HOOK_TIMEOUT_S", 0.2)
    before = {t for t in threading.enumerate()}
    plugin.register(FakeCtx())
    for t in set(threading.enumerate()) - before:
        t.join(5)
    assert names.load_seconds >= 0.5
    assert gate.redact_result("t", {}, "hello") == "hello"

