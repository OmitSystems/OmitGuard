import pytest

K = "u" * 16
EMAIL = "jane.roe@example.com"
CARD = "4111 1111 1111 1111"
SECRET = "AKIAIOSFODNN7EXAMPLE"
TEXT = f"mail {EMAIL} card {CARD} key {SECRET}"


def _clean(out):
    assert EMAIL not in out and "4111" not in out and SECRET not in out


@pytest.mark.parametrize("types", [frozenset(), frozenset({"PERSON"})])
def test_session_redact_types_cannot_narrow(types):
    from omit_guard import session
    from omit_guard.store import Store
    s = Store.open()
    try:
        _clean(session.redact(TEXT, session_key=K, types=types, store=s).text)
    finally:
        s.close()


@pytest.mark.parametrize("types", [[], ["PERSON"]])
def test_mcp_redact_and_fetch_cannot_narrow(types, tmp_path_factory):
    from omit_guard import mcp_server
    f = tmp_path_factory.mktemp("src") / "a.txt"
    f.write_text(TEXT)
    err, out = mcp_server.handle_call("guard_redact", {"text": TEXT, "types": types}, session_key=K)
    assert not err
    _clean(out["text"])
    err, out = mcp_server.handle_call("guard_fetch", {"source": str(f), "types": types}, session_key=K)
    assert not err
    _clean(out["text"])


def test_types_still_add_to_policy(fake_names):
    from omit_guard.api import redact_text
    out = redact_text("Acme sells", session_key=K, types=frozenset({"ORG"})).text
    assert "Acme" not in out


def test_secret_stays_on_even_if_removal_is_attempted():
    import pytest
    from omit_guard import api
    from omit_guard.errors import GuardError
    with pytest.raises(GuardError):
        api.policy_remove(session_key=K, types=frozenset({"SECRET"}))
    assert SECRET not in api.redact_text(TEXT, session_key=K, types=frozenset()).text


def test_policy_row_survives_active_use():
    from omit_guard import api
    from omit_guard.store import Store
    api.policy_add(session_key=K, types=frozenset({"ORG"}))
    s = Store.open()
    s._age_rows(days=6)
    s.close()
    api.redact_text("hello", session_key=K)
    s = Store.open()
    s._age_rows(days=6)
    s.close()
    s = Store.open()
    try:
        assert "ORG" in s.policy_get(K)
    finally:
        s.close()

