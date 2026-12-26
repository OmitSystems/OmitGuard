import json
import pathlib
import random

from bench.guard_names.score import REPO, data_dir_checked

WESTERN_FIRST = "James Mary Robert Patricia John Jennifer Michael Linda David Elizabeth William Barbara Richard Susan Joseph Jessica Thomas Sarah Charles Karen Daniel Nancy Matthew Lisa Anthony Betty Mark Margaret Donald Sandra Steven Ashley Paul Kimberly Andrew Emily Joshua Donna Kevin Michelle Brian Carol Edward Amanda George Melissa Ronald Deborah Pierre Sophie Hans Greta Lars Ingrid Carlos Lucia Marco Giulia".split()
WESTERN_LAST = "Smith Johnson Williams Brown Jones Garcia Miller Davis Rodriguez Martinez Hernandez Lopez Gonzalez Wilson Anderson Taylor Moore Jackson Martin Lee Thompson White Harris Clark Lewis Robinson Walker Young Allen King Wright Scott Torres Nguyen Hill Flores Green Adams Nelson Baker Hall Rivera Campbell Mitchell Carter Roberts Dubois Schneider Muller Rossi Bianchi Larsen Jansen".split()
NON_WESTERN = [
    "Priya Sharma", "Rajesh Kumar", "Ananya Iyer", "Vikram Chaudhary", "Sunita Devi", "Arjun Reddy", "Deepika Patel", "Mohan Lal Gupta",
    "Wei Zhang", "Li Na", "Xiaoming Chen", "Yuki Tanaka", "Haruto Sato", "Kenji Watanabe", "Min-jun Kim", "Seo-yeon Park", "Ji-woo Lee",
    "Mohammed Al-Farsi", "Fatima Zahra", "Omar Hassan", "Layla Mansour", "Ahmad Karimi", "Yusuf Demir", "Elif Yilmaz",
    "Chinedu Okafor", "Ngozi Adeyemi", "Kwame Mensah", "Amara Diallo", "Thabo Nkosi", "Zanele Dlamini",
    "Nguyen Van An", "Tran Thi Mai", "Somchai Prasert", "Siti Nurhaliza", "Budi Santoso", "Dmitri Volkov", "Olga Petrova",
    "Aleksandra Kowalska", "Jakub Nowak", "Oleksandr Shevchenko", "Giorgos Papadopoulos", "Dewi Lestari",
]
EMAIL_DOMAINS = ["example.com", "mail.example.org", "corp.example.net", "example.io"]
PRODUCTS = ["Jenkins", "Django", "Docker", "Kubernetes", "Mercury", "Phoenix", "Hudson", "Jira", "Apollo", "Athena", "Grafana", "Prometheus", "Mongoose", "Flask", "Rails", "Gandalf", "Jasmine", "Nagios", "Ansible", "Vagrant"]
PLAIN = [
    "{N} called about the renewal and wants a revised quote by Friday.",
    "Please forward the contract to {N} before the end of the day.",
    "The ticket was reopened by {N} after the second deployment failed.",
    "I met {N} at the conference last week and we agreed to share the slides.",
    "According to {N}, the migration will take three more days.",
    "Can you ask {N} whether the invoice has been paid?",
    "{N} is the new account owner for the Berlin office.",
    "We spoke with {N} and {M} about the onboarding schedule.",
    "Thanks {N}, I have reviewed the draft and left comments.",
    "The report was written by {N} and reviewed by {M}.",
]
LOWER = [
    "hey can you ping {n} about the invoice",
    "ask {n} for the password reset link",
    "just talked to {n}, she said the server is fine",
    "forwarding this to {n} and {m} now",
    "lol {n} never answers slack",
    "need to check with {n} before we merge",
    "email from {n} says the build is broken",
]
SIGNATURE = [
    "Best regards,\n{N}\nSenior Engineer | Acme Corp\n+1 555 0100",
    "Thanks,\n{N}\nSent from my phone",
    "Kind regards\n\n{N}\nHead of Operations\nwww.example.com",
    "Cheers,\n{N}\n-- \nProject Manager, Example Ltd",
    "Sincerely,\n{N}\nDirector of Finance",
    "Regards,\n{N}\nOn call this week",
]
HEADER = [
    "From: {N} <{e}>\nTo: team@example.com\nSubject: Weekly status\n\nHi all, status attached.",
    "From: {e}\nTo: {N} <{f}>\nCc: {M} <{g}>\nSubject: Re: contract\n\nSee below.",
    "To: {N} <{e}>\nFrom: noreply@example.com\nSubject: Your receipt\n\nThank you for your order.",
    "Reply-To: {N} <{e}>\nSubject: Meeting notes\n\nNotes follow.",
]
DECOY = [
    "We run {P} on the build server and {N} maintains the pipeline.",
    "After upgrading {P}, {N} noticed the deploy was slower.",
    "{N} filed a bug against {P} yesterday.",
    "The {P} plugin was installed by {N} last month.",
]


