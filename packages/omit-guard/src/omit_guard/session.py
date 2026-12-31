import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Sequence

from . import policy
from .detector import detect_all, merge
from .errors import GuardError
from .store import Store
from .types import NEVER_STORED, Detection, Detector, RedactResult

_TOKEN = re.compile(r"<([A-Z][A-Z_]*_\d+)>")
_PREFIX = "LITERAL:"


def normalise(entity_type: str, value: str) -> str:
    if entity_type == "EMAIL_ADDRESS":
        return value.strip().lower()
    if entity_type in ("PHONE_NUMBER", "CREDIT_CARD", "IBAN_CODE"):
        return "".join(c for c in value if c.isalnum()).casefold()
    return " ".join(value.casefold().split())


def _escape(text: str, allocated: frozenset[str]) -> tuple[str, list[int]]:
    out, cuts, last = [], [], 0
    for m in _TOKEN.finditer(text):
        if m.group(1) in allocated:
            continue
        out += [text[last:m.start() + 1], _PREFIX]
        cuts.append(m.start() + 1)
        last = m.start() + 1
    out.append(text[last:])
    return "".join(out), cuts


def escape_literals(text: str, *, allocated: frozenset[str]) -> str:
    return _escape(text, allocated)[0]


def redact(text: str, *, session_key: str, types: frozenset[str] | None, store: Store,
           detectors: Sequence[Detector] | None = None,
           extra_spans: Sequence[Detection] | None = None) -> RedactResult:
    active = policy.active_types(store, session_key) | (types or frozenset()) | NEVER_STORED
    store.policy_touch(session_key)
    escaped, cuts = _escape(text, store.allocated_tokens(session_key))
    extra = [
        Detection(
            d.start + len(_PREFIX) * bisect_right(cuts, d.start),
            d.end + len(_PREFIX) * bisect_left(cuts, d.end),
            d.entity_type, d.score,
        )
        for d in extra_spans or ()
        if d.entity_type in active
    ]
    spans = merge(detect_all(escaped, active, detectors=detectors) + extra)
    if not spans:
        return RedactResult(escaped, {})
    numbers = store.get_or_allocate(
        session_key, [(d.entity_type, normalise(d.entity_type, escaped[d.start:d.end]), escaped[d.start:d.end]) for d in spans]
    )
    if len(numbers) != len(spans):
        raise GuardError("GUARD_DETECTOR_FAILED")
    out, last = [], 0
    for d, n in zip(spans, numbers):
        out += [escaped[last:d.start], f"<{d.entity_type}_{n}>"]
        last = d.end
    out.append(escaped[last:])
    return RedactResult("".join(out), dict(Counter(d.entity_type for d in spans)))
