from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sys
import threading
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

from . import api, credentials, names, placeholders
from .errors import BLOCKED_REQUEST_TEXT, NON_TEXT_NOTE, GuardError
from .types import BATCH_SEP, Detection
from .wrap.types import DENIED_HEADERS, ENV_VAR_PATTERN, HEADER_NAME_PATTERN, HOST_PATTERN

logging.disable(logging.CRITICAL)

ALLOW_KEYS: frozenset[str] = frozenset(
    {"jsonrpc", "id", "method", "type", "isError", "mimeType", "protocolVersion"}
)
MAX_RESULT_BYTES = 1_000_000

PART_TYPES = frozenset({"text", "image", "audio", "resource", "resource_link"})
MIME_TYPES = frozenset({
    "text/plain", "text/markdown", "text/html", "application/json", "application/pdf",
    "image/png", "image/jpeg", "audio/mpeg", "audio/wav", "application/octet-stream",
})
METHODS = frozenset({
    "initialize", "ping", "roots/list", "sampling/createMessage", "elicitation/create",
    "logging/setLevel", "completion/complete",
    "tools/list", "tools/call", "resources/list", "resources/read", "resources/templates/list",
    "resources/subscribe", "resources/unsubscribe", "prompts/list", "prompts/get",
    "notifications/initialized", "notifications/cancelled", "notifications/progress",
    "notifications/message", "notifications/resources/updated",
    "notifications/resources/list_changed", "notifications/tools/list_changed",
    "notifications/prompts/list_changed", "notifications/roots/list_changed",
    "tasks/get", "tasks/result", "tasks/list", "tasks/cancel",
    "notifications/tasks/status", "notifications/elicitation/complete",
})
LITERAL_KEYS = ALLOW_KEYS | frozenset({
    "result", "error", "params", "code", "message", "data", "content", "text", "uri", "name",
    "description", "title", "contents", "resource", "tools", "resources", "prompts", "messages",
    "role", "arguments", "capabilities", "inputSchema", "required", "level", "progress",
    "progressToken", "total", "annotations", "_meta", "serverInfo", "version",
})

_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_NAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_PROTO_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_PREFIX_ID_RE = re.compile(
    rb'\s*\{\s*(?:"jsonrpc"\s*:\s*"2\.0"\s*,\s*)?"id"\s*:\s*(\d{1,18}|"[A-Za-z0-9_.:-]{1,64}")\s*,'
)
_PREFIX_METHOD_RE = re.compile(rb'"method"\s*:')
MAX_DEPTH = 400
MAX_SERVER_ID = 36
BLOCKED_METHODS = frozenset({"sampling/createMessage", "elicitation/create"})
STRIPPED_CAPS = ("sampling", "elicitation", "tasks")
_SHELL_META = frozenset('"%&|<>^\r\n')


@dataclass(frozen=True)
class ProxyOptions:
    host: str
    command: tuple[str, ...] | None
    url: str | None
    headers_env: tuple[tuple[str, str], ...]


def check_url(url: str) -> None:
    try:
        parts = urlsplit(url)
        if parts.port is not None and parts.port < 0:
            raise ValueError("negative port")
    except ValueError:
        raise GuardError("GUARD_BAD_ARGUMENT") from None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise GuardError("GUARD_BAD_ARGUMENT")
    if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "::1"):
        raise GuardError("GUARD_BAD_ARGUMENT")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise GuardError("GUARD_BAD_ARGUMENT")


