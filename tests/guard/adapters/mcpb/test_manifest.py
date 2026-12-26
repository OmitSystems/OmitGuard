import hashlib
import json
import re
import shutil
import subprocess
import sys
import types as pytypes
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
ADAPTER = ROOT / "packages" / "omit-guard" / "adapters" / "mcpb"
MANIFEST = json.loads((ADAPTER / "manifest.json").read_text(encoding="utf-8"))


def _build_mod():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mcpb_build_bundle", ADAPTER / "build_bundle.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _fake_installer(calls):
    def install(target, tag, python_version):
        calls.append((target.name, tag))
        for rel in ("cryptography/__init__.py", "spacy/__init__.py", "omit_guard/mcp_server.py"):
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            (target / rel).write_text("")
    return install


@pytest.fixture
def fake_wheel(tmp_path):
    w = tmp_path / "w" / "model.whl"
    w.parent.mkdir()
    w.write_bytes(b"not a real wheel")
    return w


def _build(tmp_path, fake_wheel, platform="win32"):
    calls = []
    out = _build_mod().build_bundle(tmp_path / platform, platform=platform, model_wheel=fake_wheel,
                                    installer=_fake_installer(calls))
    return out, calls


def test_manifest_parses_and_names_python_server(tmp_path, fake_wheel):
    assert MANIFEST["server"]["type"] == "python"
    out, _ = _build(tmp_path, fake_wheel)
    assert (out / MANIFEST["server"]["entry_point"]).is_file()
    assert (out / "manifest.json").is_file()


def test_platforms_are_windows_and_macos_only():
    assert set(MANIFEST["compatibility"]["platforms"]) == {"win32", "darwin"}


def test_user_config_has_data_dir_only_and_no_secrets():
    cfg = MANIFEST["user_config"]
    assert set(cfg) == {"data_dir"}
    assert not cfg["data_dir"].get("required") and not cfg["data_dir"].get("sensitive")


def test_manifest_declares_no_hooks_and_no_network_permission():
    assert not {"hooks", "permissions", "network"} & set(MANIFEST)
    assert not {"hooks", "permissions", "network"} & set(MANIFEST["server"])


def test_bundle_carries_dependencies(tmp_path, fake_wheel):
    out, _ = _build(tmp_path, fake_wheel)
    assert (out / "server" / "lib" / "cryptography").exists()
    assert (out / "server" / "lib" / "omit_guard" / "mcp_server.py").exists()


def test_bundle_carries_model_wheel_and_runs_no_pip(tmp_path, fake_wheel):
    out, _ = _build(tmp_path, fake_wheel)
    assert (out / "server" / "model" / MANIFEST["server"]["mcp_config"]["env"]["OMIT_GUARD_BUNDLED_MODEL"].rsplit("/", 1)[1]).is_file()
    staged = [out / "server" / "main.py"]
    assert not any(re.search(r"pip|subprocess", p.read_text()) for p in staged)


def test_model_hash_is_enforced(tmp_path, fake_wheel):
    with pytest.raises(SystemExit):
        _build_mod().verified_model(fake_wheel)


@pytest.mark.parametrize("platform,expected", [
    ("win32", [("lib", "win_amd64")]),
    ("darwin", [("lib", "macosx_11_0_arm64"), ("lib-x86_64", "macosx_10_13_x86_64")]),
])
def test_bundle_carries_spacy_per_platform(tmp_path, fake_wheel, platform, expected):
    out, calls = _build(tmp_path, fake_wheel, platform)
    assert calls == expected
    assert (out / "server" / "lib" / "spacy").exists()


def test_manifest_env_sets_session_claude_desktop():
    assert MANIFEST["server"]["mcp_config"]["env"]["OMIT_GUARD_SESSION"] == "claude-desktop"


def test_manifest_args_pass_host_claude_desktop():
    args = MANIFEST["server"]["mcp_config"]["args"]
    assert args[args.index("--host") + 1] == "claude-desktop"


def test_description_states_unverified_and_names_install_step():
    text = MANIFEST["description"]
    assert "Unverified" in text and "Advisory" not in text and "omit-guard names install" in text


def test_pack_writes_a_zip_with_the_manifest(tmp_path, fake_wheel):
    out, _ = _build(tmp_path, fake_wheel)
    size = _build_mod().pack(out, tmp_path / "x.mcpb")
    assert size > 0 and "manifest.json" in zipfile.ZipFile(tmp_path / "x.mcpb").namelist()


def _fake_spacy(monkeypatch):
    import os

    def load(path):
        assert os.path.isfile(os.path.join(path, "config.cfg"))
        return pytypes.SimpleNamespace(pipe=lambda texts: [pytypes.SimpleNamespace(ents=[]) for _ in texts])
    monkeypatch.setitem(sys.modules, "spacy", pytypes.SimpleNamespace(load=load))


