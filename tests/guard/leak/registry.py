import importlib
import os
import pkgutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

HookMode = Literal["normal", "slow", "killed"]

_REPO = Path(__file__).resolve().parents[3]
ADAPTERS_ROOT = _REPO / "packages" / "omit-guard" / "adapters"
NO_HOOK_ADAPTERS: frozenset[str] = frozenset({"mcpb"})


@dataclass(frozen=True)
class HookOutcome:
    model_visible: str
    stderr: str
    files: tuple[Path, ...]


@dataclass(frozen=True)
class HostProbe:
    name: str
    strength_claim: Literal["strong", "advisory", "unverified"]
    run_hook: Callable[[str, HookMode, Path], HookOutcome]
    redacts_in_hook: bool = True


def gate_claim(host: str) -> Literal["strong", "advisory", "unverified"]:
    from omit_guard.gate import GATE
    rank = {"Unverified": 0, "Advisory": 1, "Strong": 2}
    return ("unverified", "advisory", "strong")[min(rank[v] for v in GATE[host].values())]


HOSTS: dict[str, HostProbe] = {}


def register_host(probe: HostProbe) -> None:
    if probe.name in HOSTS:
        raise ValueError(f"host already registered: {probe.name}")
    HOSTS[probe.name] = probe


def load_host_probes() -> dict[str, HostProbe]:
    from tests.guard.leak import hosts
    for m in pkgutil.iter_modules(hosts.__path__):
        importlib.import_module(f"{hosts.__name__}.{m.name}")
    return HOSTS


def probe_env(data_dir: Path, *, home: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(_REPO / "packages" / "omit-guard" / "src")
    env["OMIT_DATA_DIR"] = str(data_dir)
    if home is not None:
        env["HOME"] = env["USERPROFILE"] = str(home)
    return env
