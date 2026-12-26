import hashlib
import json
import os
import random
import re

from bench.guard_names.build_set import NON_WESTERN, WESTERN_FIRST, WESTERN_LAST
from bench.guard_placeholders.score import data_dir_checked, placeholders

PER_TASK = 100
TASKS = ("email_reply", "summary", "table", "translate")
TOPICS = ["the renewal quote", "the Berlin migration", "the invoice dispute", "the onboarding schedule", "the audit findings", "the shipping delay", "the budget review", "the security incident"]
EMAIL = [
    "Hi {a},\n\nI spoke with {b} about {t}. Could you call me on {p} or write to {e} by Friday?\n\nThanks,\n{c}",
    "Dear {a},\n\nPlease find the update on {t}. {b} asked that replies go to {e}, and {c} can be reached at {p}.\n\nRegards",
]
NOTES = [
    "Meeting notes. Attendees: {a}, {b}, {c}. {a} reported progress on {t}. {b} will follow up by email at {e}. Action: {c} to phone {p} and confirm.",
    "Call summary. {a} raised concerns about {t}. {b} agreed to review. Contact for questions: {e}, {p}. {c} owns the next step.",
]
TABLE = [
    "Name | Email | Phone | Topic\n{a} | {e} | {p} | {t}\n{b} | {e2} | {p2} | {t}\n{c} | {e3} | {p3} | {t}",
]
INSTRUCTION = {
    "email_reply": "Write a short reply to this email.",
    "summary": "Summarise this text in two sentences.",
    "table": "Rewrite this table as a bulleted list, one bullet per row.",
    "translate": "Translate this text into German.",
}
TEMPLATES = {"email_reply": EMAIL, "summary": NOTES, "table": TABLE, "translate": NOTES + EMAIL}


def person(rng):
    return rng.choice(NON_WESTERN) if rng.random() < 0.3 else f"{rng.choice(WESTERN_FIRST)} {rng.choice(WESTERN_LAST)}"


def fill(rng, template):
    f = {k: person(rng) for k in "abc"}
    for i, k in enumerate(("", "2", "3")):
        local = re.sub(r"\W", "", f["abc"[i]]).lower()
        f["e" + k] = f"{local}@example.com"
        f["p" + k] = f"+1 415 555 {rng.randint(0, 9999):04d}"
    f["t"] = rng.choice(TOPICS)
    return template.format(**f), f


def main():
    data = data_dir_checked()
    os.environ["OMIT_DATA_DIR"] = str(data / "guard_home")
    from omit_guard import api, names
    from omit_guard.types import Detection

    names.set_enabled(False)
    rng = random.Random(7)
    n = 0
    with open(data / "prompts.jsonl", "w", encoding="utf-8", newline="\n") as out:
        for task in TASKS:
            for i in range(PER_TASK):
                raw, f = fill(rng, rng.choice(TEMPLATES[task]))
                spans = [Detection(m.start(), m.end(), "PERSON", 1.0) for k in "abc" for m in re.finditer(re.escape(f[k]), raw)]
                pid = f"{task}-{i:03d}"
                key = hashlib.sha256(pid.encode()).hexdigest()[:16]
                text = api.redact_text(raw, session_key=key, extra_spans=spans).text
                expected = sorted(set(placeholders(text)))
                if expected:
                    out.write(json.dumps({"id": pid, "task": task, "redacted": text, "expected": expected, "instruction": INSTRUCTION[task]}) + "\n")
                    n += 1
    print("wrote", n, "prompts to", data / "prompts.jsonl")


if __name__ == "__main__":
    main()
