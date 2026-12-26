from collections.abc import Sequence

from .errors import GuardError
from .types import ENTITY_TYPES, NEVER_STORED, Detection, Detector


def default_detectors() -> list[Detector]:
    from . import names
    from .patterns import PatternDetector

    state = names.names_state()
    if state == "missing":
        raise GuardError("GUARD_NAMES_MODEL_MISSING")
    return [PatternDetector()] + ([names.NamesDetector()] if state == "on" else [])


def merge(found: Sequence[Detection]) -> list[Detection]:
    """Overlapping detections become one span covering them all, so no part stays readable."""
    order = {t: i for i, t in enumerate(ENTITY_TYPES)}

    def rank(d: Detection):
        return (d.entity_type not in NEVER_STORED, d.start - d.end, -d.score, order.get(d.entity_type, len(order)))

    groups: list[tuple[list[Detection], int]] = []
    for d in sorted((d for d in found if d.end > d.start), key=lambda d: d.start):
        if groups and d.start < groups[-1][1]:
            group, end = groups[-1]
            group.append(d)
            groups[-1] = (group, max(end, d.end))
        else:
            groups.append(([d], d.end))
    out = []
    for group, end in groups:
        best = min(group, key=rank)
        out.append(Detection(group[0].start, end, best.entity_type, best.score))
    return out


def detect_all(text: str, types: frozenset[str], *, detectors: Sequence[Detector] | None = None) -> list[Detection]:
    try:
        found: list[Detection] = []
        for det in default_detectors() if detectors is None else detectors:
            found.extend(det.detect(text, types))
        return merge(found)
    except GuardError:
        raise
    except Exception:
        raise GuardError("GUARD_DETECTOR_FAILED") from None
