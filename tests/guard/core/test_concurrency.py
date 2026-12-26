import collections
import multiprocessing
import os
import pathlib
import sys

SRC = str(pathlib.Path(__file__).resolve().parents[3] / "packages" / "omit-guard" / "src")


def _worker(arg):
    data_dir, value = arg
    os.environ["OMIT_DATA_DIR"] = data_dir
    sys.path.insert(0, SRC)
    from omit_guard.api import redact_text
    return redact_text(value, session_key="c" * 16).text


def test_parallel_processes_share_one_numbering(tmp_path):
    vals = [f"user{i % 7}@ex.com" for i in range(40)]
    with multiprocessing.get_context("spawn").Pool(6) as p:
        out = p.map(_worker, [(str(tmp_path), v) for v in vals])
    by_value = collections.defaultdict(set)
    for v, tok in zip(vals, out):
        by_value[v].add(tok)
    assert all(len(t) == 1 for t in by_value.values())
    assert len({next(iter(t)) for t in by_value.values()}) == 7
