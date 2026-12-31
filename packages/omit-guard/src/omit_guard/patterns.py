import ipaddress
import re
from collections.abc import Iterator

from . import credentials
from .detector import merge
from .types import Detection

_IBAN_LEN = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22,
    "BH": 22, "BR": 29, "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22,
    "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18, "FO": 18, "FR": 27,
    "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28,
    "IE": 22, "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20,
    "LB": 28, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MD": 24, "ME": 22,
    "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15, "PK": 24, "PL": 28,
    "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24, "SE": 24, "SI": 19,
    "SK": 24, "SM": 27, "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}

_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6), (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4), (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2), (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def iban_ok(s: str) -> bool:
    s = s.replace(" ", "").upper()
    if _IBAN_LEN.get(s[:2]) != len(s) or not s.isalnum():
        return False
    moved = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def verhoeff_ok(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def _re(p: str, flags: int = 0) -> re.Pattern:
    return re.compile(p, flags)


EMAIL = _re(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.(?:xn--[A-Za-z0-9-]{2,59}|[A-Za-z]{2,24})")
PHONES = (
    _re(r"(?<![\w+])\+\d[\d ()\-.]{8,20}\d(?!\w)"),
    _re(r"(?<![\w(])\(?\d{3}\)[ -]?\d{3}[ .\-]?\d{4}(?!\d)"),
    _re(r"(?<![\w.])(?:1[ .\-])?\d{3}[.\-]\d{3}[.\-]\d{4}(?!\d)"),
    _re(r"(?<![\w.])\d{3} \d{3} \d{4}(?!\d)"),
    _re(r"(?<![\w.])0\d{1,4}[ -]\d{3,4}[ -]\d{3,4}(?!\d)"),
    _re(r"(?<![\w.])\(0\d{1,4}\)[ -]\d{3,4}[ -]\d{3,4}(?!\d)"),
    _re(r"(?<![\w.])0\d(?: \d{2}){4}(?!\d)"),
    _re(r"(?<![\w.])00\d{1,3}[ -]\d{1,4}[ -]\d{3,4}[ -]\d{3,4}(?!\d)"),
)
PHONE_ANCHORED = _re(r"\b(?:phone|tel|mobile|call|cell)\b\D{0,12}?(\d{10,11})(?!\d)", re.I)
CARD = _re(r"(?<![\d])\d(?:[ -]?\d){12,18}(?!\d)")
IBAN = _re(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")
IPV4 = _re(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w)")
IPV6 = _re(r"(?<![\w:])[0-9A-Fa-f:]{3,39}(?![\w:])")
SECRET = (
    _re(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    _re(r"(?<![A-Za-z0-9])sk-ant-[A-Za-z0-9_-]{20,}"),
    _re(r"(?<![A-Za-z0-9])sk-(?:proj-)?[A-Za-z0-9_-]{32,}"),
    _re(r"\bgithub_pat_[A-Za-z0-9_]{22,}"),
    _re(r"\bglpat-[A-Za-z0-9_-]{20,}"),
    _re(r"\bAIza[0-9A-Za-z_-]{35}"),
    _re(r"\b[sr]k_live_[A-Za-z0-9]{24,}"),
    _re(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    _re(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    _re(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{2,}"),
)
PEM_BEGIN = _re(r"-----BEGIN ([A-Z ]{1,40})-----")
SSN = _re(r"(?<![\d-])(\d{3})-(\d{2})-(\d{4})(?![\d-])")
SSN_ANCHORED = _re(r"(?:ssn|social security)\D{0,20}?(\d{3}[ -]\d{2}[ -]\d{4}|\d{9})(?!\d)", re.I)
AADHAAR = _re(r"(?<![\w-])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![\w-])")
NINO = _re(r"\b[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z] ?\d{2} ?\d{2} ?\d{2} ?[A-D]\b")
NINO_BAD = {"BG", "GB", "NK", "KN", "TN", "NT", "ZZ"}
PAN = _re(r"\b[A-Z]{5}\d{4}[A-Z]\b")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _email(t: str) -> Iterator[Detection]:
    for m in EMAIL.finditer(t):
        yield Detection(m.start(), m.end(), "EMAIL_ADDRESS", 0.9)


def _phone(t: str) -> Iterator[Detection]:
    for rx in PHONES:
        for m in rx.finditer(t):
            if 10 <= len(_digits(m.group())) <= 15:
                yield Detection(m.start(), m.end(), "PHONE_NUMBER", 0.6)
    for m in PHONE_ANCHORED.finditer(t):
        yield Detection(m.start(1), m.end(1), "PHONE_NUMBER", 0.6)


def _card(t: str) -> Iterator[Detection]:
    for m in CARD.finditer(t):
        d = _digits(m.group())
        if 13 <= len(d) <= 19 and luhn_ok(d):
            yield Detection(m.start(), m.end(), "CREDIT_CARD", 0.95)


def _iban(t: str) -> Iterator[Detection]:
    for m in IBAN.finditer(t):
        if iban_ok(m.group()):
            yield Detection(m.start(), m.end(), "IBAN_CODE", 0.95)


def _ip(t: str) -> Iterator[Detection]:
    for m in IPV4.finditer(t):
        try:
            ipaddress.IPv4Address(m.group())
        except ValueError:
            continue
        yield Detection(m.start(), m.end(), "IP_ADDRESS", 0.9)
    for m in IPV6.finditer(t):
        s = m.group()
        groups = [g for g in s.split(":") if g]
        if len(groups) < 2 or not ("::" in s or s.count(":") == 7):
            continue
        try:
            ipaddress.IPv6Address(s)
        except ValueError:
            continue
        yield Detection(m.start(), m.end(), "IP_ADDRESS", 0.9)


def _secret(t: str) -> Iterator[Detection]:
    for rx in SECRET:
        for m in rx.finditer(t):
            yield Detection(m.start(), m.end(), "SECRET", 0.99)
    pos = 0
    while m := PEM_BEGIN.search(t, pos):
        end_mark = f"-----END {m.group(1)}-----"
        end = t.find(end_mark, m.end())
        if end < 0:
            break
        yield Detection(m.start(), end + len(end_mark), "SECRET", 0.99)
        pos = end + len(end_mark)
    yield from credentials.find(t)


def _national_id(t: str) -> Iterator[Detection]:
    for m in SSN.finditer(t):
        area, grp, ser = m.groups()
        if area not in ("000", "666") and area[0] != "9" and grp != "00" and ser != "0000":
            yield Detection(m.start(), m.end(), "NATIONAL_ID", 0.85)
    for m in SSN_ANCHORED.finditer(t):
        yield Detection(m.start(1), m.end(1), "NATIONAL_ID", 0.85)
    for m in AADHAAR.finditer(t):
        if verhoeff_ok(_digits(m.group())):
            yield Detection(m.start(), m.end(), "NATIONAL_ID", 0.95)
    for m in NINO.finditer(t):
        if m.group()[:2] not in NINO_BAD:
            yield Detection(m.start(), m.end(), "NATIONAL_ID", 0.85)


def _tax_id(t: str) -> Iterator[Detection]:
    for m in PAN.finditer(t):
        yield Detection(m.start(), m.end(), "TAX_ID", 0.85)


_FINDERS = {
    "EMAIL_ADDRESS": _email, "PHONE_NUMBER": _phone, "CREDIT_CARD": _card,
    "IBAN_CODE": _iban, "IP_ADDRESS": _ip, "NATIONAL_ID": _national_id,
    "TAX_ID": _tax_id, "SECRET": _secret,
}


class PatternDetector:
    def detect(self, text: str, types: frozenset[str]) -> list[Detection]:
        return merge([d for t, f in _FINDERS.items() if t in types for d in f(text)])
