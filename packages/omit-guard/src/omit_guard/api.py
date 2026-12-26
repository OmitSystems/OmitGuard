import hashlib
import os
import pathlib
import re
from typing import Callable, Sequence

from .types import Detection, FetchResult, RedactResult, StatusInfo

_redactor: Callable[..., RedactResult] | None = None


def set_redactor(fn: Callable[..., RedactResult] | None) -> None:
    global _redactor
    _redactor = fn


def resolve_session_key(cwd: str | None, host: str | None) -> str:
    env = os.environ.get("OMIT_GUARD_SESSION")
    if env and re.fullmatch(r"[0-9a-f]{16}", env):
        return env
    seed = env or (os.path.realpath(cwd).lower() if cwd else "default")
    return hashlib.sha256(seed.encode()).hexdigest()[:16]


def warm_names() -> None:
    from . import names

    names.warm()


def data_dir() -> pathlib.Path:
    env = os.environ.get("OMIT_DATA_DIR")
    if env:
        p = pathlib.Path(env)
    elif os.name == "nt":
        p = pathlib.Path(os.environ["LOCALAPPDATA"]) / "Omit" / "guard"
    else:
        p = pathlib.Path.home() / ".local" / "share" / "omit" / "guard"
    p.mkdir(parents=True, exist_ok=True)
    return p


def redact_text(text: str, *, session_key: str, types: frozenset[str] | None = None,
                extra_spans: Sequence[Detection] | None = None) -> RedactResult:
    if _redactor is not None:
        if extra_spans:
            return _redactor(text, session_key=session_key, types=types, extra_spans=extra_spans)
        return _redactor(text, session_key=session_key, types=types)
    from . import session
    from .errors import GuardError
    from .store import Store

    try:
        store = Store.open()
        try:
            return session.redact(text, session_key=session_key, types=types, store=store,
                                  extra_spans=extra_spans)
        finally:
            store.close()
    except GuardError:
        raise
    except Exception:
        raise GuardError("GUARD_DETECTOR_FAILED") from None


def fetch(source: str, *, session_key: str, types: frozenset[str] | None = None) -> FetchResult:
    from . import readers
    text, kind, label, spans = readers.load(source)
    r = redact_text(text, session_key=session_key, types=types,
                    extra_spans=[Detection(a, b, "PERSON", 1.0) for a, b in spans] or None)
    return FetchResult(text=r.text, counts=r.counts, source_label=label, kind=kind)


def _with_store(fn, passphrase_provider=None):
    from .errors import GuardError
    from .store import Store

    try:
        store = Store.open(passphrase_provider=passphrase_provider)
        try:
            return fn(store)
        finally:
            store.close()
    except GuardError:
        raise
    except Exception:
        raise GuardError("GUARD_SOURCE_UNREADABLE") from None


def policy_add(*, session_key: str, types: frozenset[str]) -> frozenset[str]:
    from . import policy

    return _with_store(lambda st: policy.add(st, session_key, types))


LIMITS = (
    "Postal addresses are not detected.",
    "Names are NER based and imperfect.",
    "Non-English names are not covered by the English md model.",
    "Text you type is not protected, only tool and file content.",
    "Detected values only, not all sensitive data.",
)


def status(*, session_key: str, host: str | None = None) -> StatusInfo:
    from . import gate, names, policy
    state = names.names_state()
    types = _with_store(lambda st: policy.active_types(st, session_key))
    if state != "on":
        types = types - {"PERSON"}
    return StatusInfo(
        tier="core+names" if state == "on" else "core",
        names=state,
        types=frozenset(types),
        gate=gate.gate_for(host or os.environ.get("OMIT_GUARD_HOST")),
        limits=LIMITS,
        tier_fell_back=False,
    )


def trace(*, session_key: str, token: str, passphrase_provider=None) -> str | None:
    entity_type, _, n = token.rpartition("_")
    if not entity_type or not (n.isascii() and n.isdigit()):
        return None
    return _with_store(lambda st: st.reveal(session_key, entity_type, int(n)), passphrase_provider)


def trace_all(*, session_key: str, passphrase_provider=None) -> dict[str, str]:
    return _with_store(lambda st: st.reveal_all(session_key), passphrase_provider)


def policy_remove(*, session_key: str, types: frozenset[str]) -> frozenset[str]:
    from . import policy

    return _with_store(lambda st: policy.remove(st, session_key, types, caller="human"))
