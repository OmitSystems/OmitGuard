from __future__ import annotations

import asyncio
import json
import os
import re
import ssl
from collections.abc import AsyncIterator, Mapping, Sequence

import httpx

from .errors import GuardError
from .proxy import MAX_RESULT_BYTES, OVERSIZE, Upstream, UpstreamFailure, check_url
from .wrap.types import DENIED_HEADERS, ENV_VAR_PATTERN, HEADER_NAME_PATTERN

_ACCEPT = "application/json, text/event-stream"
MAX_IN_FLIGHT = 16
# replies and notifications have their own lane, or a server request inside a full set of calls deadlocks
MAX_CONTROL_IN_FLIGHT = 4
_BARRIERS = ("initialize", "notifications/initialized")


def _no_const(name):
    raise ValueError("non-standard JSON constant")


def _loads(raw):
    return json.loads(raw, parse_constant=_no_const)


def _parses(raw: bytes) -> bool:
    try:
        _loads(raw)
    except (ValueError, RecursionError):
        return False
    return True


def resolve_headers(pairs: Sequence[tuple[str, str]], environ: Mapping[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, var in pairs:
        if (re.fullmatch(HEADER_NAME_PATTERN, name) is None or name.lower() in DENIED_HEADERS
                or re.fullmatch(ENV_VAR_PATTERN, var) is None):
            raise GuardError("GUARD_BAD_ARGUMENT")
        value = environ.get(var)
        if not value:
            raise GuardError("GUARD_SOURCE_UNREADABLE")
        out[name] = value
    return out


def _check_url(url: str) -> None:
    check_url(url)


async def open_http(url: str, *, headers_env: Sequence[tuple[str, str]], max_result_bytes: int,
                    call_timeout_s: float) -> "HttpUpstream":
    check_url(url)
    headers = resolve_headers(headers_env, os.environ)
    client = httpx.AsyncClient(
        verify=True, follow_redirects=False, trust_env=False,
        timeout=httpx.Timeout(connect=call_timeout_s, read=call_timeout_s,
                              write=call_timeout_s, pool=call_timeout_s),
    )
    return HttpUpstream(client, url, headers, max_result_bytes)


class _Post:
    __slots__ = ("request_id", "method", "is_init", "had_session", "too_big", "prefix", "size", "data")

    def __init__(self, line: bytes):
        try:
            msg = _loads(line)
        except (ValueError, RecursionError):
            msg = {}
        self.method = msg.get("method") if isinstance(msg, dict) else None
        # a reply to a server request carries the server's id, which is not one of our calls
        self.request_id = msg.get("id") if self.method is not None else None
        self.is_init = self.method == "initialize"
        self.had_session = False
        self.too_big = False
        self.prefix = b""
        self.size = 0
        self.data: list[bytes] = []


def _tls_error(e: BaseException) -> bool:
    while e is not None and not isinstance(e, ssl.SSLError):
        e = e.__cause__ or e.__context__
    return e is not None


def _net_code(e: BaseException) -> str:
    return "GUARD_TLS_ERROR" if _tls_error(e) else "GUARD_SOURCE_UNREADABLE"


class HttpUpstream(Upstream):
    def __init__(self, client: httpx.AsyncClient, url: str, headers: dict[str, str],
                 max_result_bytes: int):
        self._client = client
        self._url = url
        self._headers = headers
        self._max = max_result_bytes
        self.session_id: str | None = None
        self._lines: asyncio.Queue = asyncio.Queue()
        self._tasks: set = set()
        self._calls: dict = {}
        self._active: dict = {}
        self._closing: dict = {}
        self._barrier: asyncio.Task | None = None
        self._unsent: set = set()
        self._dead = False
        self._requests = asyncio.Semaphore(MAX_IN_FLIGHT)
        self._control = asyncio.Semaphore(MAX_CONTROL_IN_FLIGHT)

    async def send(self, line: bytes) -> None:
        post = _Post(line)
        task = asyncio.create_task(self._request(post, line, self._barrier))
        if post.method in _BARRIERS:
            self._barrier = task
        self._tasks.add(task)
        self._unsent.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(self._unsent.discard)
        rid = post.request_id
        if rid is not None:
            self._calls[rid] = task
            task.add_done_callback(lambda t, r=rid: self._forget(r, t))
        # one turn, so a call with a free slot is on the wire before a cancel right behind it is read
        await asyncio.sleep(0)

    def _forget(self, rid, task) -> None:
        if self._calls.get(rid) is task:
            del self._calls[rid]

    async def _request(self, post: _Post, line: bytes, barrier: asyncio.Task | None) -> None:
        if barrier is not None:
            await asyncio.wait([barrier])
        async with self._requests if post.request_id is not None else self._control:
            if not self._dead:
                await self._post(post, line)

    async def _post(self, post: _Post, line: bytes) -> None:
        rid = post.request_id
        resp = None
        try:
            headers = {"Accept": _ACCEPT, "Content-Type": "application/json"}
            if self.session_id is not None:
                headers["Mcp-Session-Id"] = self.session_id
                post.had_session = True
            headers.update(self._headers)
            try:
                request = self._client.build_request("POST", self._url, content=line, headers=headers)
                self._unsent.discard(asyncio.current_task())
                resp = await self._client.send(request, stream=True)
            except Exception as e:
                self._fail(post, "GUARD_TIMEOUT" if isinstance(e, httpx.TimeoutException)
                           else _net_code(e))
                return
            if rid is not None:
                self._active[rid] = resp
            if post.is_init and 200 <= resp.status_code < 300:
                sid = resp.headers.get("mcp-session-id")
                if sid:
                    self.session_id = sid
            if self._closing.get(rid) is asyncio.current_task():
                return
            try:
                if not (200 <= resp.status_code < 300):
                    if resp.status_code == 404 and post.had_session:
                        self._dead = True
                        self._lines.put_nowait(
                            UpstreamFailure(rid, "GUARD_SOURCE_UNREADABLE", True))
                    else:
                        self._fail(post, "GUARD_SOURCE_UNREADABLE")
                    return
                if "text/event-stream" in resp.headers.get("content-type", ""):
                    await self._read_sse(post, resp)
                else:
                    await self._read_json(post, resp)
            except httpx.TimeoutException:
                self._fail(post, "GUARD_TIMEOUT")
            except Exception as e:
                if self._closing.get(rid) is not asyncio.current_task():
                    self._fail(post, _net_code(e))
        finally:
            if rid is not None:
                self._active.pop(rid, None)
                if self._closing.get(rid) is asyncio.current_task():
                    del self._closing[rid]
            if resp is not None:
                try:
                    await resp.aclose()
                except (httpx.HTTPError, OSError):
                    pass

    def _fail(self, post: _Post, code: str) -> None:
        self._dead = self._dead or post.is_init
        self._lines.put_nowait(UpstreamFailure(post.request_id, code, post.is_init))

    async def _read_json(self, post: _Post, resp: httpx.Response) -> None:
        buf = bytearray()
        async for chunk in resp.aiter_bytes():
            buf += chunk
            if len(buf) > self._max:
                self._lines.put_nowait(OVERSIZE(bytes(buf[:4096])))
                return
        raw = bytes(buf).strip()
        if not raw:
            return
        # some servers put one message per line in a JSON body
        lines = [] if _parses(raw) else [line for line in raw.split(b"\n") if line.strip()]
        for data in lines if lines and all(map(_parses, lines)) else [raw]:
            self._emit_data(post, data)

    async def _read_sse(self, post: _Post, resp: httpx.Response) -> None:
        buf = bytearray()
        dropping = False
        async for chunk in resp.aiter_bytes():
            buf += chunk
            while True:
                nl = buf.find(b"\n")
                if nl < 0:
                    break
                line = bytes(buf[:nl])
                del buf[:nl + 1]
                if dropping:
                    dropping = False
                    continue
                if line.endswith(b"\r"):
                    line = line[:-1]
                self._sse_line(post, line)
            if dropping:
                buf.clear()
            elif len(buf) > self._max:
                dropping = True
                prefix = bytes(buf[:4096])
                if prefix.startswith(b"data:"):
                    prefix = prefix[5:]
                    if prefix.startswith(b" "):
                        prefix = prefix[1:]
                post.too_big = True
                self._lines.put_nowait(OVERSIZE(prefix))
                buf.clear()
        if buf and not dropping:
            line = bytes(buf)
            if line.endswith(b"\r"):
                line = line[:-1]
            self._sse_line(post, line)
        self._sse_line(post, b"")

    def _sse_line(self, post: _Post, line: bytes) -> None:
        if post.too_big:
            if not line:
                post.too_big = False
                post.size = 0
                post.data = []
            return
        if not line:
            data = post.data
            post.data = []
            post.size = 0
            if data:
                self._emit_data(post, b"\n".join(data))
            return
        if line.startswith(b"data:"):
            value = line[5:]
            post.data.append(value[1:] if value.startswith(b" ") else value)
        post.size += len(line) + 1
        if post.size > self._max:
            post.too_big = True
            prefix = b"\n".join(post.data) if post.data else line
            self._lines.put_nowait(OVERSIZE(prefix[:4096]))
            post.data = []

    def _emit_data(self, post: _Post, payload: bytes) -> None:
        try:
            _loads(payload)
        except (ValueError, RecursionError):
            self._fail(post, "GUARD_SOURCE_UNREADABLE")
            return
        self._lines.put_nowait(payload)

    def lines(self) -> AsyncIterator[bytes | OVERSIZE | UpstreamFailure]:
        return self._drain()

    async def _drain(self):
        while True:
            item = await self._lines.get()
            if item is None:
                return
            yield item

    async def close_call(self, request_id) -> None:
        if request_id is None:
            return
        task = self._calls.get(request_id)
        if task is None or task.done():
            return
        if task in self._unsent:
            task.cancel()
            return
        self._closing[request_id] = task
        resp = self._active.pop(request_id, None)
        if resp is None:
            task.cancel()
            return
        try:
            await resp.aclose()
        except (httpx.HTTPError, OSError):
            pass

    async def close(self) -> None:
        tasks = [t for t in self._tasks if not t.done()]
        if self._dead:
            # the relay has stopped its timers, so nothing else would end an open stream
            for t in tasks:
                t.cancel()
        if tasks:
            await asyncio.wait(tasks)
        self._lines.put_nowait(None)
        try:
            await self._client.aclose()
        except httpx.HTTPError:
            pass

    async def wait(self) -> int:
        return 0
