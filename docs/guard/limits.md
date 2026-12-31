# Limits

The single source of the honest-limits copy. Every install page and the download page reuse this block verbatim.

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
