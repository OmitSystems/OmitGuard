# Status wording

The only words a page, a status line or the download page may use for a host. Strong needs a verification file under `docs/verification/` recording that the seeded, slow and killed tests passed, shown as `Gate <surface>: Strong`. No page may state more than the row below.

| Host | Mechanism | Surface | Allowed word |
| --- | --- | --- | --- |
| hermes | plugin hook | mcp | Unverified |
| hermes | plugin hook | builtin | Advisory |
| claude-code | proxy, wrapped servers only | mcp | Strong |
| claude-code | plugin hook (also MCP results not behind the proxy) | builtin | Advisory |
| claude-desktop | MCP server | mcp | Unverified |
| claude-desktop | none | builtin | Unverified |
| codex | proxy | mcp | Unverified |
| codex | hook | builtin | Unverified |
| copilot-cli | plugin hook and proxy | mcp | Unverified |
| copilot-cli | plugin hook | builtin | Unverified |
| antigravity | plugin hook and proxy | mcp | Advisory |
| antigravity | plugin hook | builtin | Advisory |
| any-mcp-host | omit-guard stdio proxy | wrapped-stdio-server | Strong for the wrapped stdio server only |

Free means everything, names included. Only the fine-tuned Accuracy model is paid, and it arrives later through an installed Omit.
