# Omit Agent Guard for Antigravity CLI

Strength: Advisory

An Antigravity plugin. Install: `agy plugin install packages/omit-guard/adapters/antigravity`.

- `hooks.json` registers a `PostToolUse` hook that replaces the tool result with a redacted copy (`overwriteResult`).
- `mcp_config.json` runs `omit-guard serve --host antigravity`, which gives the model `guard_fetch`, `guard_redact`, `guard_policy` and `guard_status`.
- Wrap other MCP servers with `omit-guard proxy --host antigravity -- CMD...`.

## Limits

- Advisory, not Strong: the host fails open. A hook that times out, crashes or exits non-zero leaves the raw result in front of the model.
- The host also stores the original tool output on disk, where the model can read it back in a later turn.
- Raw values remain in model-typed tool arguments and in the user's own prompt.
- The hook needs `python` on PATH with `omit_guard` installed. Run `omit-guard setup` once so names detection works; until then results are withheld with `GUARD_NAMES_MODEL_MISSING`.
