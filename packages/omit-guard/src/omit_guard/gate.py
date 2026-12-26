_UNVERIFIED = {"mcp": "Unverified", "builtin": "Unverified"}

GATE: dict[str, dict[str, str]] = {
    "hermes": {"mcp": "Unverified", "builtin": "Advisory"},
    "claude-code": {"mcp": "Strong", "builtin": "Advisory"},
    "claude-desktop": dict(_UNVERIFIED),
    "cowork": dict(_UNVERIFIED),
    "copilot-cli": dict(_UNVERIFIED),
    "antigravity": {"mcp": "Advisory", "builtin": "Advisory"},
    "codex": dict(_UNVERIFIED),
    "generic": dict(_UNVERIFIED),
}


def gate_for(host: str | None) -> dict[str, str]:
    return dict(GATE.get(host or "generic", _UNVERIFIED))


PROXY_NOTE = "mcp Strong applies only to MCP servers wrapped by omit-guard proxy; the hook path is Advisory."


def note_for(host: str | None) -> str | None:
    return PROXY_NOTE if gate_for(host).get("mcp") == "Strong" else None