def _model_wheel(tmp_path):
    from omit_guard import names
    w = tmp_path / "wheel" / "m.whl"
    w.parent.mkdir()
    with zipfile.ZipFile(w, "w") as z:
        z.writestr("en_core_web_md/meta.json", json.dumps({"version": names.MODEL_VERSION}))
        z.writestr(f"en_core_web_md/en_core_web_md-{names.MODEL_VERSION}/config.cfg", "")
    return w


def _start(monkeypatch, wheel):
    from omit_guard import mcp_server, names
    (names.data_dir() / "names.json").write_text(json.dumps({"enabled": True}))
    names._reset_cache()
    monkeypatch.setenv("OMIT_GUARD_BUNDLED_MODEL", str(wheel))
    mcp_server._install_bundled_model()
    return mcp_server, names


def test_fresh_bundle_starts_names_on_from_bundled_wheel(tmp_path, monkeypatch):
    from omit_guard import names
    _fake_spacy(monkeypatch)
    w = _model_wheel(tmp_path)
    monkeypatch.setattr(names, "MODEL_SHA256", hashlib.sha256(w.read_bytes()).hexdigest())
    _, names = _start(monkeypatch, w)
    assert names.names_state() == "on"


def test_corrupt_bundled_wheel_fails_closed(tmp_path, monkeypatch):
    seed = "seed.user@example.test"
    _fake_spacy(monkeypatch)
    w = _model_wheel(tmp_path)
    mcp_server, names = _start(monkeypatch, w)
    assert names.names_state() == "missing"
    err, out = mcp_server.handle_call("guard_redact", {"text": f"mail {seed}"}, session_key="k" * 16)
    assert err and out == "GUARD_NAMES_MODEL_MISSING" and seed not in str(out)


def test_staged_entry_point_escapes_literal_placeholder(tmp_path, fake_wheel):
    out = _build_mod().build_bundle(tmp_path / "e", model_wheel=fake_wheel, installer=lambda *a: None)
    lib = out / "server" / "lib"
    src = ROOT / "packages" / "omit-guard" / "src" / "omit_guard"
    shutil.copytree(src, lib / "omit_guard", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "names.json").write_text('{"enabled": false}')
    code = (
        "import sys, runpy; sys.argv=['main.py']; "
        "sys.path.insert(0, %r); "
        "from omit_guard.mcp_server import handle_call; "
        "print(handle_call('guard_redact', {'text': 'see <PERSON_1> now'}, session_key='k'*16)[1]['text'])"
    ) % str(lib)
    import os
    env = dict(os.environ, OMIT_DATA_DIR=str(tmp_path / "d"))
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert "<LITERAL:PERSON_1>" in p.stdout, p.stderr


def test_no_dash_or_arrow_characters():
    banned = ("\u2014", "\u2013", "\u2192", "\u2190", "\u21d2")
    for p in [*ADAPTER.glob("*"), Path(__file__)]:
        if p.is_file():
            assert not any(c in p.read_text(encoding="utf-8") for c in banned), p


def test_adapter_imports_only_api():
    body = "".join(p.read_text(encoding="utf-8") for p in ADAPTER.glob("*.py"))
    for banned in ("api.trace", "trace_all", "policy_remove"):
        assert banned not in body


def _dist_info_installer(target, tag, python_version):
    d = target / "fakepkg-1.2.3.dist-info"
    d.mkdir(parents=True)
    (d / "METADATA").write_text("Metadata-Version: 2.1\nName: fakepkg\nVersion: 1.2.3\nLicense: MIT\n")


def test_bundle_ships_notice_and_generated_third_party_listing(tmp_path, fake_wheel):
    out = _build_mod().build_bundle(tmp_path / "n", model_wheel=fake_wheel, installer=_dist_info_installer)
    assert (out / "NOTICE").read_text(encoding="utf-8") == (ROOT / "packages" / "omit-guard" / "NOTICE").read_text(encoding="utf-8")
    listing = (out / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    assert "fakepkg 1.2.3 (MIT)" in listing
    assert "No licence file shipped by this package." in listing


def _licensed_installer(target, tag, python_version):
    _dist_info_installer(target, tag, python_version)
    d = target / "fakepkg-1.2.3.dist-info"
    (d / "RECORD").write_text("fakepkg-1.2.3.dist-info/LICENSE,,\nfakepkg-1.2.3.dist-info/NOTICE.txt,,\n")
    (d / "LICENSE").write_text("MIT License\nCopyright (c) 2020 Fake Author\n")
    (d / "NOTICE.txt").write_text("Fake notice text\n")


def test_third_party_listing_includes_licence_texts(tmp_path, fake_wheel):
    out = _build_mod().build_bundle(tmp_path / "l", model_wheel=fake_wheel, installer=_licensed_installer)
    listing = (out / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    assert "Copyright (c) 2020 Fake Author" in listing and "Fake notice text" in listing
    assert "No licence file shipped" not in listing


def test_notice_says_the_full_list_ships_in_the_bundle():
    assert "THIRD_PARTY_LICENSES.txt" in (ROOT / "packages" / "omit-guard" / "NOTICE").read_text(encoding="utf-8")