def parse_argv(argv: Sequence[str]) -> ProxyOptions:
    host: str | None = None
    url: str | None = None
    headers: list[tuple[str, str]] = []
    seen: set[str] = set()
    command: tuple[str, ...] | None = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            command = tuple(argv[i + 1:])
            i = len(argv)
        elif a == "--host":
            if host is not None or i + 1 >= len(argv):
                raise GuardError("GUARD_BAD_ARGUMENT")
            host = argv[i + 1]
            i += 2
        elif a == "--url":
            if url is not None or i + 1 >= len(argv):
                raise GuardError("GUARD_BAD_ARGUMENT")
            url = argv[i + 1]
            check_url(url)
            i += 2
        elif a == "--header-env":
            if i + 1 >= len(argv):
                raise GuardError("GUARD_BAD_ARGUMENT")
            name, sep, var = argv[i + 1].partition("=")
            lname = name.lower()
            if (not sep or not name or not var
                    or re.fullmatch(HEADER_NAME_PATTERN, name) is None
                    or re.fullmatch(ENV_VAR_PATTERN, var) is None
                    or lname in DENIED_HEADERS or lname in seen):
                raise GuardError("GUARD_BAD_ARGUMENT")
            seen.add(lname)
            headers.append((name, var))
            i += 2
        else:
            raise GuardError("GUARD_BAD_ARGUMENT")
    if host is None or re.fullmatch(HOST_PATTERN, host) is None:
        raise GuardError("GUARD_BAD_ARGUMENT")
    if command is not None:
        if url is not None or not command or headers:
            raise GuardError("GUARD_BAD_ARGUMENT")
    elif not url:
        raise GuardError("GUARD_BAD_ARGUMENT")
    return ProxyOptions(host, command, url, tuple(headers))


@dataclass(frozen=True)
class UpstreamFailure:
    request_id: str | int | None
    code: str
    fatal: bool = False


class Upstream(Protocol):
    async def send(self, line: bytes) -> None: ...
    def lines(self) -> AsyncIterator[bytes | OVERSIZE | UpstreamFailure]: ...
    async def close_call(self, request_id: str | int) -> None: ...
    async def close(self) -> None: ...
    async def wait(self) -> int: ...


async def run_url(url: str, *, headers_env: Sequence[tuple[str, str]], session_key: str,
                  stdin, stdout, max_result_bytes: int = MAX_RESULT_BYTES,
                  call_timeout_s: float | None = None) -> int:
    timeout = _env_timeout() if call_timeout_s is None else call_timeout_s
    upstream = await upstream_http.open_http(url, headers_env=headers_env,
                                             max_result_bytes=max_result_bytes,
                                             call_timeout_s=timeout)
    return await _relay(upstream, session_key=session_key, stdin=stdin, stdout=stdout,
                        max_result_bytes=max_result_bytes, call_timeout_s=timeout)


class StdioUpstream(Upstream):
    def __init__(self, child, *, max_result_bytes: int):
        self.child = child
        self._max_result_bytes = max_result_bytes

    async def send(self, line: bytes) -> None:
        if self.child.stdin.is_closing():
            return
        self.child.stdin.write(line)
        await self.child.stdin.drain()

    async def lines(self) -> AsyncIterator[bytes | OVERSIZE | UpstreamFailure]:
        async for item in read_lines(self.child.stdout, self._max_result_bytes):
            yield item

    async def close_call(self, request_id) -> None:
        return None

    async def close(self) -> None:
        try:
            self.child.stdin.close()
        except OSError:
            pass

    async def wait(self) -> int:
        return await self.child.wait()


