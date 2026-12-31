# Omit Agent Guard: install and limits

Agent Guard redacts detected sensitive values from tool and file content before an AI agent's model reads them. It is local, and the only network use is the one consented names-model download.

Free means everything: every detector, names included, every adapter and the proxy, with no licence and no trial. The only paid part is the fine-tuned Accuracy model, a later addition that arrives through an installed, entitled Omit. Nothing in this install needs it.

## Install pages

- [Hermes](install-hermes.md)
- [Claude Code](install-claude-code.md)
- [Claude Desktop](install-claude-desktop.md)
- [Codex](install-codex.md)
- [GitHub Copilot CLI](install-copilot-cli.md)
- [Antigravity](install-antigravity.md)
- [Any MCP host](install-any-mcp-host.md)

Per-host strength words are in [status-wording.md](status-wording.md). A host is never described as protected beyond its verdict.

`omit-guard setup` wraps servers found in the supported host configs after a y/N per server, and `omit-guard unwrap` restores them; each install page describes what its host supports. For Claude Code the one-line install is `uvx omit-guard install claude-code`.

## Sizes

The names model is a 33.5 MB download. Measured sizes are in `sizes.json`.

## Limits

- Agent Guard redacts detected values, not all sensitive data.
- Postal addresses and usernames are not detected in v1.
- Passwords and keys are found by a known token format, or by a name beside the value, such as `DB_PASSWORD=`, `"password":` or `user:pass@host`. A password with no such name near it is not detected, and neither is one held in a list or a nested object below the name, such as `"password": ["x"]` inside text, a short flag such as `mysql -pX`, a `Cookie:` header, or a name and value with another field between them. In source code, a value that looks like a variable or a call stays readable, and a label such as `password: "Enter it here"` can be hidden.
- Names are found by an imperfect English model (spaCy `md`) and non-English names are not covered. Email header display names are redacted only when a .eml or .msg file is read through `guard_fetch`, not for mail that reaches the model through hooks or the proxy.
- What you type in the prompt box is not protected. Agent Guard covers tool and file content only.
- Pictures and recordings are not read. The Claude Code hook passes images, PDF files and audio to the model unredacted, image pixels and PDF text included. An MCP server wrapped by `omit-guard proxy` has its non-text parts replaced with a note.
- `omit-guard trace` is hygiene, not a security boundary. On a host where the agent has a shell, a compromised agent can read the original file or the store.
- On first run, `omit-guard setup` downloads the names model once from github.com after you answer y/N, showing the URL and size. Servers, hooks and the proxy never download. Air-gapped: `omit-guard names install --from WHEEL`.
- Until the model is installed, names are `missing` and every call fails closed with `GUARD_NAMES_MODEL_MISSING`.
- URL wrapped servers are Unverified. TLS verification cannot be disabled; TLS-inspecting networks can produce `GUARD_TLS_ERROR`, and v1 has no custom CA or workaround.
- On Claude Code, while the names model is missing, a result that holds only an image has no text to check and is still delivered.
- The Claude Code hook checks text only: a number in a JSON result, such as a card number stored as an integer, is not checked. The proxy checks numbers.
