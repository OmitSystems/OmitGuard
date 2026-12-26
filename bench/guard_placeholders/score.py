import os
import pathlib
import re
from collections import defaultdict
from typing import Iterable

REPO = pathlib.Path(__file__).resolve().parents[2]
TOKEN = re.compile(r"<[A-Z][A-Z_]*_\d+>")
KEYS = ("kept", "altered", "dropped", "invented")


def placeholders(text: str) -> list[str]:
    return TOKEN.findall(text)


def _near_miss(token: str):
    name, num = token[1:-1].rsplit("_", 1)
    body = r"[_\s-]*".join(re.escape(p) for p in name.split("_"))
    return re.compile(rf"(?<![A-Za-z0-9])[<\[{{(]?\s*{body}[_\s-]*{num}(?!\d)\s*[>\]}})]?", re.IGNORECASE)


def survival(expected: list[str], reply: str) -> dict[str, int]:
    out = dict.fromkeys(KEYS, 0)
    for tok in expected:
        if tok in reply:
            out["kept"] += 1
        elif _near_miss(tok).search(reply):
            out["altered"] += 1
        else:
            out["dropped"] += 1
    out["invented"] = len(set(placeholders(reply)) - set(expected))
    return out


def report(rows: Iterable[dict]) -> dict[str, dict[str, dict[str, float]]]:
    acc = defaultdict(lambda: defaultdict(lambda: dict.fromkeys(KEYS + ("n",), 0)))
    for row in rows:
        cell = acc[row["model"]][row["task"]]
        for k, v in survival(row["expected"], row["reply"]).items():
            cell[k] += v
        cell["n"] += len(row["expected"])
    return {
        m: {t: {f"{k}_rate": (c[k] / c["n"] if c["n"] else 0.0) for k in KEYS} for t, c in tasks.items()}
        for m, tasks in acc.items()
    }


def data_dir_checked() -> pathlib.Path:
    raw = os.environ.get("GUARD_PLACEHOLDERS_DATA")
    if not raw:
        raise SystemExit("GUARD_PLACEHOLDERS_DATA is not set")
    path = pathlib.Path(raw).resolve()
    inside = [REPO, pathlib.Path.cwd().resolve()]
    if any(path.is_relative_to(b) for b in inside) or ".claude" in path.parts and "worktrees" in path.parts:
        raise SystemExit("GUARD_PLACEHOLDERS_DATA must be outside the repo and any worktree")
    path.mkdir(parents=True, exist_ok=True)
    return path
