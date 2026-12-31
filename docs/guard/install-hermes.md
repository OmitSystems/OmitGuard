# Install Agent Guard in Hermes

Strength: Advisory for tool results through the plugin hook, Unverified for MCP-server tools. The Hermes plugin registers the four guard tools and a transform_tool_result hook. It was installed and run on a real Hermes v0.23.5: the model received placeholders only. Hermes fails open if the hook crashes, hangs or never loads, so it can never be Strong.

Free means everything: every detector, names included, every adapter and the proxy, with no licence and no trial. The only paid part is the fine-tuned Accuracy model, a later addition that arrives through an installed, entitled Omit. Nothing in this install needs it.

## 1. Fresh-install behaviour

A fresh install has no names model. Names are `missing` and every redaction fails closed with `GUARD_NAMES_MODEL_MISSING` until `omit-guard setup` runs. This is intended: there is no silent fallback to a weaker mode.

## 2. Prerequisites

Python 3.11 or newer. The package must be installed into the environment Hermes runs plugins in, which has no pip: use the `uv` that ships with Hermes (`~/.hermes/tools/uv-*/uv pip install --python <hermes venv>/bin/python ...`). Hermes refuses plugin dependencies given as direct URLs, so the plugin pulls the package from PyPI by pinned version.

## 3. Install the package

```
<hermes uv> pip install --python <hermes venv>/bin/python ./packages/omit-guard
```

Run this from a clone of the repository.

The one-line install, which needs no clone, is `omit-guard install hermes`. Its pinned `python_dependencies` entry installs the package into the Hermes plugin interpreter, which is distinct from a uv tool environment. That published route has not been run on a live Hermes yet; the local install above has.

## 4. First run

Run `omit-guard setup`. It prints the limits, then asks y/N before it downloads the names model once from github.com, showing the URL and size (33.5 MB). Servers, hooks and the proxy never download. Air-gapped: `omit-guard names install --from WHEEL`. Setup does not wrap Hermes servers in v1: after the names offer it prints that setup wrap is not supported and leaves every Hermes config untouched.

## 5. Connect the host

```
hermes plugins install "file:///<path to your clone>#packages/omit-guard/adapters/hermes" --yes-deps --enable
```

This is the form that was run on a real install from a local git repository. After editing plugin code, run `hermes plugins disable omit-guard` then `hermes plugins enable omit-guard`: Hermes keeps the old code in a background process.

Hermes reply restoration is not shipped. `hermes omit trace` is refused when it runs inside an agent shell; that is a hygiene check, not a security boundary.

Placeholder safety: when a tool result carries placeholders and is not JSON, the plugin appends one short note per session telling the model to copy them exactly and never guess the value. The second hook, `transform_llm_output`, adds a warning line to a reply that contains placeholders, and lists any that look broken, so you replace them by hand before sending. Nothing restores them.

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
