import multiprocessing
import os
import pathlib
import sys

import pytest

K = "k" * 16
SRC = str(pathlib.Path(__file__).resolve().parents[3] / "packages" / "omit-guard" / "src")


@pytest.fixture
def store():
    from omit_guard.store import Store
    s = Store.open()
    yield s
    s.close()


def _job(arg):
    data_dir, kind, types = arg
    os.environ["OMIT_DATA_DIR"] = data_dir
    sys.path.insert(0, SRC)
    from omit_guard.api import policy_add, policy_remove
    (policy_add if kind == "add" else policy_remove)(session_key=K, types=frozenset(types))


def test_default_is_default_on(store):
    from omit_guard import policy
    from omit_guard.types import DEFAULT_ON
    assert policy.active_types(store, K) == DEFAULT_ON


def test_add_only_grows():
    from omit_guard.api import policy_add
    assert "ORG" in policy_add(session_key=K, types=frozenset({"ORG"}))


def test_add_empty_does_not_clear():
    from omit_guard.api import policy_add
    from omit_guard.types import DEFAULT_ON
    assert policy_add(session_key=K, types=frozenset()) == DEFAULT_ON


def test_add_unknown_type_ignored():
    from omit_guard.api import policy_add
    from omit_guard.types import DEFAULT_ON
    assert policy_add(session_key=K, types=frozenset({"BOGUS"})) == DEFAULT_ON


def test_remove_via_model_path_forbidden(store):
    from omit_guard import policy
    from omit_guard.errors import GuardError
    with pytest.raises(GuardError) as e:
        policy.remove(store, K, frozenset({"PERSON"}), caller="model")
    assert e.value.code == "GUARD_POLICY_REMOVE_FORBIDDEN"


def test_remove_human_path():
    from omit_guard.api import policy_remove
    assert "EMAIL_ADDRESS" not in policy_remove(session_key=K, types=frozenset({"EMAIL_ADDRESS"}))


def test_removed_type_stops_being_redacted():
    from omit_guard.api import policy_remove, redact_text
    policy_remove(session_key=K, types=frozenset({"EMAIL_ADDRESS"}))
    assert redact_text("a@b.co", session_key=K).text == "a@b.co"


def test_policy_update_holds_the_write_lock_while_fn_runs(store):
    from omit_guard.errors import GuardError
    from omit_guard.store import Store
    other = Store.open()
    other._busy_ms = 100

    def fn(cur):
        with pytest.raises(GuardError) as e:
            other.policy_set(K, frozenset({"ORG"}))
        assert e.value.code == "GUARD_STORE_BUSY"
        return frozenset({"PERSON"})

    try:
        assert store.policy_update(K, fn) == frozenset({"PERSON"})
    finally:
        other.close()


def test_concurrent_adds_all_land(tmp_path):
    from omit_guard.api import policy_add
    from omit_guard.types import DEFAULT_ON
    types = ("ORG", "LOCATION")
    jobs = [(str(tmp_path), "add", [t]) for t in types] * 2
    with multiprocessing.get_context("spawn").Pool(4) as p:
        p.map(_job, jobs)
    assert policy_add(session_key=K, types=frozenset()) == DEFAULT_ON | set(types)


def test_adds_racing_a_remove_cannot_resurrect(tmp_path):
    from omit_guard.api import policy_add
    jobs = [(str(tmp_path), "add", ["ORG"]), (str(tmp_path), "remove", ["EMAIL_ADDRESS"]),
            (str(tmp_path), "add", ["LOCATION"]), (str(tmp_path), "add", ["ORG"])]
    with multiprocessing.get_context("spawn").Pool(4) as p:
        p.map(_job, jobs)
    final = policy_add(session_key=K, types=frozenset())
    assert "EMAIL_ADDRESS" not in final and {"ORG", "LOCATION"} <= final


def test_model_facing_modules_never_reference_remove():
    src = pathlib.Path(SRC) / "omit_guard"
    for f in ("mcp_server.py", "proxy.py"):
        assert not (src / f).exists() or "policy_remove" not in (src / f).read_text()