async def open_stdio(cmd: Sequence[str], *, max_result_bytes: int = MAX_RESULT_BYTES) -> StdioUpstream:
    child = await asyncio.create_subprocess_exec(
        *resolve_cmd(list(cmd)), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    return StdioUpstream(child, max_result_bytes=max_result_bytes)


def _no_const(name):
    raise ValueError("non-standard JSON constant")


def _loads(raw):
    return json.loads(raw, parse_constant=_no_const)


def call_timeout_s() -> float:
    try:
        v = float(os.environ["OMIT_GUARD_PROXY_TIMEOUT"])
    except (KeyError, ValueError):
        return 120.0
    return v if v > 0 else 120.0


_env_timeout = call_timeout_s


def _valid_id(v) -> bool:
    if v is None or (isinstance(v, int) and not isinstance(v, bool)):
        return True
    return isinstance(v, str) and _ID_RE.fullmatch(v) is not None


class _Slot:
    __slots__ = ("i",)

    def __init__(self, i):
        self.i = i


class _Num:
    __slots__ = ("i", "orig")

    def __init__(self, i, orig):
        self.i = i
        self.orig = orig


class _Ctx:
    def __init__(self, listed_tools):
        self.listed = listed_tools
        self.strings: list[str] = []
        self.index: dict[tuple[str, bool], int] = {}
        self.secret: set[int] = set()

    def slot(self, s: str, field: str = "") -> _Slot:
        key = (s, bool(field) and credentials.is_secret_field(field, s))
        i = self.index.get(key)
        if i is None:
            i = self.index[key] = len(self.strings)
            self.strings.append(s)
            if key[1]:
                self.secret.add(i)
        return _Slot(i)


def _num(ctx, n, field=""):
    return _Num(ctx.slot(str(n), field).i, n)


def _note_part() -> dict:
    return {"type": "text", "text": NON_TEXT_NOTE}


def _part(p):
    if not isinstance(p, dict):
        return p
    t = p.get("type")
    if t in ("text", "resource_link"):
        return p
    if t == "resource":
        res = p.get("resource")
        if "blob" in p or (isinstance(res, dict) and "blob" in res):
            return _note_part()
        return p
    return _note_part()


def _parts(v):
    if isinstance(v, list):
        return [_part(x) for x in v]
    return _part(v)


def _prep(node, path: tuple, ctx: _Ctx, field: str = ""):
    if len(path) > MAX_DEPTH:
        raise GuardError("GUARD_OVERSIZE")
    if isinstance(node, str):
        return ctx.slot(node, field) if node else node
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        return _num(ctx, node, field)
    if isinstance(node, list):
        return [_prep(x, path + ("[]",), ctx, field) for x in node]
    if not isinstance(node, dict):
        return node
    items = []
    for k, v in node.items():
        if k == "structuredContent":
            continue
        if k == "outputSchema" and path == ("result", "tools", "[]"):
            continue
        if k == "blob":
            items.append(("text", NON_TEXT_NOTE))
            continue
        if k == "content":
            v = _parts(v)
        key = k if k in LITERAL_KEYS else ctx.slot(k)
        if not path and k in ("jsonrpc", "id", "method"):
            out = v
        elif k == "type" and isinstance(v, str):
            out = v if v in PART_TYPES else ctx.slot(v)
        elif k == "mimeType" and isinstance(v, str):
            out = v if v in MIME_TYPES else ctx.slot(v)
        elif k == "protocolVersion" and isinstance(v, str):
            out = v if _PROTO_RE.fullmatch(v) else ctx.slot(v)
        elif (k == "name" and path == ("result", "tools", "[]") and isinstance(v, str)
              and _NAME_RE.fullmatch(v) and v in ctx.listed):
            out = v
        else:
            out = _prep(v, path + (k,), ctx, credentials.field_name(node, k))
        items.append((key, out))
    return _Dict(items)


class _Dict:
    __slots__ = ("items",)

    def __init__(self, items):
        self.items = items


def _fill(node, strings):
    if isinstance(node, _Slot):
        return strings[node.i]
    if isinstance(node, _Num):
        out = strings[node.i]
        return node.orig if out == str(node.orig) else out
    if isinstance(node, _Dict):
        return {_fill(k, strings): _fill(v, strings) for k, v in node.items}
    if isinstance(node, list):
        return [_fill(x, strings) for x in node]
    return node


def _redact_all(strings: list[str], session_key: str, secret=frozenset()) -> list[str]:
    """`secret` holds the indexes of the strings to hide whole."""
    if not strings:
        return []
    joined = BATCH_SEP.join(s.replace("\x00", "�") for s in strings)
    spans, start = [], 0
    for i, s in enumerate(strings):
        if i in secret:
            spans.append(Detection(start, start + len(s), "SECRET", 1.0))
        start += len(s) + len(BATCH_SEP)
    extra = {"extra_spans": spans} if spans else {}
    try:
        out = api.redact_text(joined, session_key=session_key, **extra).text
    except GuardError:
        raise
    except Exception:
        raise GuardError("GUARD_DETECTOR_FAILED") from None
    parts = out.split(BATCH_SEP)
    if len(parts) != len(strings):
        raise GuardError("GUARD_DETECTOR_FAILED")
    return parts


def walk(node, *, path: tuple, session_key: str, listed_tools: set[str]):
    ctx = _Ctx(listed_tools)
    prepared = _prep(node, path, ctx)
    return _fill(prepared, _redact_all(ctx.strings, session_key, ctx.secret))


def annotate_call(out: dict, session_key: str) -> dict:
    content = out.get("result", {}).get("content") if isinstance(out.get("result"), dict) else None
    if not isinstance(content, list):
        return out
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
            if part["text"] != (noted := placeholders.annotate_result(part["text"], session_key)):
                part["text"] = noted
                break
    return out


def _validate_envelope(msg: dict) -> None:
    if msg.get("jsonrpc") != "2.0":
        raise GuardError("GUARD_BAD_ARGUMENT")
    if "id" in msg and not _valid_id(msg["id"]):
        raise GuardError("GUARD_BAD_ARGUMENT")
    if "method" in msg and isinstance(msg.get("id"), str) and len(msg["id"]) > MAX_SERVER_ID:
        raise GuardError("GUARD_BAD_ARGUMENT")
    if "method" in msg and (not isinstance(msg["method"], str) or msg["method"] not in METHODS):
        raise GuardError("GUARD_BAD_ARGUMENT")
    if isinstance(msg.get("result"), dict) and "isError" in msg["result"]:
        if not isinstance(msg["result"]["isError"], bool):
            raise GuardError("GUARD_BAD_ARGUMENT")


def scrub(msg: dict, *, session_key: str, listed_tools: set[str]) -> dict:
    _validate_envelope(msg)
    if "method" in msg and msg.get("id") is not None:
        if _redact_all([str(msg["id"])], session_key) != [str(msg["id"])]:
            raise GuardError("GUARD_BAD_ARGUMENT")
    return walk(msg, path=(), session_key=session_key, listed_tools=listed_tools)


def error_reply(msg: dict, code: str) -> dict | None:
    rid = msg.get("id")
    if rid is None or not _valid_id(rid):
        return None
    method = msg.get("method")
    if method == "tools/call":
        return {"jsonrpc": "2.0", "id": rid,
                "result": {"isError": True, "content": [{"type": "text", "text": code}]}}
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": code}}


class OVERSIZE:
    def __init__(self, prefix: bytes):
        self.prefix = prefix


async def read_lines(stream, max_bytes: int):
    buf = bytearray()
    discarding = False
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        buf += chunk
        while True:
            nl = buf.find(b"\n")
            if nl < 0:
                if not discarding and len(buf) > max_bytes:
                    yield OVERSIZE(bytes(buf[:4096]))
                    discarding = True
                if discarding:
                    buf.clear()
                break
            line = bytes(buf[:nl])
            del buf[:nl + 1]
            if discarding:
                discarding = False
            elif len(line) > max_bytes:
                yield OVERSIZE(line[:4096])
            elif line.strip():
                yield line
    if buf and not discarding and buf.strip():
        yield bytes(buf)


def _err(code: str) -> None:
    sys.stderr.write(code + "\n")
    sys.stderr.flush()


def _emit(stdout, obj: dict) -> None:
    stdout.write(json.dumps(obj, separators=(",", ":"), allow_nan=False).encode() + b"\n")
    stdout.flush()


def _from_prefix(prefix: bytes) -> dict:
    if _PREFIX_METHOD_RE.search(prefix):
        return {"method": "?"}
    m = _PREFIX_ID_RE.match(prefix)
    return {"id": json.loads(m.group(1))} if m else {}


def strip_client_caps(msg: dict) -> dict:
    params = msg.get("params")
    caps = params.get("capabilities") if isinstance(params, dict) else None
    if not isinstance(caps, dict):
        return msg
    kept = {k: v for k, v in caps.items() if k not in STRIPPED_CAPS}
    return {**msg, "params": {**params, "capabilities": kept}}


def listed_from(src, out, listed: set[str]) -> None:
    listed.clear()
    a = src.get("tools") if isinstance(src, dict) else None
    b = out.get("tools") if isinstance(out, dict) else None
    if not (isinstance(a, list) and isinstance(b, list) and len(a) == len(b)):
        return
    for x, y in zip(a, b):
        if isinstance(x, dict) and isinstance(y, dict):
            n = x.get("name")
            if isinstance(n, str) and _NAME_RE.fullmatch(n) and y.get("name") == n:
                listed.add(n)


def _search(head: str, dirs: list[str]) -> str | None:
    if os.name == "nt":
        exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if e]
        names = [head] if head.lower().endswith(tuple(e.lower() for e in exts)) else [head + e for e in exts]
    else:
        names = [head]
    for d in dirs:
        for n in names:
            f = os.path.join(d, n)
            if os.path.isfile(f) and os.access(f, os.X_OK):
                return f
    return None


