from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from omit_guard.wrap.types import (
    DENIED_HEADERS,
    ENV_VAR_PATTERN,
    HEADER_NAME_PATTERN,
    PROXY_MODULE,
    URL_ENTRY_RULES,
    Server,
    WrapPlan,
)


class RefuseWrap(ValueError):
    pass


_PLACEHOLDER = re.compile(r"\$\{([^{}]+)\}")


def validate_url(url: str) -> str:
    # urlsplit only parses, the host is compared literally and never resolved or contacted
    try:
        parts = urlsplit(url)
    except ValueError:
        raise RefuseWrap("url is not parseable")
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise RefuseWrap("url scheme not supported")
    if parts.username is not None or parts.password is not None:
        raise RefuseWrap("url userinfo not supported")
    if parts.query:
        raise RefuseWrap("url query not supported")
    if parts.fragment:
        raise RefuseWrap("url fragment not supported")
    if scheme == "http" and parts.hostname not in ("127.0.0.1", "::1"):
        raise RefuseWrap("http url must use a literal loopback address")
    return url


def refusal_for(server: Server) -> str | None:
    # look GuardError up at call time so it is the same class the install module raises
    from omit_guard import errors

    try:
        plan_for(server)
    except RefuseWrap as caught:
        return str(caught)
    except errors.GuardError:
        # an unresolved persistent interpreter is not an entry refusal; wrapping reports it later
        return None
    return None


def plan_for(server: Server) -> WrapPlan | None:
    if server.kind == "url":
        return _url_plan(server)
    return _stdio_plan(server)


def _stdio_plan(server: Server) -> WrapPlan | None:
    entry = server.entry
    if _state(entry) is not None:
        return None
    base, args = _command_form(entry)
    if base is None or args is None:
        raise RefuseWrap("stdio entry command and args not supported")
    planned = dict(entry)
    planned["command"] = _interpreter()
    planned["args"] = ["-P", "-m", PROXY_MODULE, "--host", server.host, "--", entry["command"], *args]
    notes = []
    if server.host == "codex" and "startup_timeout_sec" in entry:
        notes.append("startup_timeout_sec may be too short for names")
    return WrapPlan(server, planned, tuple(notes))


def _url_plan(server: Server) -> WrapPlan | None:
    rule = URL_ENTRY_RULES.get(server.host)
    if rule is None or not rule.get("writable"):
        return None
    entry = server.entry
    if "oauth" in entry:
        raise RefuseWrap("oauth, not supported")
    if "variables" in entry:
        raise RefuseWrap("variables, not supported")
    url = None
    for key in rule["url_keys"]:
        value = entry.get(key)
        if isinstance(value, str) and value:
            url = value
            break
    if url is None:
        raise RefuseWrap("url entry has no url")
    url = validate_url(url)
    header_args = _header_args(entry, server.header_env_documented)
    drop = set(rule["url_keys"]) | {"headers"}
    if rule.get("type") == "remove":
        drop.add("type")
    planned = {key: value for key, value in entry.items() if key not in drop}
    planned["command"] = _interpreter()
    planned["args"] = ["-P", "-m", PROXY_MODULE, "--host", server.host, "--url", url, *header_args]
    notes = ["GUI-launched hosts may not pass the shell env"] if header_args else []
    return WrapPlan(server, planned, tuple(notes))


def _header_args(entry: dict, documented: bool) -> list[str]:
    headers = entry.get("headers")
    if headers is None:
        return []
    if not isinstance(headers, dict):
        raise RefuseWrap("headers not supported")
    name_pattern = re.compile(HEADER_NAME_PATTERN)
    variable_pattern = re.compile(ENV_VAR_PATTERN)
    args = []
    seen = set()
    for name, value in headers.items():
        if not isinstance(name, str) or name_pattern.fullmatch(name) is None:
            raise RefuseWrap("header name not supported")
        lowered = name.lower()
        if lowered in DENIED_HEADERS or lowered in seen:
            raise RefuseWrap("header name not supported")
        seen.add(lowered)
        variable = _placeholder(value)
        if variable is None:
            raise RefuseWrap("move header " + name + " to an env var")
        if not documented:
            raise RefuseWrap("header expansion not verified")
        if variable_pattern.fullmatch(variable) is None:
            raise RefuseWrap("header variable name not supported")
        args.extend(["--header-env", name + "=" + variable])
    return args


def _placeholder(value) -> str | None:
    if not isinstance(value, str):
        return None
    match = _PLACEHOLDER.fullmatch(value)
    return match.group(1) if match else None


def _interpreter() -> str:
    from omit_guard import install

    interpreter = install.persistent_interpreter()
    if not Path(interpreter).is_absolute():
        raise RefuseWrap("interpreter path is not absolute")
    return interpreter


def _state(entry: dict) -> str | None:
    base, args = _command_form(entry)
    if base in ("omit-guard", "omit-guard.exe") and args:
        if args[0] == "serve":
            return "own"
        if args[0] == "proxy":
            return "wrapped"
    if args:
        for index in range(len(args) - 1):
            pair = (args[index], args[index + 1])
            if pair in (("-m", PROXY_MODULE), ("omit_guard.cli", "proxy")):
                return "wrapped"
    return None


def _command_form(entry: dict) -> tuple[str | None, list[str] | None]:
    command = entry.get("command")
    args = entry.get("args")
    if not isinstance(command, str) or not command:
        return None, None
    if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
        return command, None
    return Path(command).name.lower(), args
