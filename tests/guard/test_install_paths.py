import os
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def fake_run(monkeypatch, request):
    import omit_guard.install as install

    globals()["install"] = install
    globals()["PreflightError"] = install.PreflightError
    globals()["ensure_persistent_install"] = install.ensure_persistent_install
    globals()["is_temporary_environment"] = install.is_temporary_environment
    calls = []

    def fake(argv):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(install, "_run", fake)
    monkeypatch.setattr(install, "calls", calls, raising=False)
    monkeypatch.setattr(install.shutil, "which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    if "tmp_path" in request.fixturenames:
        tmp = request.getfixturevalue("tmp_path")
        monkeypatch.setattr(install, "tempfile", SimpleNamespace(gettempdir=lambda: str(tmp / "tmp")))
    yield


def test_uvx_install_is_pinned_and_returns_only_persistent_paths(tmp_path, monkeypatch):
    cache = tmp_path / "uv-cache"
    persistent = tmp_path / "tools" / "omit-guard"
    python = persistent / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.write_text("")
    monkeypatch.setattr(install, "package_version", lambda: "1.2.3")
    monkeypatch.setattr(install, "is_temporary_environment", lambda *args: True)
    monkeypatch.setattr(install, "_uv_cache_dir", lambda: cache)
    monkeypatch.setattr(install, "persistent_console", lambda: str(tmp_path / "bin" / "omit-guard"))
    monkeypatch.setattr(install, "_tool_python", lambda: str(python))
    monkeypatch.setattr(install, "_on_user_path", lambda: True)
    paths = ensure_persistent_install()
    assert paths.python == str(python) and paths.console.endswith("omit-guard")
    assert ["uv", "tool", "install", "omit-guard==1.2.3"] in install.calls
    assert all(not Path(p).is_relative_to(cache) and not Path(p).is_relative_to(tmp_path / "tmp") for p in (paths.python, paths.console))


def test_no_uv_prints_only_pipx_alternative(monkeypatch):
    monkeypatch.setattr(install, "package_version", lambda: "1.2.3")
    monkeypatch.setattr(install, "_persistent_or_none", lambda: None)
    monkeypatch.setattr(install.shutil, "which", lambda name: None if name == "uv" else "/bin/omit-guard")
    with pytest.raises(PreflightError) as caught:
        ensure_persistent_install()
    assert str(caught.value) == "pipx install omit-guard==1.2.3"


def test_temp_and_uv_cache_are_never_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "_uv_cache_dir", lambda: tmp_path / "uv-cache")
    monkeypatch.setattr(install.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    assert is_temporary_environment(tmp_path / "uv-cache" / "python.exe", None) is True
    assert is_temporary_environment(tmp_path / "tmp" / "python.exe", None) is True


def test_console_missing_after_uv_install_requests_path_update(monkeypatch):
    monkeypatch.setattr(install, "_persistent_or_none", lambda: None)
    monkeypatch.setattr(install, "package_version", lambda: "1.2.3")
    monkeypatch.setattr(install.shutil, "which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    monkeypatch.setattr(install, "_run", lambda argv: type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})())
    with pytest.raises(PreflightError) as caught:
        ensure_persistent_install()
    assert str(caught.value) == "uv tool update-shell"


def test_console_resolution_uses_argument_list_and_no_shell():
    assert all(isinstance(call, list) for call in install.calls)
    assert all(call[0] in {"uv", "pipx", "omit-guard"} for call in install.calls)
