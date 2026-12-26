import json
import os
import re
import sys

DENY_REASON = "Use guard_fetch for this source"
FAILED_TEXT = "[omit-guard: redaction failed, content withheld]"
MAX_HOOK_BYTES = 1000000
OWN_TOOLS = {f"mcp__omit-guard__{t}" for t in ("guard_fetch", "guard_redact", "guard_policy", "guard_status")}
DEFAULT_PATHS = os.path.join("~", ".codex", "omit-guard", "guard_paths.json")


def _norm(p):
    return os.path.normcase(os.path.realpath(p))


def _roots():
    path = os.path.expanduser(os.environ.get("OMIT_GUARD_RAW_PATHS") or DEFAULT_PATHS)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list) or not all(isinstance(x, str) for x in data):
        raise ValueError("guard_paths")
    return [_norm(os.path.expanduser(x)) for x in data if x]


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


def _under(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _hits(payload, roots):
    cwd = payload.get("cwd") or os.getcwd()
    for s in _strings(payload.get("tool_input")):
        for tok in [s, *re.split(r"[\s'\"=;|&<>()]+", s)]:
            if tok and any(_under(_norm(os.path.join(cwd, tok)), r) for r in roots):
                return True
    return False


def _deny():
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": DENY_REASON,
    }}


def decide(raw):
    try:
        if len(raw) > MAX_HOOK_BYTES:
            return _deny()
        payload = json.loads(raw)
        roots = _roots()
        name = payload.get("tool_name") or ""
        if name in OWN_TOOLS:
            return None
        return _deny() if _hits(payload, roots) else None
    except Exception:
        return _deny()


def main():
    out = decide(sys.stdin.buffer.read(MAX_HOOK_BYTES + 1))
    if out is not None:
        sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
