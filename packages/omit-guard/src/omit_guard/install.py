from __future__ import annotations

import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import names, proxy
from .errors import GuardError
from .gate import gate_for
from .setup_flow import run_setup

_CONSOLE = "omit-guard"
_PIPX_INSTALL = "pipx install omit-guard=={version}"
_UV_SHELL = "uv tool update-shell"
_PIPX_PATH = "pipx ensurepath"
_REJECT = "uv tool install omit-guard or pipx install omit-guard"
_LIMIT_S = 60

CLAUDE_MARKETPLACE = "OmitSystems/OmitGuard"
CLAUDE_PLUGIN = "omit-guard@omit"
_HERMES_PLUGIN_NAME = "omit-guard"
HERMES_PLUGIN = "OmitSystems/OmitGuard#packages/omit-guard/adapters/hermes"
_AGENT_MARKERS = ("OMIT_GUARD_AGENT", "CLAUDECODE")
CLAUDE_MANUAL_STEPS = (
    "Python 3.11 or newer",
    "pip install ./packages/omit-guard",
    "claude plugin marketplace add ./packages/omit-guard/adapters/claude",
    "claude plugin install omit-guard@<marketplace name printed by the add command>",
    "claude plugin list",
    "omit-guard setup",
)
HERMES_MANUAL_STEPS = (
    "Python 3.11 or newer",
    "<hermes uv> pip install --python <hermes venv>/bin/python ./packages/omit-guard",
    "hermes plugins install \"file:///<path to your clone>#packages/omit-guard/adapters/hermes\" --yes-deps --enable",
    "omit-guard setup",
)
_OTHER_MANUAL_STEPS = (
    "Agent Guard has a one-command install for Claude Code and Hermes only.",
    "For any other MCP host, follow the manual host guide:",
    "Python 3.11 or newer",
    "pip install ./packages/omit-guard",
    "omit-guard proxy --host <your host> -- <server command>",
    "omit-guard setup",
)


@dataclass(frozen=True)
class InstallPaths:
    python: str
    console: str


class PreflightError(RuntimeError):
    pass


def _print_manual(manual: tuple[str, ...]) -> None:
    for line in manual:
        print(line)


def _failed(proc: subprocess.CompletedProcess, manual: tuple[str, ...]) -> int:
    text = (proc.stdout or proc.stderr or "").strip().splitlines()
    if text:
        print(f"exit {proc.returncode}: {ascii(text[0])}")
    else:
        print(f"exit {proc.returncode}")
    _print_manual(manual)
    return 2


def _list_entries(text: str) -> set[str]:
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = next((value for value in data.values() if isinstance(value, list)), [])
    else:
        rows = None
    entries: set[str] = set()
    if rows is not None:
        for row in rows:
            if isinstance(row, str):
                entries.add(row)
            elif isinstance(row, dict):
                entries.update(
                    value for value in (row.get(k) for k in ("id", "name", "plugin"))
                    if isinstance(value, str)
                )
    else:
        for line in text.splitlines():
            entries.update(line.split())
    return entries


def _preflight(manual: tuple[str, ...]) -> bool:
    if any(os.environ.get(marker) for marker in _AGENT_MARKERS):
        print("refusing to install from inside an agent session")
        _print_manual(manual)
        return False
    if sys.version_info < (3, 11):
        major, minor = sys.version_info[0], sys.version_info[1]
        print(f"Python 3.11 or newer is required, found {major}.{minor}")
        _print_manual(manual)
        return False
    return True


