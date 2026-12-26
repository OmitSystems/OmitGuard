import pathlib

import pytest

from bench.guard_names.score import bucket_report, data_dir_checked, margin_for, span_prf, verdict


def test_span_prf_exact():
    assert span_prf([(0, 4), (10, 14)], [(0, 4), (20, 24)]) == (1, 1, 1)


def test_partial_overlap_is_not_a_hit():
    assert span_prf([(0, 10)], [(0, 5)]) == (0, 1, 1)


def test_bucket_report_leaks_are_misses():
    rows = [{"id": "a", "bucket": "lowercase", "text": "x", "spans": [[0, 4]]}]
    assert bucket_report(rows, {"a": []})["lowercase"]["leaks"] == 1


def test_fp_bucket_counts_every_pred_as_fp():
    rows = [{"id": "c", "bucket": "source_code", "text": "x", "spans": []}]
    assert bucket_report(rows, {"c": [(0, 3)]})["source_code"]["fp"] == 1


def test_precision_and_recall_values():
    rows = [{"id": "a", "bucket": "plain", "text": "x", "spans": [[0, 4], [10, 14]]}]
    r = bucket_report(rows, {"a": [(0, 4), (20, 24), (30, 34)]})["plain"]
    assert (r["p"], r["r"], r["leaks"], r["fp"]) == (1 / 3, 1 / 2, 1, 2)
    assert r["f1"] == pytest.approx(0.4)


def test_overall_excludes_fp_buckets():
    rows = [
        {"id": "a", "bucket": "plain", "text": "x", "spans": [[0, 4]]},
        {"id": "c", "bucket": "source_code", "text": "x", "spans": []},
    ]
    rep = bucket_report(rows, {"a": [(0, 4)], "c": [(0, 3)]})
    assert rep["overall"]["fp"] == 0 and rep["overall"]["f1"] == 1.0 and rep["source_code"]["fp"] == 1


def test_overall_no_email_header_excludes_that_bucket():
    rows = [
        {"id": "a", "bucket": "plain", "text": "x", "spans": [[0, 4]]},
        {"id": "h", "bucket": "email_header", "text": "x", "spans": [[0, 4]]},
    ]
    rep = bucket_report(rows, {"a": [(0, 4)], "h": [(0, 4), (9, 12)]})
    assert rep["overall"]["fp"] == 1 and rep["overall_no_email_header"]["fp"] == 0


def test_overlap_leak_ignores_boundary_mismatch():
    rows = [{"id": "a", "bucket": "signature", "text": "x", "spans": [[5, 15], [30, 40]]}]
    r = bucket_report(rows, {"a": [(4, 15)]})["signature"]
    assert (r["leaks"], r["leaks_overlap"]) == (2, 1)


def test_margin_for():
    assert margin_for(613.1, 56.5) == pytest.approx(0.278, abs=1e-3)
    assert margin_for(100, 90) == 0.05


def test_verdict_boundary_gain_equals_margin_swaps():
    assert verdict({"overall": {"f1": 0.5}}, {"overall": {"f1": 0.75}}, margin_f1=0.25) == "swap"


def test_verdict_keeps_md_when_margin_small():
    assert verdict({"overall": {"f1": 0.80}}, {"overall": {"f1": 0.83}}, margin_f1=0.05) == "keep_md"


def test_verdict_swaps_only_with_margin_and_fp_not_worse():
    md = {"overall": {"f1": 0.70}, "source_code": {"fp": 10}}
    g = {"overall": {"f1": 0.82}, "source_code": {"fp": 8}}
    assert verdict(md, g, margin_f1=0.05) == "swap"
    g["source_code"]["fp"] = 40
    assert verdict(md, g, margin_f1=0.05) == "keep_md"


def test_verdict_config_text_fp_also_blocks():
    md = {"overall": {"f1": 0.70}, "config_text": {"fp": 1}}
    g = {"overall": {"f1": 0.90}, "config_text": {"fp": 5}}
    assert verdict(md, g, margin_f1=0.05) == "keep_md"


def test_data_path_must_be_outside_repo(monkeypatch):
    monkeypatch.setenv("GUARD_NAMES_DATA", str(pathlib.Path.cwd() / "x"))
    with pytest.raises(SystemExit):
        data_dir_checked()


def test_data_path_required(monkeypatch):
    monkeypatch.delenv("GUARD_NAMES_DATA", raising=False)
    with pytest.raises(SystemExit):
        data_dir_checked()
