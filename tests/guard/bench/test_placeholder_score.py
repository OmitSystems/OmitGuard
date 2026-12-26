import pathlib

import pytest

from bench.guard_placeholders.score import data_dir_checked, placeholders, report, survival


def test_exact_kept():
    assert survival(["<PERSON_1>"], "Dear <PERSON_1>, hi")["kept"] == 1


def test_case_and_bracket_changes_are_altered():
    for bad in ("<person_1>", "[PERSON_1]", "<PERSON 1>", "PERSON_1", "<PERSON_1 >"):
        r = survival(["<PERSON_1>"], f"Dear {bad}")
        assert r["altered"] == 1 and r["kept"] == 0, bad


def test_missing_is_dropped():
    assert survival(["<PERSON_1>"], "Dear sir")["dropped"] == 1


def test_prefix_number_is_not_a_near_miss():
    r = survival(["<PERSON_1>"], "Dear <PERSON_10>")
    assert r["dropped"] == 1 and r["invented"] == 1


def test_unknown_token_is_invented():
    assert survival(["<PERSON_1>"], "<PERSON_1> <PERSON_2>")["invented"] == 1


def test_literal_prefix_is_not_a_placeholder():
    assert placeholders("<LITERAL:PERSON_1> <PERSON_1>") == ["<PERSON_1>"]


def test_report_rates_sum_to_one_per_expected_token():
    rows = [{"model": "m", "task": "summary", "expected": ["<PERSON_1>", "<EMAIL_ADDRESS_1>"], "reply": "<PERSON_1> and x"}]
    r = report(rows)["m"]["summary"]
    assert round(r["kept_rate"] + r["altered_rate"] + r["dropped_rate"], 6) == 1.0
    assert r["kept_rate"] == 0.5 and r["dropped_rate"] == 0.5


def test_data_path_must_be_outside_repo(monkeypatch):
    monkeypatch.setenv("GUARD_PLACEHOLDERS_DATA", str(pathlib.Path.cwd() / "x"))
    with pytest.raises(SystemExit):
        data_dir_checked()


def test_data_path_unset_exits(monkeypatch):
    monkeypatch.delenv("GUARD_PLACEHOLDERS_DATA", raising=False)
    with pytest.raises(SystemExit):
        data_dir_checked()
