import asyncio
import json
import logging
import os
import sys
from pathlib import Path

import mcp.types as mt
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import api, gate, names, placeholders
from .errors import GuardError
from .types import ENTITY_TYPES

_TYPES_SCHEMA = {"type": "array", "items": {"type": "string", "enum": list(ENTITY_TYPES)}}


def _tool(name, description, props, required):
    schema = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        schema["required"] = required
    return mt.Tool(name=name, description=description, inputSchema=schema)


TOOLS = (
    _tool("guard_fetch",
          "Read a file with detected sensitive values replaced by placeholders such as <EMAIL_ADDRESS_1>.",
          {"source": {"type": "string"}, "types": _TYPES_SCHEMA}, ["source"]),
    _tool("guard_redact",
          "Replace detected values in text with placeholders. The raw text was already in your context; use this for text you will pass onward.",
          {"text": {"type": "string"}, "types": _TYPES_SCHEMA}, ["text"]),
    _tool("guard_policy",
          "Add entity types to the redaction policy. Add only; types cannot be removed.",
          {"add": _TYPES_SCHEMA}, ["add"]),
    _tool("guard_status",
          "Report the redaction tier, names state, active types and limits. Covers detected values, not all sensitive data. When names is missing, redaction fails closed with GUARD_NAMES_MODEL_MISSING.",
          {}, None),
)

_BAD = (True, "GUARD_BAD_ARGUMENT")


def _types(v):
    if not isinstance(v, list) or not all(isinstance(x, str) and x in ENTITY_TYPES for x in v):
        return None
    return frozenset(v)


def build_status(*, session_key: str, host: str | None) -> dict:
    s = api.status(session_key=session_key)
    return {
        "tier": s.tier, "names": s.names, "types": sorted(s.types),
        "gate": gate.gate_for(host), "gate_note": gate.note_for(host), "limits": list(s.limits), "tier_fell_back": s.tier_fell_back,
    }


def _dispatch(name, args, session_key):
    if not isinstance(args, dict):
        return _BAD
    if name == "guard_status":
        return _BAD if args else (False, build_status(session_key=session_key, host=_host()))
    if name == "guard_policy":
        t = _types(args.get("add")) if set(args) == {"add"} else None
        if t is None:
            return _BAD
        stored = api.policy_add(session_key=session_key, types=t)
        if api.status(session_key=session_key).names != "on":
            stored = stored - {"PERSON"}
        return False, {"types": sorted(stored)}
    keys = {"guard_fetch": "source", "guard_redact": "text"}
    key = keys.get(name)
    if key is None or key not in args or not set(args) <= {key, "types"}:
        return _BAD
    if not isinstance(args[key], str):
        return _BAD
    types = None
    if "types" in args:
        types = _types(args["types"])
        if types is None:
            return _BAD
    if name == "guard_redact":
        r = api.redact_text(args["text"], session_key=session_key, types=types)
        return False, {"text": placeholders.annotate_result(r.text, session_key), "counts": dict(r.counts)}
    r = api.fetch(args["source"], session_key=session_key, types=types)
    return False, {"text": placeholders.annotate_result(r.text, session_key), "counts": dict(r.counts), "source_label": r.source_label, "kind": r.kind}


def handle_call(name: str, arguments: dict, *, session_key: str) -> tuple[bool, dict | str]:
    try:
        return _dispatch(name, arguments, session_key)
    except GuardError as e:
        return True, e.code
    except Exception:
        return True, "GUARD_DETECTOR_FAILED"


def _host():
    return os.environ.get("OMIT_GUARD_HOST") or None


def _log(name, err, out):
    counts = ""
    if not err and isinstance(out, dict) and isinstance(out.get("counts"), dict):
        counts = ",".join(f"{k}:{int(v)}" for k, v in sorted(out["counts"].items()))
    name = name if name in {t.name for t in TOOLS} else "unknown"
    sys.stderr.write(f"tool={name} code={out if err else 'OK'} counts={counts}\n")
    sys.stderr.flush()


def build_server(session_key: str) -> Server:
    server = Server("omit-guard")

    @server.list_tools()
    async def _list():
        return list(TOOLS)

    @server.call_tool(validate_input=False)
    async def _call(name, arguments):
        err, out = await asyncio.to_thread(handle_call, name, arguments or {}, session_key=session_key)
        _log(name, err, out)
        text = out if err else json.dumps(out)
        return mt.CallToolResult(isError=err, content=[mt.TextContent(type="text", text=text)])

    return server


async def serve() -> None:
    server = build_server(api.resolve_session_key(os.getcwd(), None))
    async with stdio_server() as (r, w):
        await server.run(r, w, server.create_initialization_options())


def _install_bundled_model() -> None:
    wheel = os.environ.get("OMIT_GUARD_BUNDLED_MODEL")
    if not wheel:
        return
    try:
        from . import names
        if names.names_state() == "missing":
            names.install_local(Path(wheel))
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--host" in argv:
        i = argv.index("--host")
        if i + 1 < len(argv):
            os.environ["OMIT_GUARD_HOST"] = argv[i + 1]
    logging.getLogger("mcp").disabled = True
    logging.disable(logging.CRITICAL)
    _install_bundled_model()
    names.preload()
    asyncio.run(serve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
