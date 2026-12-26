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
- `guard_policy` can add entity types to the policy. It cannot remove any.
- Say "detected values", never "all sensitive data". Detection can miss values, and postal addresses are not detected.
- If a result reads `[omit-guard: redaction failed, content withheld]`, the content was withheld on purpose. Tell the user and do not try to get around it.
