import argparse
import json
import os
import random
import time
from collections import defaultdict

import torch
from tqdm import tqdm

from bench.guard_names.score import bucket_report, data_dir_checked, margin_for, verdict

GLINER_ID = "urchade/gliner_small-v2.1"
BATCH = 16


def load_rows(data, sample):
    rows = [json.loads(line) for name in ("names_labelled.jsonl", "fp_code_config.jsonl") for line in open(data / name, encoding="utf-8")]
    if not sample:
        return rows
    by = defaultdict(list)
    for r in rows:
        by[r["bucket"]].append(r)
    rng, per = random.Random(1), max(1, sample // len(by))
    return [r for b in sorted(by) for r in rng.sample(by[b], min(per, len(by[b])))]


def md_detector(data):
    os.environ["OMIT_DATA_DIR"] = str(data / "guard_home")
    from omit_guard import names

    names.set_enabled(True)
    if names.names_state() == "missing":
        names.install_local(next((data / "wheel").glob("en_core_web_md-*.whl")))
    detector = names.NamesDetector()
    person = frozenset({"PERSON"})
    return lambda texts: [[(d.start, d.end) for d in detector.detect(t, person)] for t in texts]


def gliner_detector(data):
    from gliner import GLiNER

    model = GLiNER.from_pretrained(GLINER_ID)
    if torch.cuda.is_available():
        torch.cuda.set_per_process_memory_fraction(0.5)
        model.to("cuda")

    def predict(texts):
        out = model.batch_predict_entities(texts, ["person"], threshold=0.5)
        return [[(e["start"], e["end"]) for e in ents] for ents in out]

    def run(texts):
        try:
            return predict(texts)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            model.to("cpu")
            return predict(texts)

    return run


def detect_all(name, make, rows, results):
    path = results / f"{name}.jsonl"
    done = {}
    if path.exists():
        done = {j["id"]: j for j in map(json.loads, open(path, encoding="utf-8"))}
    todo = [r for r in rows if r["id"] not in done]
    if todo:
        run = make()
        with open(path, "a", encoding="utf-8", newline="\n") as f, tqdm(total=len(todo), desc=name) as bar:
            for i in range(0, len(todo), BATCH):
                batch = todo[i:i + BATCH]
                t0 = time.perf_counter()
                preds = run([r["text"] for r in batch])
                ms = (time.perf_counter() - t0) * 1000 / len(batch)
                for r, p in zip(batch, preds):
                    rec = {"id": r["id"], "spans": [list(s) for s in p], "ms": ms}
                    done[r["id"]] = rec
                    f.write(json.dumps(rec) + "\n")
                f.flush()
                bar.update(len(batch))
    return {r["id"]: [tuple(s) for s in done[r["id"]]["spans"]] for r in rows}, sum(done[r["id"]]["ms"] for r in rows) / len(rows)


def dir_mb(path):
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1e6


def table(title, reports, key, fmt):
    buckets = sorted({b for rep in reports.values() for b in rep})
    print(f"\n{title}\nbucket," + ",".join(reports))
    for b in buckets:
        print(b + "," + ",".join(fmt.format(rep[b][key]) if b in rep else "-" for rep in reports.values()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0)
    args = ap.parse_args()
    data = data_dir_checked()
    os.environ.setdefault("HF_HOME", str(data / "hf"))
    results = data / "results"
    results.mkdir(exist_ok=True)
    rows = load_rows(data, args.sample)
    reports, latency = {}, {}
    for name, make in (("md", md_detector), ("gliner", gliner_detector)):
        preds, latency[name] = detect_all(name, lambda: make(data), rows, results)
        reports[name] = bucket_report(rows, preds)
    table("F1", reports, "f1", "{:.3f}")
    table("Exact leaks (gold spans not matched exactly)", reports, "leaks", "{:.0f}")
    table("Overlap leaks (gold spans no prediction touches)", reports, "leaks_overlap", "{:.0f}")
    table("False positives", reports, "fp", "{:.0f}")
    from omit_guard import names

    md_mb = dir_mb(names.model_dir())
    hf = data / "hf"
    g_mb = sum({f.name: f.stat().st_size for f in hf.rglob("*") if f.is_file() and f.parent.name == "blobs"}.values()) / 1e6 if hf.exists() else 0.0
    print(f"\nsizes decimal MB: md {md_mb:.1f}, gliner {g_mb:.1f}; ms per doc: {latency}")
    margin = margin_for(g_mb, md_mb)
    print("margin", margin, "verdict", verdict(reports["md"], reports["gliner"], margin_f1=margin))
    (results / "reports.json").write_text(json.dumps({"reports": reports, "latency_ms": latency, "md_mb": md_mb, "gliner_mb": g_mb, "rows": len(rows)}, indent=1))


if __name__ == "__main__":
    main()
