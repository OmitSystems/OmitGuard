import pytest

def test_entity_types_and_defaults():
    from omit_guard.types import ENTITY_TYPES, DEFAULT_ON, NEVER_STORED
    assert len(ENTITY_TYPES) == 11 and ENTITY_TYPES[0] == "PERSON"
    assert DEFAULT_ON == frozenset(ENTITY_TYPES) - {"ORG", "LOCATION"}
    assert NEVER_STORED == frozenset({"SECRET"})

def test_error_is_fixed_code():
    from omit_guard.errors import GuardError, CODES
    assert len(CODES) == 11 and "GUARD_STORE_BUSY" in CODES
    assert {"GUARD_TIMEOUT", "GUARD_BAD_ARGUMENT"} <= set(CODES)
    e = GuardError("GUARD_OVERSIZE")
    assert str(e) == "GUARD_OVERSIZE" and e.code == "GUARD_OVERSIZE"

def test_unknown_code_rejected():
    import pytest
    from omit_guard.errors import GuardError
    with pytest.raises(ValueError):
        GuardError("boom")

def test_session_key_env_wins(monkeypatch):
    from omit_guard.api import resolve_session_key
    monkeypatch.setenv("OMIT_GUARD_SESSION", "abc")
    assert len(resolve_session_key("C:/x", None)) == 16

def test_session_key_cwd_is_case_insensitive_and_stable():
    from omit_guard.api import resolve_session_key
    a = resolve_session_key("C:/Work/Proj", "h1")
    assert a == resolve_session_key("c:/work/proj", "h2") and len(a) == 16

def test_session_key_never_uses_host_name(monkeypatch):
    from omit_guard.api import resolve_session_key
    monkeypatch.setenv("OMIT_GUARD_HOST", "claude-desktop")
    assert resolve_session_key(None, "claude-desktop") == resolve_session_key(None, None)
    assert resolve_session_key(None, None) == resolve_session_key(None, "default")

def test_data_dir_env(tmp_path):
    from omit_guard.api import data_dir
    assert data_dir() == tmp_path

def test_data_dir_never_roaming_or_onedrive(monkeypatch, tmp_path):
    from omit_guard.api import data_dir
    monkeypatch.delenv("OMIT_DATA_DIR")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    monkeypatch.setenv("HOME", str(tmp_path))
    p = str(data_dir()).replace("\\", "/")
    assert "Roaming" not in p and "OneDrive" not in p

def test_fixed_strings_verbatim():
    from omit_guard import errors
    assert errors.HOOK_FAILED_TEXT == "[omit-guard: redaction failed, content withheld]"
    assert errors.NON_TEXT_NOTE == "[non-text content withheld]"
    assert errors.DENY_REASON == "Use guard_fetch for this source"
    assert errors.BLOCKED_REQUEST_TEXT == "server request blocked by omit-guard"

def test_redactor_seam_is_used_and_resettable():
    from omit_guard import api
    from omit_guard.types import RedactResult
    api.set_redactor(lambda t, *, session_key, types: RedactResult("X", {}))
    assert api.redact_text("a", session_key="k" * 16).text == "X"
    api.set_redactor(None)

def test_guard_env_fixture_defaults(tmp_path):
    import json
    assert json.loads((tmp_path / "names.json").read_text()) == {"enabled": False}

def test_no_forbidden_imports(tmp_path):
    import os, subprocess, sys, pathlib
    src = str(pathlib.Path("packages/omit-guard/src").resolve())
    code = ("import sys, omit_guard.api; "
            "bad = [m for m in sys.modules if m.split('.')[0] in {'presidio_analyzer', 'omit'}]; "
            "sys.exit(1 if bad else 0)")
    assert subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": src, "OMIT_DATA_DIR": str(tmp_path)}).returncode == 0

@pytest.mark.slow
def test_names_state_on_with_real_spacy_importable(guard_env):
    # run: GUARD_TEST_NAMES_WHEEL=<en_core_web_md-3.8.0 wheel> python -m pytest -m slow (needs spacy)
    import os
    import pathlib
    wheel = os.environ.get("GUARD_TEST_NAMES_WHEEL")
    if not wheel:
        pytest.skip("GUARD_TEST_NAMES_WHEEL not set")
    import spacy  # noqa: F401
    from omit_guard import names
    from omit_guard.api import redact_text
    names.set_enabled(True)
    names.install_local(pathlib.Path(wheel))
    assert names.names_state() == "on"
    out = redact_text("Hi, this is Maria Gonzalez, mail maria.g@example.com", session_key="k" * 16).text
    assert "<PERSON_1>" in out and "<EMAIL_ADDRESS_1>" in out
    assert "Maria" not in out and "maria.g@example.com" not in out