def install_claude(scope: str, paths: InstallPaths) -> int:
    try:
        base = proxy.resolve_cmd(["claude"])
    except GuardError:
        _print_manual(CLAUDE_MANUAL_STEPS)
        return 2
    marketplace = _run([*base, "plugin", "marketplace", "add", CLAUDE_MARKETPLACE])
    plugin = None
    if marketplace.returncode == 0:
        plugin = _run([*base, "plugin", "install", CLAUDE_PLUGIN, "--scope", scope])
    if marketplace.returncode == 0 and (plugin is None or plugin.returncode == 0):
        return 0
    listing = _run([*base, "plugin", "list"])
    if CLAUDE_PLUGIN in _list_entries(listing.stdout):
        return 0
    return _failed(plugin if plugin is not None else marketplace, CLAUDE_MANUAL_STEPS)


def install_hermes() -> int:
    try:
        base = proxy.resolve_cmd(["hermes"])
    except GuardError:
        _print_manual(HERMES_MANUAL_STEPS)
        return 2
    proc = _run([*base, "plugins", "install", HERMES_PLUGIN, "--yes-deps", "--enable"])
    if proc.returncode == 0:
        return 0
    listing = _run([*base, "plugins", "list"])
    if _HERMES_PLUGIN_NAME in _list_entries(listing.stdout):
        return 0
    return _failed(proc, HERMES_MANUAL_STEPS)


def run_install(host: str, scope: str, prompt: Callable[[str], str], is_console: bool) -> int:
    manual = None
    if host == "claude-code":
        manual = CLAUDE_MANUAL_STEPS
    elif host == "hermes":
        manual = HERMES_MANUAL_STEPS
    if manual is None:
        _print_manual(_OTHER_MANUAL_STEPS)
        return 2
    if not is_console:
        print("run this from a terminal")
        _print_manual(manual)
        return 2
    if not _preflight(manual):
        return 2
    if host == "claude-code":
        try:
            paths = ensure_persistent_install()
        except PreflightError as e:
            _print_manual(manual)
            print(e)
            if str(e) in (_UV_SHELL, _PIPX_PATH):
                print("omit-guard is not on your PATH: run that, open a new terminal and run this install again")
            return 2
        rc = install_claude(scope, paths)
    else:
        rc = install_hermes()
    if rc != 0:
        return rc
    setup_rc = run_setup(prompt, True, [host])
    print(f"builtin: {gate_for(host)['builtin']}")
    if setup_rc != 0 or names.names_state() != "on":
        return 1
    return 0


def package_version() -> str:
    return importlib.metadata.version("omit-guard")


def _run(argv: Sequence[str]) -> subprocess.CompletedProcess:
    argv = list(argv)
    # uv tool install downloads spaCy
    limit = 600 if argv[:3] == ["uv", "tool", "install"] else _LIMIT_S
    # files, not pipes: claude.cmd leaves a child holding a pipe open long after the timeout kills cmd.exe
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            proc = subprocess.run(argv, shell=False, stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=limit)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(argv, 124, "", f"timed out after {limit} s")
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(argv, proc.returncode, out.read().decode("utf-8", "replace"),
                                           err.read().decode("utf-8", "replace"))


def _output(argv: Sequence[str]) -> str:
    try:
        proc = _run(argv)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _uv_cache_dir() -> str:
    return _output(["uv", "cache", "dir"])


def _uv_tool_dir() -> str:
    return _output(["uv", "tool", "dir"])


def _pipx_home() -> str:
    return _output(["pipx", "environment", "--value", "PIPX_HOME"])


def _under(path: Path, root: str | Path | None) -> bool:
    return bool(root) and path.is_relative_to(Path(root))


def is_temporary_environment(executable: Path | None = None, console: Path | None = None) -> bool:
    cache = _uv_cache_dir()
    temp = tempfile.gettempdir()
    venv = os.environ.get("VIRTUAL_ENV")
    if venv and (_under(Path(venv), cache) or _under(Path(venv), temp)):
        return True
    return any(
        path is not None and (_under(Path(path), cache) or _under(Path(path), temp))
        for path in (executable, console)
    )


def persistent_console() -> str:
    return proxy.resolve_cmd([_CONSOLE])[0]


