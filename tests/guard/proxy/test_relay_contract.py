import asyncio
import io
import json

from omit_guard.proxy import UpstreamFailure, _relay


class FakeUpstream:
    def __init__(self, failures=()):
        self.sent = []
        self.closed = []
        self.close_calls = []
        self.failures = list(failures)
        self.queue = asyncio.Queue()
        self._sent_any = asyncio.Event()
        for f in failures:
            self.queue.put_nowait(f)
        self.queue.put_nowait(None)

    async def send(self, line):
        self.sent.append(line)
        self._sent_any.set()

    async def lines(self):
        # a transport reports a failure for a request only after it was sent
        if self.failures:
            await self._sent_any.wait()
        while True:
            item = await self.queue.get()
            if item is None:
                return
            yield item

    async def close_call(self, request_id):
        self.close_calls.append(request_id)

    async def close(self):
        self.closed.append(True)

    async def wait(self):
        return 0


def test_host_cancel_closes_transport_call_and_forwards_notification():
    upstream = FakeUpstream()
    stdin = io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"t"}}\n{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":1}}\n')
    stdout = io.BytesIO()
    rc = asyncio.run(_relay(upstream, session_key="p1test", stdin=stdin, stdout=stdout, call_timeout_s=5))
    assert rc == 0 and upstream.close_calls == [1]
    sent = [json.loads(line) for line in upstream.sent]
    assert sent[-1]["method"] == "notifications/cancelled" and sent[-1]["params"]["requestId"] == 1
    assert stdout.getvalue() == b""


def test_transport_failure_uses_pending_method_shape():
    upstream = FakeUpstream(failures=[UpstreamFailure(4, "GUARD_SOURCE_UNREADABLE")])
    stdin = io.BytesIO(b'{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"t"}}\n')
    stdout = io.BytesIO()
    assert asyncio.run(_relay(upstream, session_key="p1test", stdin=stdin, stdout=stdout)) == 0
    reply = json.loads(stdout.getvalue())
    assert reply["result"]["isError"] is True and reply["result"]["content"][0]["text"] == "GUARD_SOURCE_UNREADABLE"
