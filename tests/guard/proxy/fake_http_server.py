import json
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _subst(node, rid):
    if node == "$ID":
        return rid
    if isinstance(node, list):
        return [_subst(x, rid) for x in node]
    if isinstance(node, dict):
        return {k: _subst(v, rid) for k, v in node.items()}
    return node


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        app = self.server.app
        app.get_requests.append(self.path)
        self._note_followup()
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        app = self.server.app
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else b""
        try:
            req = json.loads(body)
        except ValueError:
            req = None
        app.requests.append({"headers": dict(self.headers.items()), "json": req, "body": body})
        self._note_followup()
        if app.record and body.strip():
            text = body.decode("utf-8", "replace")
            if not text.endswith("\n"):
                text += "\n"
            with open(app.record, "a", encoding="utf-8") as f:
                f.write(text)
        rid = req.get("id") if isinstance(req, dict) else None
        method = req.get("method") if isinstance(req, dict) else None
        items = app.script.get(method, []) if isinstance(method, str) else []
        if method in app.expire_on:
            self._respond(404, b"", "application/json")
            return
        if app.status is not None:
            self._respond(app.status, b"", "application/json")
            return
        if app.mode == "sse" and app.streams(items):
            self._stream_sse(items, rid)
        elif app.sleep_of(items):
            self._stream_body(items, rid)
        elif app.mode == "sse":
            self._respond(200, app._sse(items, rid), "text/event-stream")
        else:
            payload = app._json(items, rid)
            self._respond(200 if payload else 202, payload, "application/json")

    def _note_followup(self):
        app = self.server.app
        if app._redirected:
            app.followups += 1
        app._redirected = app.status is not None and 300 <= app.status < 400

    def _respond(self, status, payload, ctype):
        app = self.server.app
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        if app.session_id and 200 <= status < 300:
            self.send_header("Mcp-Session-Id", app.session_id)
        if 300 <= status < 400 and app.redirect_url:
            self.send_header("Location", app.redirect_url)
        for k, v in app.headers.items():
            self.send_header(k, v)
        self.end_headers()
        if payload:
            self._write(payload.decode("utf-8", "replace"))

    def _stream_body(self, items, rid):
        app = self.server.app
        payload = app._json(items, rid)
        self.send_response(200 if payload else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Connection", "close")
        if app.session_id:
            self.send_header("Mcp-Session-Id", app.session_id)
        self.end_headers()
        self.close_connection = True
        if not self._hold(app.sleep_of(items)):
            return
        self._write(payload.decode("utf-8", "replace"))

    def _stream_sse(self, items, rid):
        app = self.server.app
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        for item in items:
            if "$sleep" in item:
                if not self._hold(item["$sleep"]):
                    return
            elif "$await_reply" in item:
                if not self._await_reply(item["$await_reply"]):
                    return
            elif "$raw_chunks" in item:
                for chunk in item["$raw_chunks"]:
                    if not self._hold(app.chunk_delay or 0.0):
                        return
                    if not self._write(chunk):
                        return
            elif "$endless" in item:
                while self._hold(0.01):
                    if not self._write(": keepalive\n\n"):
                        return
            elif "$raw" in item:
                if not self._write(item["$raw"]):
                    return
            elif "$sse_no_blank" in item:
                body = json.dumps({"jsonrpc": "2.0", "id": rid,
                                   "result": {"content": [{"type": "text", "text": item["$sse_no_blank"]}]}})
                if not self._write("data: " + body + "\n"):
                    return
            else:
                if not self._write("event: message\ndata: " + app._body(item, rid) + "\n\n"):
                    return

    def _await_reply(self, wanted):
        app = self.server.app
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if any(isinstance(r["json"], dict) and r["json"].get("id") == wanted and "method" not in r["json"]
                   for r in list(app.requests)):
                return True
            if not self._hold(0.01):
                return False
        return False

    def _hold(self, seconds):
        if seconds <= 0:
            return True
        app = self.server.app
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if select.select([self.connection], [], [], 0.002)[0]:
                try:
                    data = self.connection.recv(1, socket.MSG_PEEK)
                except OSError:
                    data = b""
                if not data:
                    app.disconnects += 1
                    return False
                time.sleep(0.002)
        return True

    def _write(self, text):
        try:
            self.wfile.write(text.encode())
            self.wfile.flush()
            return True
        except OSError:
            self.server.app.disconnects += 1
            return False

    def log_message(self, *args):
        pass


class _TlsHTTPServer(ThreadingHTTPServer):
    def __init__(self, address, handler, context):
        super().__init__(address, handler)
        self.tls_context = context

    def get_request(self):
        sock, addr = super().get_request()
        return self.tls_context.wrap_socket(sock, server_side=True), addr


def self_signed_context(cert_dir):
    import datetime
    import ipaddress
    import ssl

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    cert_path = Path(cert_dir) / "cert.pem"
    key_path = Path(cert_dir) / "key.pem"
    if not cert_path.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        Path(cert_dir).mkdir(parents=True, exist_ok=True)
        key_path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        ))
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert_path), str(key_path))
    return context


def unreachable_url():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return "http://127.0.0.1:%d/mcp" % port


class FakeHttpServer:
    def __init__(self, script, *, mode="json", headers=None, status=None, redirect_url=None,
                 session_id=None, expire_on=(), chunk_delay=None, tls=False, cert_dir=None):
        self.script = script
        self.mode = mode
        self.tls = tls
        self.headers = dict(headers or {})
        self.status = status
        self.redirect_url = redirect_url
        self.session_id = session_id
        self.expire_on = set(expire_on)
        self.chunk_delay = chunk_delay
        self.record = script.get("$record")
        self.requests = []
        self.get_requests = []
        self.followups = 0
        self.disconnects = 0
        self._redirected = False
        if tls:
            self._httpd = _TlsHTTPServer(("127.0.0.1", 0), _Handler, self_signed_context(cert_dir))
        else:
            self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.app = self
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self):
        host, port = self._httpd.server_address[:2]
        return "%s://%s:%d/mcp" % ("https" if self.tls else "http", host, port)

    def streams(self, items):
        return any(isinstance(i, dict) and ("$raw_chunks" in i or "$endless" in i or "$await_reply" in i
                                            or "$sse_no_blank" in i) for i in items)

    def sleep_of(self, items):
        return sum(i["$sleep"] for i in items if isinstance(i, dict) and "$sleep" in i)

    def _body(self, item, rid):
        if "$big" in item:
            text = "x" * item["$big"]
            return json.dumps({"jsonrpc": "2.0", "id": rid,
                               "result": {"content": [{"type": "text", "text": text}]}})
        return json.dumps(_subst(item, rid))

    def _json(self, items, rid):
        lines = []
        for item in items:
            if "$sleep" in item:
                continue
            if "$raw" in item:
                lines.append(item["$raw"])
                continue
            lines.append(self._body(item, rid))
        return "\n".join(lines).encode()

    def _sse(self, items, rid):
        parts = []
        for item in items:
            if "$sleep" in item:
                continue
            if "$raw" in item:
                parts.append(item["$raw"])
                continue
            parts.append("event: message\ndata: " + self._body(item, rid) + "\n\n")
        return "".join(parts).encode()

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)
