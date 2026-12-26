import json
import os
import re
import sys
import time

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_NUM = re.compile(r"\d{9,}")
_seen: dict[str, dict[str, int]] = {}


def fake_redactor(text, *, session_key, types=None):
    from omit_guard.types import RedactResult
    if os.environ.get("P1_FAKE_RAISE"):
        raise RuntimeError(text)
    if os.environ.get("P2_FAKE_SLEEP"):
        time.sleep(float(os.environ["P2_FAKE_SLEEP"]))
    book = _seen.setdefault(session_key, {})

    def sub(m):
        return f"<EMAIL_ADDRESS_{book.setdefault(m.group(0), len(book) + 1)}>"

    return RedactResult(_NUM.sub("<PHONE_NUMBER_0>", _EMAIL.sub(sub, text)), {})


def _subst(node, rid):
    if node == "$ID":
        return rid
    if isinstance(node, list):
        return [_subst(x, rid) for x in node]
    if isinstance(node, dict):
        return {k: _subst(v, rid) for k, v in node.items()}
    return node


def _emit(item, rid):
    if "$big" in item:
        text = "x" * item["$big"]
        out = {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": text}]}}
        sys.stdout.write(json.dumps(out) + "\n")
    elif "$raw" in item:
        sys.stdout.write(item["$raw"] + "\n")
    elif "$rawbytes" in item:
        sys.stdout.flush()
        sys.stdout.buffer.write(item["$rawbytes"].encode().decode("unicode_escape").encode("latin-1") + b"\n")
        sys.stdout.buffer.flush()
        return
    elif "$stderr" in item:
        sys.stderr.write(item["$stderr"] + "\n")
        sys.stderr.flush()
    elif "$sleep" in item:
        time.sleep(item["$sleep"])
        return
    elif "$exit" in item:
        sys.stdout.flush()
        sys.exit(item["$exit"])
    else:
        sys.stdout.write(json.dumps(_subst(item, rid)) + "\n")
    sys.stdout.flush()


def main():
    script = json.load(open(sys.argv[1]))
    for item in script.get("$start", []):
        _emit(item, None)
    record = script.get("$record")
    for line in sys.stdin:
        if record:
            with open(record, "a", encoding="utf-8") as f:
                f.write(line)
        try:
            req = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(req, dict):
            continue
        method = req.get("method")
        for item in script.get(method, []) if isinstance(method, str) else []:
            _emit(item, req.get("id"))


if __name__ == "__main__":
    main()
