---
name: keep-placeholders
description: How to work with placeholders produced by Omit Agent Guard.
---

# Omit Agent Guard

Tool results reach you with detected sensitive values replaced by placeholders such as `<PERSON_1>` or `<EMAIL_ADDRESS_1>`.

- Copy placeholders verbatim and exactly: brackets, capitals and number. Never split, reword, shorten, renumber or drop one.
- Never guess the value behind a placeholder, even from a signature or a domain.
- In a draft reply, leave the placeholder in place and tell the user to replace it by hand, because nothing restores it.
- Never call a tool to reveal a value. No tool does that.
- Use `guard_fetch` to read files and email (including .eml and .msg).
- If a result reads `[omit-guard: redaction failed, content withheld]`, the content was withheld on purpose. Tell the user and do not try to get around it.
- Say "detected values", never "all sensitive data".

## Limits

- Gate strength: Only MCP servers wrapped by the proxy are Strong. Built-in tools (Read, Bash) and unwrapped MCP servers are Advisory: if the hook fails or times out, Claude Code delivers the original output.
- Raw values remain in your own prompt and in model-typed tool arguments.
