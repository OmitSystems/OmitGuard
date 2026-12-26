import os
import pathlib
from collections import defaultdict
from typing import Iterable, Literal, Mapping

FP_BUCKETS = ("source_code", "config_text", "markdown_docs")
REPO = pathlib.Path(__file__).resolve().parents[2]


def span_prf(gold, pred):
    g, p = set(map(tuple, gold)), set(map(tuple, pred))
    tp = len(g & p)
    return tp, len(p) - tp, len(g) - tp


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return p, r, 2 * p * r / (p + r) if p + r else 0.0


def _overlaps(g, preds):
    return any(p[0] < g[1] and g[0] < p[1] for p in preds)


def bucket_report(rows: Iterable[dict], preds: Mapping[str, list]) -> dict:
    c = defaultdict(lambda: [0, 0, 0, 0])
    for row in rows:
        pred = preds.get(row["id"], [])
        tp, fp, fn = span_prf(row["spans"], pred)
        miss = sum(not _overlaps(g, pred) for g in row["spans"])
        b = row["bucket"]
        keys = [b] if b in FP_BUCKETS else [b, "overall"] + ([] if b == "email_header" else ["overall_no_email_header"])
        for key in keys:
            c[key][0] += tp
            c[key][1] += fp
            c[key][2] += fn
            c[key][3] += miss
    out = {}
    for key, (tp, fp, fn, miss) in c.items():
        p, r, f1 = _prf(tp, fp, fn)
        out[key] = {"p": p, "r": r, "f1": f1, "leaks": fn, "leaks_overlap": miss, "fp": fp}
    return out


def verdict(md: dict, gliner: dict, *, margin_f1: float) -> Literal["keep_md", "swap"]:
    gain = gliner["overall"]["f1"] - md["overall"]["f1"]
    worse = any(gliner.get(b, {}).get("fp", 0) > md.get(b, {}).get("fp", 0) for b in ("source_code", "config_text"))
    return "swap" if gain >= margin_f1 and not worse else "keep_md"


def margin_for(gliner_mb: float, md_mb: float) -> float:
    return max(0.05, 0.05 * max(0.0, gliner_mb - md_mb) / 100)


def data_dir_checked() -> pathlib.Path:
    raw = os.environ.get("GUARD_NAMES_DATA")
    if not raw:
        raise SystemExit("GUARD_NAMES_DATA is not set")
    path = pathlib.Path(raw).resolve()
    inside = [REPO, pathlib.Path.cwd().resolve()]
    if any(path.is_relative_to(b) for b in inside) or ".claude" in path.parts and "worktrees" in path.parts:
        raise SystemExit("GUARD_NAMES_DATA must be outside the repo and any worktree")
    path.mkdir(parents=True, exist_ok=True)
    return path
