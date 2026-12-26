# Omit Agent Guard for Codex

Strength: Unverified.

If the `guard_paths` file is missing, the hook allows every path and nothing is blocked.

Install: `codex plugin marketplace add ./local-marketplace-root`, then run `codex`, open `/plugins`, pick omit-guard and start a new session. Trust the hook in `/hooks` or it never runs.

Copy `guard_paths.example.json` to `~/.codex/omit-guard/guard_paths.json` (or point `OMIT_GUARD_RAW_PATHS` at it) and list the folders to route through `guard_fetch`.

Add the MCP server in `~/.codex/config.toml`, since a bundled stdio server is not documented for plugins:

    [mcp_servers.omit-guard]
    command = "omit-guard"
    args = ["serve"]
    startup_timeout_sec = 60

Placeholder note: the hook here only denies raw paths and has no rewrite path, so only `guard_fetch` through the MCP server appends the once-per-session placeholder note. Other Codex tool results get no note.
