import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

from . import api
from .gate import PROXY_NOTE, gate_for
from .patterns import PatternDetector
from .wrap.types import (
    SETUP_STATE_FILE,
    STDIO_WRITE_HOSTS,
    URL_WRITE_HOSTS,
    BackupRecord,
    Entry,
    Found,
)

_WITHHELD = "<withheld>"
_NAMES = r"(?:key|token|secret|passw|pwd|auth|credential|cookie)"
_CREDENTIAL = re.compile(_NAMES, re.I)
_USERINFO = re.compile(r"(?<=://)[^/?#\s]+(?=@)")
_ASSIGNED = re.compile(rf"(?:\bBearer\s+|--?[\w-]*{_NAMES}[\w-]*\s+|{_NAMES}[\w-]*\s*[=:]\s*)(?=\S)", re.I)

NO_INSTALL_TEXT = ("no permanent omit-guard install found, run uv tool install omit-guard "
                   "(or pipx install omit-guard), then omit-guard setup")

TRACKED_WARNING = ("the file is shared with teammates, the wrapped entry holds a machine-specific "
                   "absolute path that breaks their setup, and the default answer is no")


def run_setup(prompt: Callable[[str], str], is_console: bool, hosts: Sequence[str]) -> int:
    selected = list(hosts)
    _print_prelude()
    if selected == ["hermes"]:
        found: list[Found] = []
        lock_hosts: list[str] = ["hermes"]
    else:
        found = _call(discover, Path.home(), Path.cwd())
        if selected:
            wanted = set(selected)
            found = [item for item in found if item.host in wanted]
        lock_hosts = sorted(set(selected)) or sorted({item.host for item in found})
    try:
        with run_lock(lock_hosts):
            if selected == ["hermes"]:
                print("hermes: setup wrap not supported in v1")
                offer_names(prompt)
                write_setup_state([])
                return 0
            offer_names(prompt)
            return _wrap_flow(prompt, found)
    except _setup_locked() as e:
        print(e, file=sys.stderr)
        return 1


def _print_prelude() -> None:
    from .cli import HYGIENE_NOTE, _hygiene

    if _hygiene():
        print(HYGIENE_NOTE)
    for limit in api.LIMITS:
        print(limit)


def discover(home: Path, cwd: Path) -> list[Found]:
    from .wrap.discover import discover as discover_copies

    return discover_copies(home, cwd)


def offer_names(prompt: Callable[[str], str]) -> None:
    from .cli import _install

    _install(None, prompt)


def config_for_path(host: str, path: Path, originals=None):
    from .wrap.discover import config_for_path as fn

    return fn(host, path, originals)


def plan_for(server):
    from .wrap.plan import plan_for as fn

    return fn(server)


def ensure_backup(host: str, path: Path, original: bytes) -> Path:
    from .wrap.backup import ensure_backup as fn

    return fn(host, path, original)


def write_guarded(cfg, new_bytes: bytes) -> None:
    from .wrap.write import write_guarded as fn

    return fn(cfg, new_bytes)


def atomic_replace(path: Path, new_bytes: bytes, expected_sha256: str | None = None) -> None:
    from .wrap.write import atomic_replace as fn

    return fn(path, new_bytes, expected_sha256=expected_sha256)


def put_record(record: BackupRecord) -> None:
    from .wrap.backup import put_record as fn

    return fn(record)


def put_declined(host: str, path: Path, server: str) -> None:
    from .wrap.backup import put_declined as fn

    return fn(host, path, server)


def load_index(host: str):
    from .wrap.backup import load_index as fn

    return fn(host)


def restore_records(records: Sequence[BackupRecord]) -> int:
    from .wrap.unwrap import restore_records as fn

    return fn(records)


def run_lock(hosts: Sequence[str]):
    try:
        from .wrap.backup import run_lock as fn
    except ModuleNotFoundError:
        return nullcontext()  # stream A backup module is absent before convergence; hold no lock then
    return fn(hosts)


def _setup_locked():
    from .wrap.backup import SetupLocked

    return SetupLocked


def _config_changed():
    from .wrap.write import ConfigChanged

    return ConfigChanged


def _refuse_wrap():
    from .wrap.plan import RefuseWrap

    return RefuseWrap


