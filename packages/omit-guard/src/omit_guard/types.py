from dataclasses import dataclass
from typing import Literal, Protocol

# joins the strings of one batched call; newlines keep line anchored rules working
BATCH_SEP = "\n\x00\n"

ENTITY_TYPES: tuple[str, ...] = (
    "PERSON", "ORG", "LOCATION", "EMAIL_ADDRESS", "PHONE_NUMBER", "CREDIT_CARD",
    "IBAN_CODE", "IP_ADDRESS", "NATIONAL_ID", "TAX_ID", "SECRET",
)
DEFAULT_ON: frozenset[str] = frozenset(ENTITY_TYPES) - {"ORG", "LOCATION"}
NEVER_STORED: frozenset[str] = frozenset({"SECRET"})


@dataclass(frozen=True)
class Detection:
    start: int
    end: int
    entity_type: str
    score: float


class Detector(Protocol):
    def detect(self, text: str, types: frozenset[str]) -> list[Detection]: ...


@dataclass(frozen=True)
class RedactResult:
    text: str
    counts: dict[str, int]


@dataclass(frozen=True)
class FetchResult:
    text: str
    counts: dict[str, int]
    source_label: str
    kind: str


@dataclass(frozen=True)
class StatusInfo:
    tier: str
    names: Literal["on", "off", "missing"]
    types: frozenset[str]
    gate: dict[str, str]
    limits: tuple[str, ...]
    tier_fell_back: bool
