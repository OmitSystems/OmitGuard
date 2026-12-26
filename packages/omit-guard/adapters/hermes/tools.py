import json
import os

from omit_guard import api
from omit_guard.errors import GuardError

_TYPES = ("PERSON", "ORG", "LOCATION", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD",
          "IBAN_CODE", "IP_ADDRESS", "NATIONAL_ID", "TAX_ID", "SECRET")
_TYPES_SCHEMA = {"type": "array", "items": {"type": "string", "enum": list(_TYPES)}}


def _schema(name, description, props, required):
    params = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        params["required"] = required
    return {"name": name, "description": description, "parameters": params}


SCHEMAS = {
    "guard_fetch": _schema(
        "guard_fetch",
        "Read a file with detected sensitive values replaced by placeholders such as <EMAIL_ADDRESS_1>.",
        {"source": {"type": "string"}, "types": _TYPES_SCHEMA}, ["source"]),
    "guard_redact": _schema(
        "guard_redact",
        "Replace detected values in text with placeholders. The raw text was already in your context; use this for text you will pass onward.",
        {"text": {"type": "string"}, "types": _TYPES_SCHEMA}, ["text"]),
    "guard_policy": _schema(
        "guard_policy",
        "Add entity types to the redaction policy. Add only; types cannot be removed.",
        {"add": _TYPES_SCHEMA}, ["add"]),
    "guard_status": _schema(
        "guard_status",
        "Report the redaction tier, names state, active types and limits. Covers detected values, not all sensitive data. When names is missing, redaction fails closed with GUARD_NAMES_MODEL_MISSING.",
        {}, None),
}


class _Bad(Exception):
    pass


def _types(v):
    if not isinstance(v, list) or not all(isinstance(x, str) and x in _TYPES for x in v):
        raise _Bad
    return frozenset(v)


def _call(name, args):
    if not isinstance(args, dict):
        raise _Bad
    key = api.resolve_session_key(os.getcwd(), "hermes")
    if name == "guard_status":
        if args:
            raise _Bad
        s = api.status(session_key=key)
        return {"tier": s.tier, "names": s.names, "types": sorted(s.types), "gate": dict(s.gate),
                "limits": list(s.limits), "tier_fell_back": s.tier_fell_back}
    if name == "guard_policy":
        if set(args) != {"add"}:
            raise _Bad
        stored = api.policy_add(session_key=key, types=_types(args["add"]))
        if api.status(session_key=key).names != "on":
            stored = stored - {"PERSON"}
        return {"types": sorted(stored)}
    field = "source" if name == "guard_fetch" else "text"
    if field not in args or not set(args) <= {field, "types"} or not isinstance(args[field], str):
        raise _Bad
    types = _types(args["types"]) if "types" in args else None
    if name == "guard_fetch":
        r = api.fetch(args["source"], session_key=key, types=types)
        return {"text": r.text, "counts": dict(r.counts), "source_label": r.source_label, "kind": r.kind}
    r = api.redact_text(args["text"], session_key=key, types=types)
    return {"text": r.text, "counts": dict(r.counts)}


def _handler(name):
    def handle(args=None, **_):
        try:
            return json.dumps(_call(name, args if args is not None else {}))
        except _Bad:
            return json.dumps({"error": "GUARD_BAD_ARGUMENT"})
        except GuardError as e:
            return json.dumps({"error": e.code})
        except BaseException:
            return json.dumps({"error": "GUARD_HOOK_FAILED"})
    return handle


HANDLERS = {n: _handler(n) for n in SCHEMAS}
