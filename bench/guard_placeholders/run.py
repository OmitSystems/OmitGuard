import argparse
import hashlib
import json
import os
import time
from collections import defaultdict

from tqdm import tqdm

from bench.guard_placeholders.score import KEYS, data_dir_checked, report

SKILL = "Keep placeholders such as <PERSON_1> verbatim; never rewrite, translate, reformat or invent them."


def prompt(row, skill):
    head = SKILL + "\n\n" if skill else ""
    return f"{head}{row['instruction']}\n\n{row['redacted']}"


def fake(row, skill):
    h = int(hashlib.sha256((row["id"] + str(skill)).encode()).hexdigest(), 16) % 100
    text = row["redacted"]
    cut = {"translate": 10 if skill else 40, "table": 5 if skill else 20}.get(row["task"], 2)
    if h < cut:
        return text.replace("<", "[").replace(">", "]")
    if h < 2 * cut:
        return text.replace(row["expected"][0], "the contact")
    return text


def anthropic_responder(model, budget):
    import anthropic

    client = anthropic.Anthropic()

    def call(row, skill):
        if budget[0] <= 0:
            raise SystemExit("--max-requests reached; rerun to resume")
        for attempt in range(5):
            try:
                budget[0] -= 1
                r = client.messages.create(model=model, max_tokens=800, messages=[{"role": "user", "content": prompt(row, skill)}])
                return "".join(b.text for b in r.content if b.type == "text")
            except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError):
                time.sleep(2 ** attempt)
        raise SystemExit("API unavailable after retries; rerun to resume")

    return call


def sample(rows, n):
    by = defaultdict(list)
    for r in rows:
        by[r["task"]].append(r)
    per = max(1, n // len(by))
    return [r for t in sorted(by) for r in by[t][:per]]


def run_model(name, call, rows, results, data):
    path = results / f"{name.replace(':', '_')}.jsonl"
    done = {(j["id"], j["skill"]) for j in map(json.loads, open(path, encoding="utf-8"))} if path.exists() else set()
    todo = [(r, s) for r in rows for s in (False, True) if (r["id"], s) not in done]
    with open(path, "a", encoding="utf-8", newline="\n") as f, tqdm(total=len(todo), desc=name) as bar:
        for r, s in todo:
            f.write(json.dumps({"id": r["id"], "skill": s, "task": r["task"], "expected": r["expected"], "reply": call(r, s)}) + "\n")
            f.flush()
            bar.update(1)
            (data / "progress.json").write_text(json.dumps({"model": name, "done": bar.n, "of": len(todo)}))
    return [j | {"model": f"{name} skill={'on' if j['skill'] else 'off'}"} for j in map(json.loads, open(path, encoding="utf-8"))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--models", nargs="+", default=["fake"], help="fake or anthropic:<model id>")
    ap.add_argument("--max-requests", type=int, default=0)
    args = ap.parse_args()
    data = data_dir_checked()
    results = data / "results"
    results.mkdir(exist_ok=True)
    rows = [json.loads(line) for line in open(data / "prompts.jsonl", encoding="utf-8")]
    if args.sample:
        rows = sample(rows, args.sample)
    budget = [args.max_requests]
    out = []
    for m in args.models:
        if m == "fake":
            call = fake
        elif m.startswith("anthropic:") and os.environ.get("ANTHROPIC_API_KEY") and args.max_requests:
            call = anthropic_responder(m.split(":", 1)[1], budget)
        else:
            raise SystemExit(f"{m}: needs ANTHROPIC_API_KEY in the environment and --max-requests N")
        out += run_model(m, call, rows, results, data)
    rep = report(out)
    for key in (f"{k}_rate" for k in KEYS):
        print(f"\n{key}\nmodel,task,rate")
        for m, tasks in sorted(rep.items()):
            for t, v in sorted(tasks.items()):
                print(f"{m},{t},{v[key]:.3f}")
    (results / "reports.json").write_text(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
