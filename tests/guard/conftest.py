import json
import pathlib
import sys

import pytest

_SRC = str(pathlib.Path(__file__).resolve().parents[2] / "packages" / "omit-guard" / "src")


@pytest.fixture(scope="session", autouse=True)
def _worktree_src_first():
    if sys.path[0] != _SRC:
        sys.path.insert(0, _SRC)
    for m in [m for m in sys.modules if m == "omit_guard" or m.startswith("omit_guard.")]:
        del sys.modules[m]


def _reset_names():
    try:
        from omit_guard import names
    except ImportError:
        return
    names._reset_cache()


@pytest.fixture(autouse=True)
def guard_env(tmp_path, monkeypatch, _worktree_src_first):
    monkeypatch.setenv("OMIT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("OMIT_GUARD_SESSION", raising=False)
    for var in ("OMIT_GUARD_AGENT", "CLAUDECODE", "OMIT_GUARD_HOST"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "names.json").write_text(json.dumps({"enabled": False}))
    _reset_names()
    from omit_guard import api
    api.set_redactor(None)
    yield
    api.set_redactor(None)


@pytest.fixture
def names_missing(tmp_path):
    (tmp_path / "names.json").write_text(json.dumps({"enabled": True}))
    _reset_names()


@pytest.fixture
def fake_names(tmp_path, monkeypatch):
    from omit_guard import names
    from omit_guard.types import Detection

    class FakeNamesDetector:
        def detect(self, text, types):
            out = []
            for word, kind in (("John Smith", "PERSON"), ("Acme", "ORG"), ("Paris", "LOCATION")):
                i = text.find(word)
                if i >= 0 and kind in types:
                    out.append(Detection(i, i + len(word), kind, 0.9))
            return out

    (tmp_path / "names.json").write_text(json.dumps({"enabled": True}))
    monkeypatch.setattr(names, "names_state", lambda: "on")
    monkeypatch.setattr(names, "NamesDetector", FakeNamesDetector)
    _reset_names()
