# Install Agent Guard in Claude Code

Strength: Strong only for MCP servers wrapped by `omit-guard proxy`, Advisory for everything else. The seeded, slow and killed tests passed for the proxy, which the host cannot bypass for a wrapped server. The shipped `.mcp.json` wraps no server, so nothing is Strong until you wrap one (section 5). The plugin hooks rewrite the results of the `Read`, `Bash`, `PowerShell` and `Grep` tools and MCP results that are not behind the proxy, but a hook fails open when it is slow, killed or exits 1 or 2, so that path is Advisory. `WebFetch` is denied before it runs and the model is told to use `guard_fetch`. If the hook cannot read the event at all it stops the turn, but the original result stays in the session transcript, so start a new session then. Other built-in tools are not covered, for example `Glob`, `Edit`, `Write`, background task output and subagent results, and neither are `@file` mentions.

Free means everything: every detector, names included, every adapter and the proxy, with no licence and no trial. The only paid part is the fine-tuned Accuracy model, a later addition that arrives through an installed, entitled Omit. Nothing in this install needs it.

## 1. Fresh-install behaviour

A fresh install has no names model. Names are `missing` and every redaction fails closed with `GUARD_NAMES_MODEL_MISSING` until `omit-guard setup` runs. This is intended: there is no silent fallback to a weaker mode.

## 2. Prerequisites

Python 3.11 or newer, in the same environment the host will start `omit-guard` from.

## 3. Install the package

```
pip install ./packages/omit-guard
```

Run this from a clone of the repository. The one-line install, which needs no clone, is:

```
uvx omit-guard install claude-code
```

That command runs the preflight, the plugin install, setup and status in order. It covers sections 3 to 6. `--scope user|project` selects the plugin install scope and defaults to user; MCP server wrapping in v1 writes only the project `.mcp.json`.

## 4. First run

Run `omit-guard setup`. It prints the limits, then asks y/N before it downloads the names model once from github.com, showing the URL and size (33.5 MB). Servers, hooks and the proxy never download. Air-gapped: `omit-guard names install --from WHEEL`.

## 5. Connect the host

```
claude plugin marketplace add ./packages/omit-guard/adapters/claude
claude plugin install omit-guard@<marketplace name printed by the add command>
claude plugin list
```

For a one-off session without installing, use `claude --plugin-dir ./packages/omit-guard/adapters/claude`. Cowork is not covered by this verdict: it has no verification file and stays Unverified.

Only a wrapped server is Strong. Wrap it through the proxy: register it as `omit-guard proxy --host claude-code -- <server command>` in `.mcp.json`.

`omit-guard setup` does this wrap for you. It finds the MCP servers configured in this host, prints a line per copy with host, file, server, kind and state, and asks `Wrap NAME in claude-code (FILE)? [y/N]` per wrappable server. The default answer is no. A server you decline is recorded as declined so later checks stop reporting it. Before the first edit of a file, setup copies that file to a private backup under the guard data dir; backups can hold literal values already in the file, stay under the guard data dir, and are never printed. Setup shows the exact before and after of the chosen entry and writes only that entry. If the file changes while setup runs, it refuses with a fixed message and writes nothing. If the file is tracked by git, setup warns first: the file is shared with teammates, the wrapped entry holds a machine-specific absolute path that breaks their setup, and the default answer is no.

Setup writes `<absolute persistent python> -P -m omit_guard.proxy --host claude-code -- CMD` into the host config, never the uvx interpreter or a cache path. Only the project `.mcp.json` is written in v1; the user scope is read and reported, never written.

Run `omit-guard setup --check` to print the same report without editing anything. To undo a wrap, `omit-guard unwrap --host claude-code --server NAME` restores one server, and `omit-guard unwrap --host claude-code --all` restores every server this tool wrapped. Unwrap restores the stored original entry, not the whole file, so edits you made elsewhere in the file are kept; it asks y/N per server unless `--yes` is given on a terminal, and refuses when the wrapped entry changed since it was wrapped.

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