def resolve_cmd(cmd: list[str]) -> list[str]:
    head = cmd[0]
    if os.sep in head or (os.altsep and os.altsep in head):
        found = shutil.which(head)
    else:
        cwd = os.path.normcase(os.path.abspath(os.getcwd()))
        safe = [d for d in os.environ.get("PATH", "").split(os.pathsep)
                if d and d != "." and os.path.normcase(os.path.abspath(d)) != cwd]
        found = _search(head, safe)
    if not found:
        raise GuardError("GUARD_SOURCE_UNREADABLE")
    if found.lower().endswith((".cmd", ".bat")) and any(_SHELL_META & set(a) for a in cmd[1:]):
        raise GuardError("GUARD_BAD_ARGUMENT")
    return [found, *cmd[1:]]


def _server_id_ok(rid) -> bool:
    if rid is None or isinstance(rid, bool) or not _valid_id(rid):
        return False
    return not isinstance(rid, str) or len(rid) <= MAX_SERVER_ID


def _blocked(rid) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": BLOCKED_REQUEST_TEXT}}


def _parse(line: bytes):
    try:
        return _loads(line)
    except (ValueError, RecursionError):
        return None


def _is_pending(rid, pending: dict) -> bool:
    return isinstance(rid, (int, str)) and not isinstance(rid, bool) and rid in pending


