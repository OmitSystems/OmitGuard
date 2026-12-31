import json
import os
import re
import sys
import threading

FAILED_REPLACEMENT = "[omit-guard: redaction failed, content withheld]"
MAX_HOOK_BYTES = 1000000
# values of "type" and "mode" the host checks; anything else there is redacted like other text
HOST_LITERALS = frozenset({
    "text", "image", "audio", "pdf", "parts", "notebook", "file_unchanged", "resource", "resource_link",
    "content", "files_with_matches", "count",
    "image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf",
})
# under the 60 s in hooks.json: a hook the host kills delivers the original
DEADLINE_S = 45.0


_BASE64 = r"[A-Za-z0-9+/]+={0,2}"
_PAYLOAD = re.compile(_BASE64)
_DATA_URI = re.compile(r"data:(?:image|audio|video)/[\w.+-]+;base64," + _BASE64 + r"\s*")
_MEDIA_MIMES = ("image/", "audio/", "video/", "application/pdf", "application/octet-stream")


def _media(node, key, value):
    # detection corrupts a base64 file and can read nothing in it
    if _DATA_URI.fullmatch(value):
        return True
    if not isinstance(node, dict):
        return False
    mime = str(node.get("mimeType") or node.get("media_type") or "")
    marked = (key == "base64" and "originalSize" in node) or (
        key in ("data", "blob", "image_data") and (node.get("type") == "base64" or mime.startswith(_MEDIA_MIMES)))
    return marked and _PAYLOAD.fullmatch(value) is not None


def _fixed(node, key, value):
    # Claude Code ignores a replacement whose shape differs, and then delivers the original
    return (key in ("type", "mode") and value in HOST_LITERALS) or _media(node, key, value)


def _leaves(node, key=None, parent=None, field=""):
    """Each string to check, with the name of the field that holds it."""
    from omit_guard import credentials
    if isinstance(node, str):
        if not _fixed(parent, key, node):
            yield node, field
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, k, node, credentials.field_name(node, k))
    elif isinstance(node, list):
        for v in node:
            yield from _leaves(v, field=field)


def _map(node, fn, key=None, parent=None):
    if isinstance(node, str):
        return node if _fixed(parent, key, node) else fn(node)
    if isinstance(node, dict):
        return {k: _map(v, fn, k, node) for k, v in node.items()}
    if isinstance(node, list):
        return [_map(v, fn) for v in node]
    return node


def _blank(node, message, key=None):
    if isinstance(node, str):
        return node if key in ("type", "mode") and node in HOST_LITERALS else message
    if isinstance(node, dict):
        out = {k: _blank(v, message, k) for k, v in node.items()}
        if "isImage" in out:
            out["isImage"] = False
        return out
    if isinstance(node, list):
        if node and all(isinstance(v, str) for v in node):
            return [message]
        return [_blank(v, message) for v in node]
    return node


def _withhold(tool, response, message):
    # an MCP result has no fixed shape, so nothing of it is kept, numbers included
    if tool.startswith("mcp__"):
        return message if isinstance(response, str) else [{"type": "text", "text": message}]
    if isinstance(response, dict) and response.get("type") in ("image", "pdf", "parts", "notebook"):
        return {"type": "text", "file": {"filePath": message, "content": message,
                                         "numLines": 1, "startLine": 1, "totalLines": 1}}
    return _blank(response, message)


def _emit(value):
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PostToolUse", "updatedToolOutput": value}})


OWN_TOOLS = {f"mcp__{srv}__{t}" for srv in ("plugin_omit-guard_omit-guard", "omit-guard")
             for t in ("guard_fetch", "guard_redact", "guard_policy", "guard_status")}


def _covered(tool_name):
    return tool_name in OWN_TOOLS


def _redact(response):
    from omit_guard import api, credentials, placeholders, proxy
    leaves = list(_leaves(response))
    strings = [text for text, _ in leaves]
    if sum(len(s.encode("utf-8", "replace")) for s in strings) > MAX_HOOK_BYTES:
        raise ValueError
    key = api.resolve_session_key(os.environ.get("CLAUDE_PROJECT_DIR"), "claude")
    # one call for the whole result: one per string outlasts the hook on a long file list
    redacted = proxy._redact_all(
        strings, key, {i for i, (text, field) in enumerate(leaves) if credentials.is_secret_field(field, text)})
    for i, text in enumerate(redacted):
        noted = placeholders.annotate_result(text, key)
        if noted != text:
            redacted[i] = noted
            break
    parts = iter(redacted)
    return _map(response, lambda s: next(parts))


def _stop():
    # without the event's shape no replacement is accepted, so the turn ends before the model reads it
    return json.dumps({"continue": False, "stopReason": FAILED_REPLACEMENT, "hookSpecificOutput": {
        "hookEventName": "PostToolUse", "updatedToolOutput": FAILED_REPLACEMENT}})


def run(raw):
    try:
        event = json.loads(raw)
        response = event["tool_response"]
        tool = str(event.get("tool_name", ""))
    except BaseException:
        sys.stderr.write("GUARD_HOOK_FAILED\n")
        return _stop()
    try:
        if _covered(tool):
            return _emit(response)
        box = []

        def work():
            try:
                box.append((_redact(response), None))
            except BaseException as e:
                box.append((None, e))

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        worker.join(DEADLINE_S)
        if not box:
            raise TimeoutError
        value, error = box[0]
        if error is not None:
            raise error
        return _emit(value)
    except BaseException as e:
        code = getattr(e, "code", None)
        sys.stderr.write("GUARD_HOOK_FAILED\n")
        if code == "GUARD_NAMES_MODEL_MISSING":
            return _emit(_withhold(tool, response, f"[omit-guard: {code}, content withheld]"))
        return _emit(_withhold(tool, response, FAILED_REPLACEMENT))


if __name__ == "__main__":
    sys.stdout.write(run(sys.stdin.buffer.read().decode("utf-8", "replace")))
    sys.stdout.flush()
    if threading.active_count() > 1:
        os._exit(0)