def _shebang_python(console: Path) -> str:
    try:
        first = console.read_text(encoding="utf-8", errors="replace").splitlines()[0]
    except (OSError, IndexError, UnicodeDecodeError, ValueError):
        return ""
    if not first.startswith("#!"):
        return ""
    interp = first[2:].strip().split()[0]
    if interp.startswith("/") and Path(interp).name.startswith("python") and Path(interp).exists():
        return interp
    return ""


def _venv_python(venv: Path) -> str:
    exe = venv / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
    return str(exe) if exe.exists() else ""


def _temporary(path) -> bool:
    value = Path(path)
    return _under(value, _uv_cache_dir()) or _under(value, tempfile.gettempdir())


def _tool_python() -> str:
    try:
        console = Path(persistent_console())
    except (GuardError, OSError, ValueError):
        console = None
    if console is not None and not _temporary(console):
        if os.name == "nt":
            sibling = console.parent / "python.exe"
            if sibling.exists() and not _temporary(sibling):
                return str(sibling)
        else:
            shebang = _shebang_python(console)
            if shebang and not _temporary(shebang):
                return shebang
    candidates = []
    uv_dir = _uv_tool_dir()
    if uv_dir:
        candidates.append(Path(uv_dir) / _CONSOLE)
    pipx_home = _pipx_home()
    if pipx_home:
        candidates.append(Path(pipx_home) / "venvs" / _CONSOLE)
    for venv in candidates:
        found = _venv_python(venv)
        if found and not _temporary(found):
            return found
    return ""


def _console_beside(python: str) -> str:
    sibling = Path(python).parent / ("omit-guard.exe" if os.name == "nt" else "omit-guard")
    return str(sibling) if sibling.exists() else ""


def persistent_interpreter() -> str:
    found = _tool_python()
    if not found:
        raise GuardError("GUARD_SOURCE_UNREADABLE")
    return found


def _persistent_or_none() -> InstallPaths | None:
    try:
        python = _tool_python()
        console = persistent_console()
    except (GuardError, OSError, ValueError):
        return None
    if not python or not console:
        return None
    if _temporary(console):
        console = _console_beside(python) or console
    return InstallPaths(python=python, console=console)


def _checked(paths: InstallPaths) -> InstallPaths:
    cache = _uv_cache_dir()
    temp = tempfile.gettempdir()
    for value in (paths.python, paths.console):
        if _under(Path(value), cache) or _under(Path(value), temp):
            raise PreflightError(_REJECT)
    return paths


def _on_user_path() -> bool:
    # uvx puts its temporary environment first on PATH, and the hooks will not have it
    roots = [os.path.realpath(r) for r in (_uv_cache_dir(), tempfile.gettempdir()) if r]
    dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep)
            if os.path.isabs(d) and not any(_under(Path(os.path.realpath(d)), r) for r in roots)]
    return proxy._search(_CONSOLE, dirs) is not None


def _reachable(paths: InstallPaths) -> InstallPaths:
    paths = _checked(paths)
    if not _on_user_path():
        raise PreflightError(_PIPX_PATH if _under(Path(paths.python), _pipx_home()) else _UV_SHELL)
    return paths


def ensure_persistent_install() -> InstallPaths:
    paths = _persistent_or_none()
    if paths is not None and not is_temporary_environment(Path(paths.python), Path(paths.console)):
        return _reachable(paths)
    version = package_version()
    if not shutil.which("uv"):
        raise PreflightError(_PIPX_INSTALL.format(version=version))
    proc = _run(["uv", "tool", "install", f"omit-guard=={version}"])
    paths = _persistent_or_none()
    if proc.returncode != 0:
        raise PreflightError(f"uv tool install omit-guard=={version} failed with exit {proc.returncode}")
    if paths is None:
        if not shutil.which(_CONSOLE):
            raise PreflightError(_UV_SHELL)
        raise PreflightError(_REJECT)
    return _reachable(paths)