def _fill(template, names, extra=None):
    text, spans, i = "", [], 0
    keys = {"N": names[0], "M": names[-1], "n": names[0], "m": names[-1]}
    keys.update(extra or {})
    while i < len(template):
        if template[i] == "{" and template[i + 2:i + 3] == "}":
            k = template[i + 1]
            val = keys[k]
            if k in "NMnm":
                spans.append([len(text), len(text) + len(val)])
            text += val
            i += 3
        else:
            text += template[i]
            i += 1
    return text, spans


def _name(rng, western=True):
    return rng.choice(WESTERN_FIRST) + " " + rng.choice(WESTERN_LAST) if western else rng.choice(NON_WESTERN)


def _email(name, rng):
    return name.lower().replace(" ", ".").replace("-", "") + "@" + rng.choice(EMAIL_DOMAINS)


def positive_rows(rng, per_bucket=160):
    rows = []

    def add(bucket, text, spans):
        rows.append({"id": f"{bucket}-{len([r for r in rows if r['bucket'] == bucket])}", "bucket": bucket, "text": text, "spans": spans})

    for _ in range(per_bucket):
        n, m = _name(rng), _name(rng)
        t, s = _fill(rng.choice(PLAIN), [n, m]); add("plain", t, s)
        n, m = _name(rng).lower(), _name(rng).lower()
        t, s = _fill(rng.choice(LOWER), [n, m]); add("lowercase", t, s)
        n, m = _name(rng, False), _name(rng, False)
        t, s = _fill(rng.choice(PLAIN), [n, m]); add("non_western", t, s)
        n = _name(rng, rng.random() < 0.7)
        t, s = _fill(rng.choice(SIGNATURE), [n]); add("signature", t, s)
        n, m = _name(rng, rng.random() < 0.6), _name(rng)
        t, s = _fill(rng.choice(HEADER), [n, m], {"e": _email(n, rng), "f": _email(m, rng), "g": _email(m, rng)}); add("email_header", t, s)
        n = _name(rng)
        t, s = _fill(rng.choice(DECOY), [n], {"P": rng.choice(PRODUCTS)}); add("product_name", t, s)
    return rows


def _chunks(paths, count, size, rng):
    texts = []
    for p in sorted(paths):
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if len(text) >= 200:
            texts.append(text)
    out = []
    while texts and len(out) < count:
        text = rng.choice(texts)
        start = rng.randrange(0, max(1, len(text) - size))
        chunk = text[start:start + size]
        if chunk not in out:
            out.append(chunk)
    return out


def negative_rows(rng, per_bucket=100):
    def under(root, *globs):
        return [p for g in globs for p in (REPO / root).rglob(g) if not {"node_modules", ".venv", ".venv-build", ".claude", "target"} & set(p.relative_to(REPO).parts)]

    sets = {
        "source_code": under("packages", "*.py") + under("bench", "*.py") + under("crates", "*.rs"),
        "config_text": under(".", "*.toml") + under("packaging", "*.yml", "*.yaml", "*.json") + under("apps", "tauri.conf.json"),
        "markdown_docs": under("docs", "*.md"),
    }
    rows = []
    for bucket, paths in sets.items():
        for i, text in enumerate(_chunks(paths, per_bucket, 800, rng)):
            rows.append({"id": f"{bucket}-{i}", "bucket": bucket, "text": text, "spans": []})
    return rows


def main():
    out = data_dir_checked()
    rng = random.Random(20261202)
    for name, rows in (("names_labelled.jsonl", positive_rows(rng)), ("fp_code_config.jsonl", negative_rows(rng))):
        with open(out / name, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        print(name, len(rows))


if __name__ == "__main__":
    main()
