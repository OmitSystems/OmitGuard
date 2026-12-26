import json
import os
import sys
import threading

FAILED_REPLACEMENT = "[omit-guard: redaction failed, content withheld]"
MAX_HOOK_BYTES = 1000000
HOOK_TIMEOUT_S = 15.0
NAMES_MISSING = "GUARD_NAMES_MODEL_MISSING"
OWN_SERVER = "omit-guard_omit-guard"
OWN_TOOLS = {"guard_fetch", "guard_redact", "guard_policy", "guard_status"}


def _emit(reason: str | None) -> None:
    body = "{}" if reason is None else json.dumps({"overwriteResult": reason})
    sys.stdout.buffer.write(body.encode("utf-8"))
    sys.stdout.buffer.flush()


def _skip(call) -> bool:
    if not isinstance(call, dict):
        return False
    args = call.get("args")
    if not isinstance(args, dict):
        args = {}
    name = call.get("name")
    if name == "call_mcp_tool":
        return args.get("ServerName") == OWN_SERVER and args.get("ToolName") in OWN_TOOLS
    return name in {f"mcp_{OWN_SERVER}_{t}" for t in OWN_TOOLS}


def _redact(text: str, cwd) -> str:
    from omit_guard import api, placeholders
    key = api.resolve_session_key(cwd if isinstance(cwd, str) and cwd else os.getcwd(), "antigravity")
    return placeholders.annotate_result(api.redact_text(text, session_key=key).text, key)


def _decide(raw: bytes) -> str | None:
    if len(raw) > MAX_HOOK_BYTES:
        return FAILED_REPLACEMENT
    payload = json.loads(raw.decode("utf-8"))
    if _skip(payload.get("toolCall")):
        return None
    result = payload.get("result")
    if not result:
        return None
    if not isinstance(result, str):
        return FAILED_REPLACEMENT
    return _redact(result, payload.get("cwd"))


def main() -> int:
    box: list = []

    def work():
        try:
            box.append(_decide(sys.stdin.buffer.read(MAX_HOOK_BYTES + 1 + 4096)))
        except BaseException as e:
            code = getattr(e, "code", None)
            if code == NAMES_MISSING:
                box.append(f"[omit-guard: {NAMES_MISSING}, content withheld]")
            else:
                sys.stderr.write("GUARD_HOOK_FAILED\n")
                box.append(FAILED_REPLACEMENT)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(HOOK_TIMEOUT_S)
    if not box:
        sys.stderr.write("GUARD_HOOK_FAILED\n")
        _emit(FAILED_REPLACEMENT)
        os._exit(0)
    _emit(box[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
