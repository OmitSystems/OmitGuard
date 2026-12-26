import pytest


def test_types_come_from_entity_types():
    from omit_guard import placeholders as p
    from omit_guard.types import ENTITY_TYPES
    for t in ENTITY_TYPES:
        assert p.find_exact(f"<{t}_3>") == [f"<{t}_3>"]


def test_find_exact_basics():
    from omit_guard.placeholders import find_exact
    assert find_exact("a <PERSON_1> b <EMAIL_ADDRESS_12>") == ["<PERSON_1>", "<EMAIL_ADDRESS_12>"]
    assert find_exact('{"to": "<PERSON_1>"}') == ["<PERSON_1>"]
    assert find_exact("**<PERSON_2>**") == ["<PERSON_2>"]
    for s in ("<PERSON_X>", "<FOO_1>", "<person_1>", "<PERSON_>", "PERSON_1", "<LITERAL:PERSON_1>"):
        assert find_exact(s) == []


@pytest.mark.parametrize("text,expected", [
    ("<person_1>", ["<person_1>"]),
    ("<Person_1>", ["<Person_1>"]),
    ("< PERSON_1 >", ["< PERSON_1 >"]),
    ("<PERSON_1 >", ["<PERSON_1 >"]),
    ("hi PERSON_1 there", ["PERSON_1"]),
    ("hi **PERSON_1**", ["PERSON_1"]),
    ("<PERSON_1 and", ["<PERSON_1"]),
    ("and PERSON_1> ok", ["PERSON_1>"]),
    ("mail EMAIL_ADDRESS_2.", ["EMAIL_ADDRESS_2"]),
    ("SECRET_1", ["SECRET_1"]),
    ("a PERSON_1 b PERSON_1", ["PERSON_1"]),
])
def test_malformed_positive(text, expected):
    from omit_guard.placeholders import find_malformed
    assert find_malformed(text) == expected


@pytest.mark.parametrize("text", [
    "", "plain words", "MAX_RETRIES = 3", "SECRET_KEY", "PERSON_X", "EMAIL_ADDRESS_1x",
    "SUPERSON_1", "PERSON_1abc", "person_1", "Person_1", "https://x.com/PERSON_1",
    "obj.PERSON_1", "file-PERSON_1", "<PERSON_1>", "x<EMAIL_ADDRESS_2>y",
    '{"a": "<PERSON_1>", "b": 1}', "```\nMAX_PERSON_1\n```", "ORG_NAME", "IP_ADDRESS_",
    "<LITERAL:PERSON_9>",
])
def test_malformed_negative(text):
    from omit_guard.placeholders import find_malformed
    assert find_malformed(text) == []


def test_check_text():
    from omit_guard.placeholders import check_text
    c = check_text("<PERSON_1> and <person_2>")
    assert c.exact and c.malformed == ["<person_2>"]
    c = check_text("nothing")
    assert not c.exact and c.malformed == []
    c = check_text("PERSON_1")
    assert not c.exact and c.malformed == ["PERSON_1"]


def test_bare_year_or_id_suffix_is_not_flagged():
    from omit_guard.placeholders import find_malformed
    for text in ("report PHONE_NUMBER_2024", "ORG_2024 summary", "NATIONAL_ID_1234"):
        assert find_malformed(text) == []
    assert find_malformed("call PERSON_12") == ["PERSON_12"]


def test_json_envelope_gets_note_as_a_new_key_once(tmp_path, monkeypatch):
    import json
    monkeypatch.setenv("OMIT_DATA_DIR", str(tmp_path))
    from omit_guard.placeholders import annotate_result
    raw = json.dumps({"output": "From: <EMAIL_ADDRESS_1>", "exit": 0})
    first = json.loads(annotate_result(raw, "k1", json_envelope=True))
    assert first["output"] == "From: <EMAIL_ADDRESS_1>" and first["exit"] == 0
    assert "omit_guard_note" in first
    assert annotate_result(raw, "k1", json_envelope=True) == raw
    assert annotate_result(raw, "k2") == raw
    assert annotate_result(json.dumps(["<EMAIL_ADDRESS_1>"]), "k3", json_envelope=True) == json.dumps(["<EMAIL_ADDRESS_1>"])
