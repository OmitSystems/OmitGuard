import json

DENY_REASON = "Use guard_fetch for this source"

print(json.dumps({"hookSpecificOutput": {
    "hookEventName": "PreToolUse",
    "permissionDecision": "deny",
    "permissionDecisionReason": DENY_REASON,
}}))