async def _relay(upstream: Upstream, *, session_key: str, stdin, stdout,
                 max_result_bytes: int = MAX_RESULT_BYTES,
                 call_timeout_s: float | None = None) -> int:
    timeout = _env_timeout() if call_timeout_s is None else call_timeout_s
    pending: dict = {}
    timers: dict = {}
    listed: set[str] = set()
    client_eof = False
    fatal = False
    reader_done = False

    loop = asyncio.get_running_loop()
    lines: asyncio.Queue = asyncio.Queue()

    def settle(rid):
        t = timers.pop(rid, None)
        if t:
            t.cancel()
        return pending.pop(rid, None)

    _bg: set = set()

    def expire(rid) -> None:
        t = loop.create_task(_expired(rid))
        _bg.add(t)
        t.add_done_callback(_bg.discard)

    async def _expired(rid) -> None:
        method = settle(rid)
        if method is None:
            return
        await upstream.close_call(rid)
        _emit(stdout, error_reply({"id": rid, "method": method}, "GUARD_TIMEOUT"))
        await send_up({"jsonrpc": "2.0", "method": "notifications/cancelled",
                       "params": {"requestId": rid, "reason": "timeout"}})

    async def send_up(obj: dict) -> None:
        try:
            await upstream.send(json.dumps(obj, separators=(",", ":")).encode() + b"\n")
        except OSError:
            pass

    def track(m) -> str | int | None:
        if not isinstance(m, dict):
            return None
        method, rid = m.get("method"), m.get("id")
        if method == "notifications/cancelled":
            params = m.get("params")
            target = params.get("requestId") if isinstance(params, dict) else None
            if _valid_id(target):
                settle(target)
                return target
        elif isinstance(method, str) and "id" in m and _valid_id(rid) and len(pending) < 10000:
            settle(rid)
            pending[rid] = method
            if rid is not None and method != "initialize":
                timers[rid] = loop.call_later(timeout, expire, rid)
        return None

    def read_client():
        nonlocal reader_done
        while True:
            line = stdin.readline()
            loop.call_soon_threadsafe(lines.put_nowait, line)
            if not line:
                reader_done = True
                return

    reader = threading.Thread(target=read_client, daemon=True)
    reader.start()

    async def pump():
        nonlocal client_eof
        while True:
            line = await lines.get()
            if not line:
                break
            m = _parse(line)
            if isinstance(m, dict) and m.get("method") == "initialize":
                line = json.dumps(strip_client_caps(m), separators=(",", ":")).encode()
            cancelled = track(m)
            if cancelled is not None:
                await upstream.close_call(cancelled)
            try:
                await upstream.send(line if line.endswith(b"\n") else line + b"\n")
            except OSError:
                return
        client_eof = True
        try:
            await upstream.close()
        except OSError:
            pass

    ptask = asyncio.create_task(pump())
    async for item in upstream.lines():
        if isinstance(item, OVERSIZE):
            msg, code = _from_prefix(item.prefix), "GUARD_OVERSIZE"
        elif isinstance(item, UpstreamFailure):
            _err(item.code)
            if _is_pending(item.request_id, pending):
                _emit(stdout, error_reply({"id": item.request_id, "method": settle(item.request_id)}, item.code))
            if item.fatal:
                fatal = True
                break
            continue
        else:
            try:
                msg = _loads(item)
            except RecursionError:
                msg, code = _from_prefix(item[:4096]), "GUARD_OVERSIZE"
            except ValueError:
                msg, code = _from_prefix(item[:4096]), "GUARD_BAD_ARGUMENT"
            else:
                if isinstance(msg, list):
                    _err("GUARD_BAD_ARGUMENT")
                    for it in msg[:100]:
                        if isinstance(it, dict) and isinstance(it.get("method"), str) and _server_id_ok(it.get("id")):
                            await send_up(_blocked(it["id"]))
                    continue
                if not isinstance(msg, dict):
                    _err("GUARD_BAD_ARGUMENT")
                    continue
                if "method" not in msg and not _is_pending(msg.get("id"), pending):
                    _err("GUARD_BAD_ARGUMENT")
                    continue
                m = msg.get("method")
                if isinstance(m, str) and m in BLOCKED_METHODS:
                    if _server_id_ok(msg.get("id")):
                        await send_up(_blocked(msg["id"]))
                    continue
                try:
                    out = await asyncio.to_thread(scrub, msg, session_key=session_key, listed_tools=listed)
                except GuardError as e:
                    code = e.code
                except Exception:
                    code = "GUARD_DETECTOR_FAILED"
                else:
                    if "method" not in msg:
                        if not _is_pending(msg.get("id"), pending):
                            continue
                        method = settle(msg["id"])
                        if method == "tools/list":
                            listed_from(msg.get("result"), out.get("result"), listed)
                        elif method == "tools/call":
                            out = annotate_call(out, session_key)
                    _emit(stdout, out)
                    continue
        _err(code)
        if "method" in msg:
            if _server_id_ok(msg.get("id")):
                await send_up(_blocked(msg["id"]))
            continue
        rid = msg.get("id")
        if _is_pending(rid, pending):
            _emit(stdout, error_reply({"id": rid, "method": settle(rid)}, code))
    if fatal:
        ptask.cancel()
        for t in timers.values():
            t.cancel()
        await upstream.close()
        return 1
    rc = await upstream.wait()
    reader.join(0.05)
    if reader_done:
        try:
            await ptask
        except Exception:
            pass
    else:
        ptask.cancel()
    for t in timers.values():
        t.cancel()
    return rc or (0 if client_eof else 1)


