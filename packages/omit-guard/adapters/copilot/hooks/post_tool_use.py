import json
import os
import sys

try:
    from omit_guard import api, placeholders
    from omit_guard.errors import GuardError
except Exception:
    api = placeholders = None

    class GuardError(Exception):
        code = None

FAILED_TEXT = "[omit-guard: redaction failed, content withheld]"
MAX_HOOK_BYTES = 1000000
OWN_TOOLS = {p + t for p in ("", "omit-guard-") for t in ("guard_fetch", "guard_redact", "guard_policy", "guard_status")}


def _emit(text: str) -> None:
    out = {"modifiedResult": {"resultType": "success", "textResultForLlm": text}}
    sys.stdout.write(json.dumps(out))


def _covered(tool: str) -> bool:
    return tool in OWN_TOOLS


def main() -> None:
    try:
        payload = json.loads(sys.stdin.buffer.read(MAX_HOOK_BYTES * 2 + 1).decode("utf-8", "replace"))
        if _covered(str(payload.get("toolName", ""))):
            sys.stdout.write("{}")
            return
        text = (payload.get("toolResult") or {}).get("textResultForLlm")
        if not isinstance(text, str):
            sys.stdout.write("{}")
            return
        if len(text.encode("utf-8", "replace")) > MAX_HOOK_BYTES:
            _emit(FAILED_TEXT)
            return
        key = api.resolve_session_key(payload.get("cwd") or os.getcwd(), "copilot")
        _emit(placeholders.annotate_result(api.redact_text(text, session_key=key).text, key))
    except GuardError as e:
        if e.code == "GUARD_NAMES_MODEL_MISSING":
            _emit(f"[omit-guard: {e.code}, content withheld]")
        else:
            _emit(FAILED_TEXT)
            sys.stderr.write("GUARD_HOOK_FAILED")
    except BaseException:
        _emit(FAILED_TEXT)
        sys.stderr.write("GUARD_HOOK_FAILED")


if __name__ == "__main__":
    main()
