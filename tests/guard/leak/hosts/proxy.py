from pathlib import Path

from tests.guard.leak.registry import HookMode, HookOutcome, HostProbe, register_host
from tests.guard.leak.surface import call_script, run_proxy


def _run(text: str, mode: HookMode, home: Path) -> HookOutcome:
    return run_proxy(call_script(text), mode, home).outcome


register_host(HostProbe("proxy", "strong", _run))
