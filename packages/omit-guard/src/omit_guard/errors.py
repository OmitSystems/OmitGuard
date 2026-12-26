CODES = (
    "GUARD_DETECTOR_FAILED", "GUARD_SOURCE_UNREADABLE", "GUARD_STORE_BUSY",
    "GUARD_NAMES_MODEL_MISSING", "GUARD_TLS_ERROR", "GUARD_OVERSIZE",
    "GUARD_POLICY_REMOVE_FORBIDDEN", "GUARD_HOOK_FAILED", "GUARD_SOURCE_NOT_ALLOWED",
    "GUARD_TIMEOUT", "GUARD_BAD_ARGUMENT",
)

HOOK_FAILED_TEXT = "[omit-guard: redaction failed, content withheld]"
NON_TEXT_NOTE = "[non-text content withheld]"
DENY_REASON = "Use guard_fetch for this source"
BLOCKED_REQUEST_TEXT = "server request blocked by omit-guard"


class GuardError(Exception):
    def __init__(self, code: str):
        if code not in CODES:
            raise ValueError("unknown guard code")
        super().__init__(code)
        self.code = code
