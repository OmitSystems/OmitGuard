# Install Agent Guard in Antigravity (agy)

Strength: Advisory. The plugin rewrites tool results with a PostToolUse hook and wraps MCP servers with the proxy. Both are Advisory: the host fails open when a hook is slow or killed and stores the original result where the model can read it back.

Free means everything: every detector, names included, every adapter and the proxy, with no licence and no trial. The only paid part is the fine-tuned Accuracy model, a later addition that arrives through an installed, entitled Omit. Nothing in this install needs it.

## 1. Fresh-install behaviour

A fresh install has no names model. Names are `missing` and every redaction fails closed with `GUARD_NAMES_MODEL_MISSING` until `omit-guard setup` runs. This is intended: there is no silent fallback to a weaker mode.

## 2. Prerequisites

Python 3.11 or newer, in the same environment the host will start `omit-guard` from.

## 3. Install the package

```
pip install ./packages/omit-guard
```

Run this from a clone of the repository, or install the published package with `uv tool install omit-guard`.

## 4. First run

Run `omit-guard setup`. It prints the limits, then asks y/N before it downloads the names model once from github.com, showing the URL and size (33.5 MB). Servers, hooks and the proxy never download. Air-gapped: `omit-guard names install --from WHEEL`.

## 5. Connect the host

```
agy plugin validate --strict ./packages/omit-guard/adapters/antigravity
agy plugin install ./packages/omit-guard/adapters/antigravity
agy plugin list --json
```

Target `agy`, not Gemini CLI. A Gemini extension imported with `agy plugin import gemini` carries `AfterTool` hooks that Antigravity ignores.

Hook commands run through `cmd.exe` on Windows: use an absolute interpreter path with forward slashes.

`omit-guard setup` can wrap stdio and URL entries in the global `~/.gemini/config/mcp_config.json` and the workspace `.agents/mcp_config.json`. A URL entry becomes a stdio entry: the URL moves to `--url` and a header value that is a variable reference moves to `--header-env NAME=ENVVAR`, where argv carries names only and the variable holds the full header value. An entry with a literal header value, a query string, userinfo or `oauth` is refused and left unwrapped. URL wrapped servers are Unverified. The y/N prompt, private backup, tracked-file warning and unwrap behaviour are described in [Any MCP host](install-any-mcp-host.md).

## 6. Verify

```
omit-guard status
```

Names must read `on`. The status output also names the gate strength for the host, which is the word in `status-wording.md` and no stronger.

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
- Tool results that carry placeholders get a short note once per session on every host this guide covers. The warning that a reply contains placeholders is added only on Hermes, because no other host has a documented hook that rewrites the model's reply.
