import sys

import pytest

from tests.guard.leak import registry
from tests.guard.leak.registry import (
    ADAPTERS_ROOT, NO_HOOK_ADAPTERS, HookOutcome, HostProbe, probe_env,
)


def _probe(name):
    return HostProbe(name, "unverified", lambda t, m, h: HookOutcome("", "", ()))


def test_register_and_duplicate_rejected(monkeypatch):
    monkeypatch.setattr(registry, "HOSTS", {})
    registry.register_host(_probe("x"))
    with pytest.raises(ValueError):
        registry.register_host(_probe("x"))


def test_adapters_root_points_at_packages():
    assert ADAPTERS_ROOT.parts[-3:] == ("packages", "omit-guard", "adapters")


def test_probe_env_has_pythonpath_and_data_dir(tmp_path):
    e = probe_env(tmp_path / "d", home=tmp_path / "h")
    assert e["OMIT_DATA_DIR"] == str(tmp_path / "d")
    assert "packages" in e["PYTHONPATH"]
    assert e["HOME"] == str(tmp_path / "h") and e["USERPROFILE"] == str(tmp_path / "h")


def test_load_host_probes_imports_each_module_once(monkeypatch):
    import tests.guard.leak.hosts as hosts_pkg
    monkeypatch.setattr(registry, "HOSTS", {})
    mod = "_h0_throwaway"
    f = registry.Path(hosts_pkg.__path__[0]) / f"{mod}.py"
    f.write_text(
        "from tests.guard.leak.registry import HostProbe, HookOutcome, register_host\n"
        "register_host(HostProbe('throwaway', 'unverified', lambda t, m, h: HookOutcome('', '', ())))\n"
    )
    try:
        assert "throwaway" in registry.load_host_probes()
        assert "throwaway" in registry.load_host_probes()
    finally:
        f.unlink()
        sys.modules.pop(f"tests.guard.leak.hosts.{mod}", None)


def test_no_hook_adapters_is_exactly_mcpb():
    assert NO_HOOK_ADAPTERS == {"mcpb"}
