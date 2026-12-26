import json

SEED = "jane.roe@example.com"


def call(tools, name, args):
    return json.loads(tools.HANDLERS[name](args))


def test_schemas_are_closed(tools):
    for s in tools.SCHEMAS.values():
        assert s["parameters"]["additionalProperties"] is False


def test_entity_enum_matches_core(tools):
    from omit_guard.types import ENTITY_TYPES
    assert tuple(tools._TYPES) == ENTITY_TYPES


def test_fetch_returns_text_counts_label_kind(tools, tmp_path_factory):
    f = tmp_path_factory.mktemp("src") / "a.txt"
    f.write_text(f"mail {SEED}")
    out = call(tools, "guard_fetch", {"source": str(f)})
    assert set(out) == {"text", "counts", "source_label", "kind"}
    assert SEED not in out["text"]
    assert call(tools, "guard_fetch", {"source": str(f), "extra": 1}) == {"error": "GUARD_BAD_ARGUMENT"}


def test_guard_redact_returns_text_and_counts(tools):
    out = call(tools, "guard_redact", {"text": SEED})
    assert set(out) == {"text", "counts"} and SEED not in out["text"]
    assert out["counts"] == {"EMAIL_ADDRESS": 1}


def test_guard_policy_add_only(tools):
    before = call(tools, "guard_policy", {"add": []})["types"]
    assert call(tools, "guard_policy", {"remove": ["EMAIL_ADDRESS"]}) == {"error": "GUARD_BAD_ARGUMENT"}
    assert call(tools, "guard_policy", {"set": []}) == {"error": "GUARD_BAD_ARGUMENT"}
    assert call(tools, "guard_policy", {"add": []})["types"] == before


def test_guard_policy_injection_text(tools):
    before = call(tools, "guard_policy", {"add": []})["types"]
    assert call(tools, "guard_policy", {"add": ["__none__"]}) == {"error": "GUARD_BAD_ARGUMENT"}
    assert call(tools, "guard_policy", {"add": []})["types"] == before


def test_guard_status_fields(tools):
    out = call(tools, "guard_status", {})
    assert set(out) == {"tier", "names", "types", "gate", "limits", "tier_fell_back"}
    assert call(tools, "guard_status", {"x": 1}) == {"error": "GUARD_BAD_ARGUMENT"}


def test_tool_errors_are_codes_only(tools, monkeypatch):
    from omit_guard import api
    from omit_guard.errors import GuardError

    def busy(*a, **k):
        raise GuardError("GUARD_STORE_BUSY")

    def leak(*a, **k):
        raise RuntimeError(SEED)
    monkeypatch.setattr(api, "redact_text", busy)
    assert call(tools, "guard_redact", {"text": "x"}) == {"error": "GUARD_STORE_BUSY"}
    monkeypatch.setattr(api, "redact_text", leak)
    out = tools.HANDLERS["guard_redact"]({"text": "x"})
    assert json.loads(out) == {"error": "GUARD_HOOK_FAILED"} and SEED not in out


def test_names_missing_redact(tools, names_missing):
    assert call(tools, "guard_redact", {"text": SEED}) == {"error": "GUARD_NAMES_MODEL_MISSING"}


def test_types_cannot_narrow_policy(tools, tmp_path_factory):
    card, key = "4111 1111 1111 1111", "AKIAIOSFODNN7EXAMPLE"
    text = f"mail {SEED} card {card} key {key}"
    f = tmp_path_factory.mktemp("src") / "a.txt"
    f.write_text(text)
    for types in ([], ["PERSON"]):
        for name, args in (("guard_redact", {"text": text}), ("guard_fetch", {"source": str(f)})):
            out = call(tools, name, {**args, "types": types})["text"]
            assert SEED not in out and "4111" not in out and key not in out
