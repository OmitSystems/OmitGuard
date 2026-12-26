from pathlib import Path

from tests.guard.leak.registry import HookMode, HookOutcome, HostProbe, register_host
from tests.guard.leak.surface import run_server


def _run(text: str, mode: HookMode, home: Path) -> HookOutcome:
    return run_server(text, mode, home).outcome


register_host(HostProbe("server", "strong", _run))
