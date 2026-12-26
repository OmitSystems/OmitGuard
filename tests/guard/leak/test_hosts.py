import pytest

from tests.guard.leak.registry import ADAPTERS_ROOT, HOSTS, NO_HOOK_ADAPTERS, load_host_probes
from tests.guard.leak.scan import new_seed, scan, scan_tree

_PROBE_NAME = {"claude": "claude-code"}


@pytest.mark.parametrize("mode", ["normal", "slow", "killed"])
def test_host_hook_leaks_nothing(probe, mode, tmp_path):
    seed = new_seed()
    out = probe.run_hook(f"From: Bob <{seed}>", mode, tmp_path)
    leaks = scan({"model_visible": out.model_visible, "stderr": out.stderr}, seed) + [
        str(p) for p in scan_tree(tmp_path, seed)
    ]
    if mode == "normal":
        if probe.redacts_in_hook:
            assert "<EMAIL_ADDRESS_1>" in out.model_visible
        else:
            assert "Use guard_fetch" in out.model_visible
        assert leaks == []
    elif leaks and probe.strength_claim != "strong":
        pytest.xfail(f"{probe.name}: raw passes on {mode}; claim is {probe.strength_claim}")
    else:
        assert leaks == []


def test_every_adapter_dir_has_a_registered_probe():
    load_host_probes()
    adapters = {p.name for p in ADAPTERS_ROOT.iterdir() if p.is_dir()} - NO_HOOK_ADAPTERS
    assert {_PROBE_NAME.get(a, a) for a in adapters} <= set(HOSTS)


def test_builtin_surfaces_registered():
    load_host_probes()
    assert {"server", "proxy", "proxy_url"} <= set(HOSTS)
