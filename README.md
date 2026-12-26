# Omit Guard

Redacts sensitive values (email, cards, IDs, secrets, names) from files and tool output before an AI agent's model reads them. Values become stable typed placeholders such as `<PERSON_1>`. Only a human can reverse them, with `omit-guard trace`.

Free and local. Nothing leaves the machine except the one-time names model download, which you approve.

Install for Claude Code, from a terminal:

```
uvx omit-guard install claude-code
```

Or, with the `omit-guard` command already installed (`uv tool install omit-guard`), inside Claude Code:

```
/plugin install omit-guard --marketplace OmitSystems/OmitGuard
```

Then run `omit-guard setup` once. Until it has run, every redaction is withheld. Other hosts: see `docs/guard`.

What is in this repo:

- `packages/omit-guard/src/omit_guard`: the core engine, the MCP server and the `omit-guard proxy` wrapper for other MCP servers.
- `packages/omit-guard/adapters`: one plugin per host (Hermes, Claude Code, Codex, Copilot CLI, Antigravity, and an `.mcpb` bundle for Claude Desktop), each with its skills, hooks and MCP config.
- `docs/guard`: install pages per host and the limits. `docs/verification`: what was and was not verified per host.
- `tests/guard`: the test suite. Run `pip install -e packages/omit-guard pytest` then `pytest tests/guard`.

Status: pre-release. Every host is Unverified or Advisory, except MCP servers wrapped by `omit-guard proxy` on Claude Code, which are Strong. See `docs/guard/status-wording.md`.

Licence: MIT, see `LICENSE`. Third-party components are listed in `packages/omit-guard/NOTICE`.