async def run(cmd, *, session_key, stdin, stdout, max_result_bytes=MAX_RESULT_BYTES, call_timeout_s=None) -> int:
    upstream = await open_stdio(cmd, max_result_bytes=max_result_bytes)
    return await _relay(upstream, session_key=session_key, stdin=stdin, stdout=stdout,
                        call_timeout_s=call_timeout_s)


def _session_key() -> str:
    return api.resolve_session_key(os.getcwd(), None)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        opts = parse_argv(argv)
    except GuardError as e:
        _err(e.code)
        return 2
    os.environ["OMIT_GUARD_HOST"] = opts.host
    names.preload()
    try:
        if opts.url is not None:
            rc = asyncio.run(run_url(opts.url, headers_env=opts.headers_env, session_key=_session_key(),
                                     stdin=sys.stdin.buffer, stdout=sys.stdout.buffer))
        else:
            rc = asyncio.run(run(list(opts.command), session_key=_session_key(),
                                 stdin=sys.stdin.buffer, stdout=sys.stdout.buffer))
        sys.stdout.flush()
        os._exit(rc)
    except GuardError as e:
        _err(e.code)
        return 1
    except OSError:
        _err("GUARD_SOURCE_UNREADABLE")
        return 1


from . import upstream_http

if __name__ == "__main__":
    sys.exit(main())
