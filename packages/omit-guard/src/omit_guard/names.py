import hashlib
import hmac
import json
import os
import re
import shutil
import ssl
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable, Literal

from .api import data_dir
from .errors import GuardError
from .types import BATCH_SEP, Detection

MODEL_NAME = "en_core_web_md"
MODEL_VERSION = "3.8.0"
MODEL_URL = (
    "https://github.com/explosion/spacy-models/releases/download/"
    f"{MODEL_NAME}-{MODEL_VERSION}/{MODEL_NAME}-{MODEL_VERSION}-py3-none-any.whl"
)
MODEL_SHA256 = "5e6329fe3fecedb1d1a02c3ea2172ee0fede6cea6e4aefb6a02d832dba78a310"
MODEL_SIZE_BYTES = 33_480_380

_LABELS = {"PERSON": "PERSON", "ORG": "ORG", "GPE": "LOCATION", "LOC": "LOCATION", "FAC": "LOCATION"}
_NAME = r"[A-Z][a-z]+"
_SIGNATURE = re.compile(
    r"^[ \t]*(?i:thanks|thank you|many thanks|best|best regards|kind regards|warm regards|regards|cheers|sincerely)"
    rf"[ \t]*,[ \t]*\r?\n(?:[ \t]*\r?\n)*[ \t]*({_NAME}(?:[ \t]{_NAME}){{0,2}})[ \t]*\r?$",
    re.M,
)
_cache: dict[Path, object] = {}
_lock = threading.Lock()
load_seconds: float | None = None


def model_dir() -> Path:
    return data_dir() / "models" / f"{MODEL_NAME}-{MODEL_VERSION}"


def names_enabled() -> bool:
    try:
        return bool(json.loads((data_dir() / "names.json").read_text())["enabled"])
    except Exception:
        return True


def set_enabled(enabled: bool) -> None:
    (data_dir() / "names.json").write_text(json.dumps({"enabled": bool(enabled)}))


def _reset_cache() -> None:
    _cache.clear()


def _load():
    d = model_dir()
    try:
        meta = json.loads((d / MODEL_NAME / "meta.json").read_text(encoding="utf-8"))
        if meta.get("version") != MODEL_VERSION:
            return None
        with _lock:
            if d not in _cache:
                global load_seconds
                import spacy
                t0 = time.monotonic()
                _cache[d] = spacy.load(str(d / MODEL_NAME / f"{MODEL_NAME}-{MODEL_VERSION}"))
                load_seconds = time.monotonic() - t0
            return _cache[d]
    except Exception:
        return None


def warm() -> None:
    if names_enabled():
        _load()


def preload() -> None:
    # Windows: importing numpy hangs while another thread is blocked reading a piped stdin
    try:
        import spacy  # noqa: F401
    except Exception:
        return
    warm()


def names_state() -> Literal["on", "off", "missing"]:
    if not names_enabled():
        return "off"
    return "on" if _load() is not None else "missing"


def _unpack(wheel: Path) -> None:
    models = model_dir().parent
    models.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=models, suffix=".tmp"))
    old = None
    try:
        copy = tmp / "wheel.zip"
        shutil.copyfile(wheel, copy)
        h = hashlib.sha256()
        with open(copy, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if not hmac.compare_digest(h.hexdigest(), MODEL_SHA256):
            raise GuardError("GUARD_SOURCE_UNREADABLE")
        out = tmp / "out"
        root = out.resolve()
        with zipfile.ZipFile(copy) as z:
            for name in z.namelist():
                if not (root / name).resolve().is_relative_to(root):
                    raise GuardError("GUARD_SOURCE_UNREADABLE")
            z.extractall(out)
        if model_dir().exists():
            old = tmp / "old"
            os.replace(model_dir(), old)
        try:
            os.replace(out, model_dir())
        except Exception:
            if old is not None:
                os.replace(old, model_dir())
            raise
    except GuardError:
        raise
    except Exception:
        raise GuardError("GUARD_SOURCE_UNREADABLE") from None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        _cache.pop(model_dir(), None)


def _download(opener) -> Path:
    import urllib.error
    import urllib.request

    models = model_dir().parent
    models.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=models, suffix=".tmp")
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as out, (opener or urllib.request.urlopen)(urllib.request.Request(MODEL_URL)) as r:
            total = 0
            while chunk := r.read(1 << 20):
                total += len(chunk)
                if total > 2 * MODEL_SIZE_BYTES:
                    raise OSError("oversize")
                out.write(chunk)
        return path
    except Exception as e:
        path.unlink(missing_ok=True)
        reason = e.reason if isinstance(e, urllib.error.URLError) else e
        if isinstance(reason, ssl.SSLError):
            raise GuardError("GUARD_TLS_ERROR") from None
        raise GuardError("GUARD_SOURCE_UNREADABLE") from None


def install(*, consent: Callable[[str, int], bool], from_wheel: Path | None = None, opener=None) -> None:
    if from_wheel is not None:
        _unpack(Path(from_wheel))
        return
    if not consent(MODEL_URL, MODEL_SIZE_BYTES):
        return
    wheel = _download(opener)
    try:
        _unpack(wheel)
    finally:
        wheel.unlink(missing_ok=True)


def install_local(wheel: Path) -> None:
    try:
        _unpack(Path(wheel))
    except GuardError:
        raise GuardError("GUARD_NAMES_MODEL_MISSING") from None


class NamesDetector:
    def detect(self, text: str, types: frozenset[str]) -> list[Detection]:
        state = names_state()
        if state == "off":
            return []
        nlp = _load() if state == "on" else None
        if nlp is None:
            raise GuardError("GUARD_NAMES_MODEL_MISSING")
        try:
            segments = text.split(BATCH_SEP)
            out, base = [], 0
            # one doc per batched string: the model reads its neighbours as context and misses names
            for segment, doc in zip(segments, nlp.pipe(segments)):
                out.extend(Detection(d.start + base, d.end + base, d.entity_type, d.score)
                           for d in _spans(segment, doc, types))
                base += len(segment) + len(BATCH_SEP)
            return out
        except Exception:
            raise GuardError("GUARD_DETECTOR_FAILED") from None


def _spans(text: str, doc, types: frozenset[str]) -> list[Detection]:
    out = []
    for e in doc.ents:
        label = _LABELS.get(e.label_)
        if label not in types:
            continue
        start, end = e.start_char, e.end_char
        raw = text[start:end]
        if label == "PERSON" or "\n" in raw:
            start += len(raw) - len(raw.lstrip())
            end = start + len(raw.lstrip().split("\n", 1)[0].rstrip())
        if start < end:
            out.append(Detection(start, end, label, 0.7))
    if "PERSON" in types:
        for m in _SIGNATURE.finditer(text):
            if not any(d.start < m.end(1) and m.start(1) < d.end and d.entity_type == "PERSON" for d in out):
                out.append(Detection(m.start(1), m.end(1), "PERSON", 0.8))
    return out
