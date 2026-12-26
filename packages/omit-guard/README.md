# Omit Guard

Redacts sensitive values (email, cards, IDs, secrets, names) from files and tool output before an AI agent's model reads them. Values become stable typed placeholders such as `<PERSON_1>`. Only a human can reverse them, with `omit-guard trace`.

Free and local. Nothing leaves the machine except the one-time names model download, which you approve.

Claude Code, from a terminal:

```
uvx omit-guard install claude-code
```

Other hosts, limits and what was verified per host: https://github.com/OmitSystems/OmitGuard

Status: pre-release. Every host is Unverified or Advisory, except MCP servers wrapped by `omit-guard proxy` on Claude Code, which are Strong.
