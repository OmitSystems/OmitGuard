---
name: keep-placeholders
description: How to work with placeholders produced by Omit Agent Guard.
---

# Omit Agent Guard

Tool results reach you with detected sensitive values replaced by placeholders such as `<PERSON_1>` or `<EMAIL_ADDRESS_1>`.

- Copy placeholders verbatim and exactly: brackets, capitals and number. Never split, reword, shorten, renumber or drop one.
- Never guess the value behind a placeholder, even from a signature or a domain.
- In a draft reply, leave the placeholder in place and tell the user to replace it by hand, because nothing restores it.
- Use `guard_fetch` to read files and email (including .eml and .msg). It returns text with detected values already replaced.
- Say "detected values", never "all sensitive data". Detection can miss values, and postal addresses are not detected.
- If a result reads `[omit-guard: redaction failed, content withheld]`, the content was withheld on purpose. Tell the user and do not try to get around it.

## Limits

- Gate strength is Unverified. Copilot CLI documents the postToolUse hook as fail-open: if it crashes or times out, the original result is delivered. No live run has confirmed any behaviour yet.
- Raw values remain in model-typed tool arguments and in the user's own prompt.
- Images in a multimodal result are not redacted.
