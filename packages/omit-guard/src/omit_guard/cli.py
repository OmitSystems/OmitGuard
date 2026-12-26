import argparse
import getpass
import importlib
import os
import sys
from pathlib import Path
from typing import Callable

from . import api, install, names, setup_flow
from .errors import GuardError
from .types import ENTITY_TYPES

AGENT_MARKERS = ("OMIT_GUARD_AGENT", "CLAUDECODE")
HYGIENE_NOTE = "hygiene only, not a security boundary"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print("usage error", file=sys.stderr)
        raise SystemExit(2)


def _build() -> argparse.ArgumentParser:
    p = _Parser(prog="omit-guard", description="Control surface for Omit Agent Guard (intended for a human terminal).")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    sp = sub.add_parser("setup", help="show limits, then offer the names model download (the only network use)")
    sp.add_argument("--check", action="store_true", help="print the current guard state without changing anything")
    n = sub.add_parser("names", help="names tier").add_subparsers(dest="names_cmd", required=True, parser_class=_Parser)
    ni = n.add_parser("install", help="install the names model after consent, or from a local wheel")
    ni.add_argument("--from", dest="from_wheel", metavar="WHEEL", help="local wheel, checked against the pinned hash")
    n.add_parser("disable", help="turn names off")
    tdoc = "print original values; hygiene check only, not a security boundary; an agent with a shell can run this"
    t = sub.add_parser("trace", help=tdoc, description=tdoc)
    t.add_argument("token", nargs="?", help="placeholder such as PERSON_1")
    t.add_argument("--session", "--all", dest="all", action="store_true", help="list every value in this session")
    s = sub.add_parser("sessions", help="show the session key, or purge old sessions")
    s.add_argument("action", nargs="?", choices=["purge"], help="purge sessions older than 7 days")
    sn = sub.add_parser("session", help="session control").add_subparsers(dest="session_cmd", required=True, parser_class=_Parser)
    sn.add_parser("new", help="purge this session for fresh numbering")
    po = sub.add_parser("policy", help="entity policy").add_subparsers(dest="policy_cmd", required=True, parser_class=_Parser)
    for name, h in (("add", "start redacting TYPE"), ("remove", "stop redacting TYPE")):
        po.add_parser(name, help=h).add_argument("type", metavar="TYPE")
    sub.add_parser("status", help="names state, tier, active types, gate strength, limits")
    i = sub.add_parser("init", help="store setup")
    i.add_argument("--passphrase", action="store_true", required=True, help="seal the store so only a passphrase can trace")
    ins = sub.add_parser("install", help="install guard hooks for a host")
    ins.add_argument("host", metavar="HOST")
    ins.add_argument("--scope", choices=["user", "project"], default="user", help="default user")
    u = sub.add_parser("unwrap", help="remove guard hooks and show original values for review")
    u.add_argument("--host", metavar="NAME", help="host name, selects only the gate row in status")
    g = u.add_mutually_exclusive_group(required=True)
    g.add_argument("--server", metavar="NAME", help="one server on the host")
    g.add_argument("--all", dest="all_servers", action="store_true", help="every server on the host")
    u.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    for name, h in (("serve", "run the MCP server"), ("proxy", "wrap an MCP server: proxy [--host NAME] -- CMD...")):
        sub.add_parser(name, help=h).add_argument("--host", metavar="NAME", help="host name, selects only the gate row in status")
    return p


def _console_fd(fd: int) -> bool:
    if os.name != "nt":
        return os.isatty(fd)
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetStdHandle.restype = wintypes.HANDLE
    handle = k32.GetStdHandle(-10 if fd == 0 else -11)
    return bool(k32.GetConsoleMode(handle, ctypes.byref(wintypes.DWORD())))


def _is_console() -> bool:
    return _console_fd(0) and _console_fd(1)


def _human(label: str, is_console: Callable[[], bool]) -> bool:
    if is_console() and not any(os.environ.get(m) for m in AGENT_MARKERS):
        return True
    print(f"{label} is for a human terminal", file=sys.stderr)
    return False


def _hygiene() -> bool:
    from .store import Store

    path = api.data_dir() / "guard.db"
    return not path.exists() or Store.read_header(path)[2] == 0


def _trace(args, key, getpass_fn) -> int:
    if bool(args.token) == bool(args.all):
        raise SystemExit(2)
    if _hygiene():
        print(HYGIENE_NOTE)
    provider = lambda: getpass_fn("Passphrase: ")  # noqa: E731
    if args.all:
        for token, value in api.trace_all(session_key=key, passphrase_provider=provider).items():
            print(f"{token}\t{value}")
        return 0
    found = api.trace(session_key=key, token=args.token, passphrase_provider=provider)
    if found is None:
        print("no such token", file=sys.stderr)
        return 1
    print(found)
    return 0


def _with_store(fn):
    from .store import Store

    st = Store.open()
    try:
        return fn(st)
    finally:
        st.close()


