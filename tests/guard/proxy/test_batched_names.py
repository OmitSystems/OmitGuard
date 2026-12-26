import re

import pytest

PEOPLE = ["John Smith", "Priya Sharma", "Maria Garcia", "David Miller", "Anna Kowalski", "James O'Brien",
          "Wei Zhang", "Fatima Khan"]
FRAMES = ["{0}", "{0} approved the budget.", "The budget was approved by {0}", "Thanks,\n{0}",
          "Best regards,\n\n{0}\n", "{0}\n", "\n{0}", "Forwarded to {0}", "owner: {0}", "report.txt",
          "", "Call {0} today", "Meeting notes", "Signed,\n{0}", "a@b.example", "{0},"]


@pytest.fixture(scope="module")
def nlp():
    spacy = pytest.importorskip("spacy")
    try:
        return spacy.load("en_core_web_md")
    except OSError:
        pytest.skip("en_core_web_md is not installed")


@pytest.fixture
def real_names(tmp_path, monkeypatch, nlp):
    from omit_guard import names

    (tmp_path / "names.json").write_text('{"enabled": true}')
    monkeypatch.setattr(names, "names_state", lambda: "on")
    monkeypatch.setattr(names, "_load", lambda: nlp)


def strings_64():
    return [FRAMES[i % len(FRAMES)].format(PEOPLE[(i // 3) % len(PEOPLE)]) for i in range(64)]


CASES = {
    "list64": strings_64(),
    "starts": [f"{p} approved it" for p in PEOPLE],
    "ends": [f"approved by {p}" for p in PEOPLE],
    "alone": list(PEOPLE),
    "bash": ["Thanks,\nJohn Smith", ""],
    "bash_newline": ["Thanks,\nPriya Sharma\n", ""],
}


def _plain(text):
    return re.sub(r"_\d+>", ">", text)


def leaks(strings, redacted):
    return sum(w in out for s, out in zip(strings, redacted) for p in PEOPLE for w in p.split() if w in s)


@pytest.mark.parametrize("case", CASES)
def test_batched_redaction_leaks_no_more_than_one_by_one(real_names, case):
    from omit_guard import api, proxy

    strings = CASES[case]
    batched = proxy._redact_all(strings, "0" * 16)
    alone = [api.redact_text(s, session_key="0" * 16).text for s in strings]
    assert leaks(strings, batched) <= leaks(strings, alone)
    assert [_plain(s) for s in batched] == [_plain(s) for s in alone]


@pytest.mark.parametrize("strings", [
    ["-----BEGIN PRIVATE KEY-----\nabc", "def\n-----END PRIVATE KEY-----"],
    ["ssn", "x"],
])
def test_a_span_across_two_strings_withholds(monkeypatch, strings):
    from omit_guard import api, proxy
    from omit_guard.errors import GuardError
    from omit_guard.types import RedactResult

    if strings[0] == "ssn":
        monkeypatch.setattr(api, "redact_text",
                            lambda text, **k: RedactResult(text[:2] + "<NATIONAL_ID_1>" + text[-1:], {}))
    with pytest.raises(GuardError):
        proxy._redact_all(strings, "0" * 16)