def escape(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if code < 0x20 or 0x80 <= code < 0xA0:
            continue
        out.append(ch if ch.isprintable() else repr(ch)[1:-1])
    return "".join(out)


def format_found(found: Found) -> str:
    fields = [found.host, escape(str(found.path)), escape(found.name), found.kind, found.state]
    if found.reason:
        fields.append(found.reason)
    return "\t".join(fields)


def _url_wrap(entry: dict) -> bool:
    args = entry.get("args")
    if not isinstance(args, list):
        return False
    return "--url" in (args[:args.index("--")] if "--" in args else args)


def verdict_for(found: Found) -> str:
    if found.state == "unreadable":
        return f"{escape(found.host)} {escape(str(found.path))}: unreadable"
    word = gate_for(found.host)["mcp"]
    name = escape(found.name)
    if found.state == "wrapped":
        entry = found.server.entry if found.server is not None else {}
        if found.kind == "url" or _url_wrap(entry):
            return f"{name}: wrapped, Unverified, URL wrap is Unverified"
        if found.host == "claude-code":
            return f"{name}: wrapped, Strong"
        return f"{name}: wrapped, {word}"
    if found.state == "own":
        return f"{name}: own server"
    prefix = "declined, " if found.state == "declined" else ""
    if found.host == "claude-code":
        return f"{name}: {prefix}not wrapped, hook only, Advisory"
    return f"{name}: {prefix}not wrapped, {word}"


def _report(found: Sequence[Found], table: bool) -> None:
    copies = Counter(escape(item.name) for item in found)
    for item in found:
        if table:
            print(format_found(item))
        print(verdict_for(item))
        if copies[escape(item.name)] > 1:
            print(f"{escape(item.name)}: possible bypass, another copy exists")
    if any(item.state == "wrapped" and item.kind == "stdio" and item.host == "claude-code" for item in found):
        print(PROXY_NOTE)


def run_check(hosts: Sequence[str]) -> int:
    selected = list(hosts)
    if selected == ["hermes"]:
        print("hermes: setup wrap not supported in v1")
        return 0
    found = discover(Path.home(), Path.cwd())
    if selected:
        wanted = set(selected)
        found = [item for item in found if item.host in wanted]
    _report(found, True)
    return 0 if all(item.state in ("wrapped", "own", "declined") for item in found) else 1


def display_entry(entry: Entry) -> Entry:
    masked: Entry = {}
    for key, value in entry.items():
        if key in ("url", "serverUrl"):
            masked[key] = _WITHHELD
        elif key in ("env", "headers"):
            masked[key] = {name: _WITHHELD for name in value} if isinstance(value, dict) else _WITHHELD
        else:
            masked[key] = _mask(value, key)
    return masked


def _mask(value, key: str = ""):
    if isinstance(value, dict):
        return {name: _mask(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return _mask_argv(value)
    if isinstance(value, str):
        return _WITHHELD if _CREDENTIAL.search(key) else _mask_text(value)
    return value


def _mask_argv(argv: list) -> list:
    out = []
    hide = False
    for item in argv:
        if hide and not str(item).startswith("--"):
            out.append(_WITHHELD)
            hide = False
            continue
        out.append(_mask(item))
        flag = isinstance(item, str) and item.startswith("-") and "=" not in item
        hide = flag and (item in ("--url", "-H", "--header") or _CREDENTIAL.search(item) is not None)
    return out


def _mask_text(text: str) -> str:
    if PatternDetector().detect(text, frozenset({"SECRET"})):
        return _WITHHELD
    text = _USERINFO.sub(_WITHHELD, text)
    found = _ASSIGNED.search(text)
    return text[:found.end()] + _WITHHELD if found else text


def tracked_or_unknown(path: Path) -> bool:
    try:
        code = subprocess.run(["git", "ls-files", "--error-unmatch", str(path)], cwd=str(path.parent),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    except OSError:
        return True
    return code == 0


def write_setup_state(found: Sequence[Found]) -> None:
    state = {
        "unwrapped": sum(1 for item in found if item.state == "unwrapped"),
        "declined": sum(1 for item in found if item.state == "declined"),
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    }
    (api.data_dir() / SETUP_STATE_FILE).write_text(json.dumps(state))


def _call(fn, *args):
    try:
        return fn(*args)
    except TypeError:
        return fn()


def _ask(prompt: Callable[[str], str], question: str) -> str:
    return _call(prompt, question)


def _wrap_flow(prompt: Callable[[str], str], found: Sequence[Found]) -> int:
    for item in found:
        print(format_found(item))
    final: list[Found] = []
    backed_up: set[Path] = set()
    question = "Wrap {} in {} ({})? [y/N] "
    for item in found:
        if item.state in ("unwrapped", "declined") and item.server is not None and item.server.writable:
            q = question.format(escape(item.name), escape(item.host), escape(str(item.path)))
            if _ask(prompt, q).strip().lower() != "y":
                put_declined(item.host, item.path, item.name)
                final.append(replace(item, state="declined"))
                continue
            if tracked_or_unknown(item.path):
                print(f"Warning: {escape(str(item.path))} {TRACKED_WARNING}")
                if _ask(prompt, q).strip().lower() != "y":
                    put_declined(item.host, item.path, item.name)
                    final.append(replace(item, state="declined"))
                    continue
            if _edit_found(item, backed_up) == 0:
                final.append(replace(item, state="wrapped"))
            else:
                final.append(replace(item, state="unwrapped"))
        else:
            final.append(item)
    write_setup_state(final)
    _report(final, False)
    return 1 if any(item.state == "unwrapped" for item in final) else 0


def _edit_found(found: Found, backed_up: set[Path]) -> int:
    cfg = config_for_path(found.host, found.path)
    cfg.load()
    server = next((s for s in cfg.servers() if s.name == found.name), None)
    if server is None:
        return 0
    from .errors import GuardError

    try:
        plan = plan_for(server)
    except _refuse_wrap() as e:
        print(f"{escape(found.name)}: {escape(str(e))}")
        return 1
    except GuardError as e:
        if e.code != "GUARD_SOURCE_UNREADABLE":
            raise
        print(NO_INSTALL_TEXT)
        return 1
    if plan is None:
        return 0
    print(f"before {json.dumps(display_entry(dict(server.entry)), sort_keys=True)}")
    print(f"after {json.dumps(display_entry(dict(plan.entry)), sort_keys=True)}")
    pre = cfg.load()
    backup = None
    if found.path not in backed_up:
        backup = ensure_backup(found.host, found.path, pre)
        backed_up.add(found.path)
    cfg.wrap(found.name, plan)
    new_bytes = cfg.dump()
    try:
        write_guarded(cfg, new_bytes)
    except _config_changed() as e:
        from .wrap.write import CONFIG_CHANGED_TEXT

        print(CONFIG_CHANGED_TEXT, file=sys.stderr)
        return 1
    record = BackupRecord(host=found.host, path=str(cfg.path), server=found.name,
                          original_entry_bytes=server.original_entry_bytes,
                          wrapped_entry_sha256=cfg.entry_sha256(found.name),
                          file_sha256_before=cfg.file_sha256_before,
                          backup_file=str(backup) if backup else "")
    try:
        put_record(record)
    except Exception:
        atomic_replace(cfg.path, pre, expected_sha256=hashlib.sha256(new_bytes).hexdigest())
        return 1
    return 0


def _records(host: str | None, server: str | None) -> list[BackupRecord]:
    hosts = [host] if host else sorted(STDIO_WRITE_HOSTS | URL_WRITE_HOSTS)
    out: list[BackupRecord] = []
    for name in hosts:
        try:
            index = load_index(name)
        except OSError:
            continue
        out.extend(r for r in index.records if not r.consumed and (server is None or r.server == server))
    return out


def run_unwrap(host: str | None, server: str | None, all_servers: bool,
               prompt: Callable[[str], str], is_console: bool, yes: bool) -> int:
    from .cli import AGENT_MARKERS

    if not is_console or any(os.environ.get(m) for m in AGENT_MARKERS):
        return 1
    records = _records(host, None if all_servers else server)
    accepted = []
    for record in records:
        if yes or _ask(prompt, f"Restore {escape(record.server)} in {escape(record.host)}? [y/N] ").strip().lower() == "y":
            accepted.append(record)
    if not records and server is not None and not all_servers:
        print(f"no wrapped server named {escape(server)} found", file=sys.stderr)
        return 1
    if not accepted:
        return 0
    try:
        with run_lock(sorted({r.host for r in accepted})):
            return restore_records(accepted)
    except _setup_locked() as e:
        print(e, file=sys.stderr)
        return 1
