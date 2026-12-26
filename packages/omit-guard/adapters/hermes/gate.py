import json
import os
import threading

from omit_guard import api, placeholders
from omit_guard.errors import GuardError

FAILED_TEXT = "[omit-guard: redaction failed, content withheld]"
MAX_HOOK_BYTES = 1000000
HOOK_TIMEOUT_S = 10.0
MAX_STUCK_WORKERS = 3
_stuck: list = []
OUTPUT_FLAG = "\n\n[omit-guard: this text contains placeholders. Replace them by hand before sending. Nothing restores them.]"


def _as_text(result):
    if isinstance(result, str):
        return result
    if isinstance(result, (bytes, bytearray)):
        return bytes(result).decode("utf-8", "replace")
    if isinstance(result, (dict, list)):
        return json.dumps(result, default=str, ensure_ascii=False)
    return None


def _redact(text: str) -> str:
    key = api.resolve_session_key(os.getcwd(), "hermes")
    return api.redact_text(text, session_key=key).text


def _run(text: str) -> str:
    box: list = []

    def work():
        try:
            box.append(_redact(text))
        except GuardError as e:
            missing = e.code == "GUARD_NAMES_MODEL_MISSING"
            box.append(f"[omit-guard: {e.code}, content withheld]" if missing else FAILED_TEXT)
        except BaseException:
            box.append(FAILED_TEXT)

    _stuck[:] = [w for w in _stuck if w.is_alive()]
    if len(_stuck) >= MAX_STUCK_WORKERS:
        return FAILED_TEXT
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(HOOK_TIMEOUT_S)
    if t.is_alive():
        _stuck.append(t)
    return box[0] if box else FAILED_TEXT


def redact_result(tool_name, args, result):
    try:
        if result is None:
            return None
        text = _as_text(result)
        if text is None or len(text.encode("utf-8", "replace")) > MAX_HOOK_BYTES:
            return FAILED_TEXT
        return _run(text)
    except Exception:
        return FAILED_TEXT


def transform_tool_result(tool_name=None, args=None, result=None, **_):
    out = redact_result(tool_name, args, result)
    if isinstance(out, str) and out != FAILED_TEXT and not out.endswith("content withheld]"):
        try:
            return placeholders.annotate_result(out, api.resolve_session_key(os.getcwd(), "hermes"), json_envelope=True)
        except BaseException:
            return out
    return out


def transform_llm_output(response_text=None, **_):
    try:
        if not isinstance(response_text, str):
            return None
        check = placeholders.check_text(response_text)
        if not check.exact and not check.malformed:
            return None
        out = response_text + OUTPUT_FLAG
        if check.malformed:
            out += f"\n[omit-guard: possible broken placeholders: {', '.join(check.malformed[:5])}. Check them.]"
        return out
    except Exception:
        return None
