---
name: omit-guard
description: How to work with placeholders produced by Omit Agent Guard.
---

# Omit Agent Guard

Tool results reach you with detected sensitive values replaced by placeholders such as `<PERSON_1>` or `<EMAIL_ADDRESS_1>`.

- Copy placeholders verbatim and exactly: brackets, capitals and number. Never split, reword, shorten, renumber or drop one.
- Never guess the value behind a placeholder, even from a signature or a domain.
- In a draft reply, leave the placeholder in place and tell the user to replace it by hand, because nothing restores it.
- Use `guard_fetch` to read files and email (including .eml and .msg). It returns text with detected values already replaced.
- `guard_redact` is weaker: the text was already in your context before you called it. Use it for text you will pass onward.
- `guard_policy` can add entity types to the policy. It cannot remove any.
- Say "detected values", never "all sensitive data". Detection can miss values, and postal addresses are not detected.
- If a result reads `[omit-guard: redaction failed, content withheld]`, the content was withheld on purpose. Tell the user and do not try to get around it.

## Limits

- Gate strength is Unverified. It fails open: if the hook errors or hangs, Hermes delivers the raw result, and for about 60 seconds after a timeout the hook is not called at all.
- Raw values remain in model-typed tool arguments and in the user's own prompt.
- `hermes omit trace` is for the human and is a hygiene check, not a security boundary. It refuses inside Hermes agent shells.
- Images in a multimodal result are not redacted.
