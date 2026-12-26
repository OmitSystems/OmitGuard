import hashlib
import json
import os
import shutil
import ssl
import sys
import types as pytypes
import urllib.request
import zipfile

import pytest

pytestmark = pytest.mark.usefixtures("names_missing")


@pytest.fixture(autouse=True)
def _guard_imports(guard_env):
    from omit_guard import names, api, gate
    from omit_guard.errors import GuardError
    globals().update(
        names=names, status=api.status, gate=gate, GuardError=GuardError,
        names_state=names.names_state, set_enabled=names.set_enabled, install=names.install,
        install_local=names.install_local, model_dir=names.model_dir, NamesDetector=names.NamesDetector,
        MODEL_URL=names.MODEL_URL, MODEL_SIZE_BYTES=names.MODEL_SIZE_BYTES,
    )


def sha256(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_wheel(tmp_path, version=None, bad=False):
    version = version or names.MODEL_VERSION
    w = tmp_path / "wheel" / "m.whl"
    w.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(w, "w") as z:
        z.writestr("en_core_web_md/meta.json", "{not json" if bad else json.dumps({"version": version}))
        z.writestr("en_core_web_md/__init__.py", "")
        z.writestr(f"en_core_web_md/en_core_web_md-{version}/config.cfg", "")
    return w


def fake_spacy(monkeypatch, ents=()):
    def load(path):
        assert os.path.isfile(os.path.join(path, "config.cfg"))

        def nlp(text):
            return pytypes.SimpleNamespace(
                ents=[pytypes.SimpleNamespace(start_char=a, end_char=b, label_=c) for a, b, c in ents]
            )
        nlp.pipe = lambda texts: map(nlp, texts)
        return nlp
    monkeypatch.setitem(sys.modules, "spacy", pytypes.SimpleNamespace(load=load))


def installed(tmp_path, monkeypatch, ents=()):
    fake_spacy(monkeypatch, ents)
    w = make_wheel(tmp_path)
    monkeypatch.setattr(names, "MODEL_SHA256", sha256(w))
    install(consent=lambda u, s: True, from_wheel=w)


def test_default_state_without_model_is_missing():
    assert names_state() == "missing"


def test_disabled_state_is_off():
    set_enabled(False)
    assert names_state() == "off"


def test_install_from_wheel_then_on(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch)
    assert names_state() == "on" and model_dir().is_dir()


def test_from_wheel_hash_mismatch_leaves_missing(tmp_path):
    w = make_wheel(tmp_path)
    with pytest.raises(GuardError):
        install(consent=lambda u, s: True, from_wheel=w)
    assert names_state() == "missing" and not model_dir().exists() and not list(model_dir().parent.glob("*.tmp*"))


def test_consent_declined_changes_nothing():
    called = []
    install(consent=lambda u, s: False, opener=lambda *a, **k: called.append(1))
    assert called == [] and names_state() == "missing"


def test_consent_shows_url_and_size_before_download():
    seen = []
    install(consent=lambda u, s: seen.append((u, s)) or False)
    assert seen == [(MODEL_URL, MODEL_SIZE_BYTES)] and MODEL_URL.startswith("https://github.com/")


def test_partial_download_leaves_missing():
    class Cut:
        def read(self, n=-1):
            raise OSError("connection reset")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with pytest.raises(GuardError):
        install(consent=lambda u, s: True, opener=lambda *a, **k: Cut())
    assert names_state() == "missing" and not model_dir().exists() and not list(model_dir().parent.glob("*.tmp*"))


def test_tls_error_has_own_code():
    def opener(*a, **k):
        raise ssl.SSLCertVerificationError("raw")

    with pytest.raises(GuardError) as e:
        install(consent=lambda u, s: True, opener=opener)
    assert e.value.code == "GUARD_TLS_ERROR"


def test_unpack_is_atomic_no_half_directory(tmp_path, monkeypatch):
    w = make_wheel(tmp_path)
    monkeypatch.setattr(names, "MODEL_SHA256", sha256(w))
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(GuardError):
        install(consent=lambda u, s: True, from_wheel=w)
    assert not model_dir().exists() and not list(model_dir().parent.glob("*.tmp*"))


def test_zip_slip_member_is_rejected(tmp_path, monkeypatch):
    w = tmp_path / "evil.whl"
    with zipfile.ZipFile(w, "w") as z:
        z.writestr("../escape.txt", "x")
    monkeypatch.setattr(names, "MODEL_SHA256", sha256(w))
    with pytest.raises(GuardError):
        install(consent=lambda u, s: True, from_wheel=w)
    assert not (model_dir().parent / "escape.txt").exists() and not model_dir().exists()


def test_corrupt_or_wrong_version_is_missing(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch)
    (model_dir() / "en_core_web_md" / "meta.json").write_text("{not json")
    assert names_state() == "missing"
    (model_dir() / "en_core_web_md" / "meta.json").write_text(json.dumps({"version": "0.0.1"}))
    assert names_state() == "missing"


def test_deleted_model_is_missing_after_install(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch)
    shutil.rmtree(model_dir())
    assert names_state() == "missing"


def test_detector_missing_raises_fixed_code_no_text():
    with pytest.raises(GuardError) as e:
        NamesDetector().detect("John Smith", frozenset({"PERSON"}))
    assert e.value.code == "GUARD_NAMES_MODEL_MISSING" and "John" not in str(e.value)


def test_label_mapping_and_type_filter(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch, [(0, 10, "PERSON"), (14, 19, "ORG"), (23, 28, "GPE"), (30, 33, "DATE")])
    d = NamesDetector().detect("John Smith at Acme in Paris on 3rd", frozenset({"PERSON", "LOCATION"}))
    assert [(x.start, x.end, x.entity_type, x.score) for x in d] == [(0, 10, "PERSON", 0.7), (23, 28, "LOCATION", 0.7)]


def test_person_span_is_clipped_at_newline(tmp_path, monkeypatch):
    t = "Regards,\nPriya Raman\nSenior Engineer"
    installed(tmp_path, monkeypatch, [(9, 28, "PERSON")])
    d = NamesDetector().detect(t, frozenset({"PERSON"}))
    assert [t[x.start:x.end] for x in d] == ["Priya Raman"]


def test_person_span_starting_at_newline_is_trimmed(tmp_path, monkeypatch):
    t = "Hi\n Priya Raman"
    installed(tmp_path, monkeypatch, [(2, 15, "PERSON")])
    d = NamesDetector().detect(t, frozenset({"PERSON"}))
    assert [t[x.start:x.end] for x in d] == ["Priya Raman"]


def test_person_span_that_is_only_whitespace_is_dropped(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch, [(2, 5, "PERSON")])
    assert NamesDetector().detect("Hi\n  \nx", frozenset({"PERSON"})) == []


def test_single_line_person_span_unchanged(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch, [(0, 10, "PERSON")])
    d = NamesDetector().detect("John Smith", frozenset({"PERSON"}))
    assert [(x.start, x.end) for x in d] == [(0, 10)]


@pytest.mark.slow
def test_real_spacy_person_does_not_swallow_next_line(guard_env):
    wheel = os.environ.get("GUARD_TEST_NAMES_WHEEL")
    if not wheel:
        pytest.skip("GUARD_TEST_NAMES_WHEEL not set")
    import spacy  # noqa: F401
    from omit_guard.api import redact_text
    set_enabled(True)
    install_local(__import__("pathlib").Path(wheel))
    out = redact_text("Regards,\nPriya Raman\nSenior Engineer", session_key="k" * 16).text
    assert out == "Regards,\n<PERSON_1>\nSenior Engineer"


def test_no_download_from_detect_or_status(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("network"))
    status(session_key="k" * 16)
    with pytest.raises(GuardError):
        NamesDetector().detect("x", frozenset({"PERSON"}))


def test_status_reports_state_and_limits():
    s = status(session_key="k" * 16)
    assert s.names == "missing" and any("Postal addresses are not detected" in x for x in s.limits)
    assert s.tier_fell_back is False


def test_status_on_is_core_plus_names(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch)
    s = status(session_key="k" * 16)
    assert s.names == "on" and s.tier == "core+names" and "PERSON" in s.types


def test_status_gate_follows_the_gate_table(monkeypatch):
    monkeypatch.setenv("OMIT_GUARD_HOST", "claude-code")
    assert status(session_key="k" * 16).gate == gate.gate_for("claude-code")


FILES = {"hermes": "hermes", "claude-code": "claude-code",
         "copilot-cli": "copilot-cli", "antigravity": "antigravity", "codex": "codex"}


def test_every_gate_row_equals_its_verification_file_verdict():
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[3]
    for host, row in gate.GATE.items():
        f = root / "docs" / "verification" / f"{FILES.get(host, host)}.md"
        text = f.read_text(encoding="utf-8") if f.exists() else ""
        for key in ("mcp", "builtin"):
            m = re.search(rf"^Gate {key}: (Strong|Advisory|Unverified)\s*$", text, re.M)
            want = m.group(1) if m else "Unverified"
            assert row[key] == want, (host, key)


def test_gate_table_has_every_host_and_only_known_values():
    assert {"hermes", "claude-code", "claude-desktop", "cowork", "copilot-cli", "antigravity", "codex", "generic"} <= set(gate.GATE)
    assert all(v in {"Strong", "Advisory", "Unverified"} for row in gate.GATE.values() for v in row.values())
    assert gate.gate_for("no-such-host") == {"mcp": "Unverified", "builtin": "Unverified"}
    assert gate.gate_for(None) == gate.gate_for("generic")


def test_unknown_host_gets_unverified_row(monkeypatch):
    monkeypatch.setenv("OMIT_GUARD_HOST", "nope")
    assert set(status(session_key="k" * 16).gate.values()) == {"Unverified"}


def test_names_cache_is_keyed_by_model_dir(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch)
    assert names_state() == "on"
    monkeypatch.setenv("OMIT_DATA_DIR", str(tmp_path / "other"))
    assert names_state() == "missing"


def test_status_off_never_claims_person_beyond_structural():
    set_enabled(False)
    s = status(session_key="k" * 16)
    assert s.names == "off" and s.tier == "core" and "PERSON" not in s.types


def test_install_local_unpacks_and_state_on(tmp_path, monkeypatch):
    fake_spacy(monkeypatch)
    w = make_wheel(tmp_path)
    monkeypatch.setattr(names, "MODEL_SHA256", sha256(w))
    install_local(w)
    assert names_state() == "on"


def test_install_local_bad_hash_leaves_missing_no_partial_dir(tmp_path):
    with pytest.raises(GuardError) as e:
        install_local(make_wheel(tmp_path))
    assert e.value.code == "GUARD_NAMES_MODEL_MISSING"
    assert names_state() == "missing" and not model_dir().exists() and not list(model_dir().parent.glob("*.tmp*"))
    with pytest.raises(GuardError) as e:
        install_local(tmp_path / "nope.whl")
    assert e.value.code == "GUARD_NAMES_MODEL_MISSING"


def test_download_over_cap_fails_closed(monkeypatch):
    monkeypatch.setattr(names, "MODEL_SIZE_BYTES", 1 << 20)

    class Endless:
        def read(self, n=-1):
            return b"x" * (1 << 20)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with pytest.raises(GuardError):
        install(consent=lambda u, s: True, opener=lambda *a, **k: Endless())
    assert names_state() == "missing" and not model_dir().exists() and not list(model_dir().parent.glob("*.tmp*"))


def test_failed_reinstall_keeps_existing_model(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch)
    real = os.replace
    n = []

    def flaky(a, b):
        n.append(1)
        if len(n) == 2:
            raise OSError("x")
        return real(a, b)

    monkeypatch.setattr(os, "replace", flaky)
    with pytest.raises(GuardError):
        install(consent=lambda u, s: True, from_wheel=tmp_path / "wheel" / "m.whl")
    monkeypatch.setattr(os, "replace", real)
    assert names_state() == "on"


def test_org_span_never_crosses_a_line_break(tmp_path, monkeypatch):
    t = "Best,\nVic\nOmit Systems"
    installed(tmp_path, monkeypatch, [(6, 22, "ORG")])
    d = NamesDetector().detect(t, frozenset({"ORG"}))
    assert all("\n" not in t[x.start:x.end] for x in d)


def test_blank_line_survives_a_merged_person_span(tmp_path, monkeypatch):
    from omit_guard.api import redact_text
    t = "Quarterly\n\nHello team"
    installed(tmp_path, monkeypatch, [(0, 15, "PERSON")])
    assert redact_text(t, session_key="k" * 16).text == "<PERSON_1>\n\nHello team"


@pytest.mark.parametrize("t,who", [
    ("Thanks,\nVic", "Vic"),
    ("Best,\n\nVic Roy\nOmit Systems", "Vic Roy"),
    ("Hi Ana,\nsee below.\nRegards,\r\nPriya", "Priya"),
])
def test_name_after_a_sign_off_is_a_person(tmp_path, monkeypatch, t, who):
    installed(tmp_path, monkeypatch, [])
    d = NamesDetector().detect(t, frozenset({"PERSON"}))
    assert [t[x.start:x.end] for x in d] == [who]


@pytest.mark.parametrize("t", [
    "Thanks,\nthe team", "Thanks,\nSee attached", "Thanks, Vic", "Best\nVic", "Thanks,\nVic is away today",
    "Thanks,\nVic Roy Lee Smith",
])
def test_sign_off_rule_does_not_over_fire(tmp_path, monkeypatch, t):
    installed(tmp_path, monkeypatch, [])
    assert NamesDetector().detect(t, frozenset({"PERSON"})) == []


def test_sign_off_rule_needs_person_type(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch, [])
    assert NamesDetector().detect("Thanks,\nVic", frozenset({"ORG"})) == []


def test_a_name_never_crosses_from_one_string_into_the_next(monkeypatch):
    from omit_guard import names

    class Ent:
        label_ = "PERSON"

        def __init__(self, text):
            self.start_char, self.end_char = 0, len(text)

    class Doc:
        def __init__(self, text):
            self.ents = [Ent(text)]

    class Greedy:
        def __call__(self, text):
            return Doc(text)

        def pipe(self, texts):
            return (Doc(t) for t in texts)

    monkeypatch.setattr(names, "names_state", lambda: "on")
    monkeypatch.setattr(names, "_load", Greedy)
    found = names.NamesDetector().detect("Anna Lopez\n\x00\nJohn Smith", frozenset({"PERSON"}))
    assert [(d.start, d.end) for d in found] == [(0, 10), (13, 23)]