def _status(key) -> None:
    info = api.status(session_key=key)
    if _hygiene():
        print(HYGIENE_NOTE)
    print(f"names: {info.names}")
    print(f"tier: {info.tier}")
    print("types: " + ", ".join(sorted(info.types)))
    for source, strength in info.gate.items():
        print(f"gate {source}: {strength}")
    if info.gate.get("mcp") == "Strong":
        from .gate import PROXY_NOTE
        print(PROXY_NOTE)
    for limit in info.limits:
        print(limit)


def _delegate(module: str, argv: list[str]) -> int:
    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as e:
        if e.name != module:
            raise
        print(f"{module.rsplit('.', 1)[-1]} is not installed", file=sys.stderr)
        return 2
    return int(mod.main(argv) or 0)


def _install(from_wheel, prompt) -> None:
    def consent(url: str, size: int) -> bool:
        question = f"Download names model from {url} ({size / 1e6:.1f} MB)? [y/N] "
        try:
            answer = prompt(question)
        except TypeError:
            answer = prompt()
        return answer.strip().lower() == "y"

    names.install(consent=consent, from_wheel=Path(from_wheel) if from_wheel else None)
    if names.model_dir().exists():
        names.set_enabled(True)


def _gated(args) -> str | None:
    cmd = args.cmd
    if cmd == "setup" and args.check:
        return "setup --check"
    if cmd in ("trace", "setup", "session", "init"):
        return cmd
    if cmd == "unwrap":
        return "unwrap"
    if cmd == "names":
        return "names " + args.names_cmd
    if cmd == "policy" and args.policy_cmd == "remove":
        return "policy remove"
    if cmd == "sessions" and args.action == "purge":
        return "sessions purge"
    return None


def _hosts() -> list[str]:
    from .wrap import STDIO_WRITE_HOSTS, URL_WRITE_HOSTS

    return sorted(STDIO_WRITE_HOSTS | URL_WRITE_HOSTS)


def _run(args, rest, tail, key, is_console, prompt, getpass_fn) -> int:
    label = _gated(args)
    if label and label != "setup --check" and not _human(label, is_console):
        return 1
    cmd = args.cmd
    if cmd == "trace":
        return _trace(args, key, getpass_fn)
    if cmd == "policy":
        if args.type not in ENTITY_TYPES:
            print("unknown type", file=sys.stderr)
            return 2
        if args.policy_cmd == "remove" and args.type == "SECRET":
            print("SECRET is always on and cannot be removed", file=sys.stderr)
            return 2
        fn = api.policy_add if args.policy_cmd == "add" else api.policy_remove
        print(", ".join(sorted(fn(session_key=key, types=frozenset({args.type})))))
    elif cmd == "status":
        _status(key)
    elif cmd == "names":
        if args.names_cmd == "disable":
            names.set_enabled(False)
        else:
            _install(args.from_wheel, prompt)
    elif cmd == "setup":
        if args.check:
            return setup_flow.run_check(_hosts())
        return setup_flow.run_setup(prompt, is_console(), _hosts())
    elif cmd == "unwrap":
        return setup_flow.run_unwrap(args.host, args.server, args.all_servers, prompt, is_console(), args.yes)
    elif cmd == "install":
        return install.run_install(args.host, args.scope, prompt, is_console())
    elif cmd == "sessions":
        print(_with_store(lambda st: st.purge_older_than(7)) if args.action == "purge" else key)
    elif cmd == "session":
        _with_store(lambda st: st.purge_session(key))
    elif cmd == "init":
        from .store import Store

        first, second = getpass_fn("Passphrase: "), getpass_fn("Repeat passphrase: ")
        if not first or first != second:
            print("passphrases do not match", file=sys.stderr)
            return 1
        Store.init_passphrase(path=api.data_dir() / "guard.db", passphrase=first)
    else:
        if args.host:
            os.environ["OMIT_GUARD_HOST"] = args.host
        if cmd == "serve":
            return _delegate("omit_guard.mcp_server", rest)
        if not tail:
            print("proxy needs a command after --", file=sys.stderr)
            return 2
        head = ["--host", args.host] if args.host else []
        return _delegate("omit_guard.proxy", [*head, "--", *tail])
    return 0


def main(argv: list[str] | None = None, *, stdin_isatty: Callable[[], bool] | None = None,
         prompt: Callable[[str], str] = input, getpass_fn: Callable[[str], str] = getpass.getpass) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["hook"]:
        return _delegate("omit_guard.hook", argv[1:])
    tail: list[str] = []
    head = argv
    if argv[:1] == ["proxy"] and "--" in argv:
        i = argv.index("--")
        head, tail = argv[:i], argv[i + 1:]
    try:
        args, rest = _build().parse_known_args(head)
        if rest and args.cmd == "proxy":
            return _delegate("omit_guard.proxy", argv[1:])
        if rest and args.cmd != "serve":
            raise SystemExit(2)
        key = api.resolve_session_key(os.getcwd(), None)
        return _run(args, rest, tail, key, stdin_isatty or _is_console, prompt, getpass_fn)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    except GuardError as e:
        print(e.code, file=sys.stderr)
        return 1
    except Exception:
        print("failed", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
