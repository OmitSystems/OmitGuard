import json
import re
from dataclasses import dataclass

from .types import ENTITY_TYPES

_TYPES = "|".join(map(re.escape, ENTITY_TYPES))
EXACT_RE = re.compile(rf"<(?:{_TYPES})_\d+>")
_LOOKALIKE = re.compile(rf"(<\s*)?(?<![\w/.:\-])({_TYPES})_(\d+)(?!\w)(\s*>)?", re.I)


@dataclass(frozen=True)
class PlaceholderCheck:
    exact: bool
    malformed: list[str]


def find_exact(text: str) -> list[str]:
    return EXACT_RE.findall(text)


def find_malformed(text: str) -> list[str]:
    out: list[str] = []
    for m in _LOOKALIKE.finditer(text):
        tok = m.group(0)
        if EXACT_RE.fullmatch(tok):
            continue
        bracketed = m.group(1) or m.group(4)
        if not bracketed and (m.group(2) != m.group(2).upper() or len(m.group(3)) > 3):
            continue
        if tok not in out:
            out.append(tok)
    return out


def check_text(text: str) -> PlaceholderCheck:
    return PlaceholderCheck(bool(EXACT_RE.search(text)), find_malformed(text))


NOTE = "\n\n[omit-guard: tokens in angle brackets, such as the ones above, stand in for detected values. Copy them exactly. Never guess the value.]"


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def _claim(session_key: str) -> bool:
    from .store import Store

    store = Store.open()
    try:
        return store.note_claim(session_key)
    finally:
        store.close()


def annotate_result(text: str, session_key: str, json_envelope: bool = False) -> str:
    if not EXACT_RE.search(text):
        return text
    data = None
    if _is_json(text):
        if not json_envelope:
            return text
        data = json.loads(text)
        if not isinstance(data, dict) or "omit_guard_note" in data:
            return text
    try:
        first = _claim(session_key)
    except Exception:
        first = True
    if not first:
        return text
    if data is None:
        return text + NOTE
    data["omit_guard_note"] = NOTE.strip()
    return json.dumps(data, ensure_ascii=False)
