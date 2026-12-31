import re
from collections.abc import Iterator

from .types import Detection

_PASS = (r"password|passwd|passphrase|passcode|passwort|kennwort|contraseña|contrasena|wachtwoord|mot de passe"
         r"|secret|(?<![a-z])pwd|(?<![A-Za-z0-9])(?-i:PASS)(?==)|(?<=_)(?-i:PW)(?==)"
         r"|(?:db|database|user|admin|root|smtp|imap|mail|email|ftp|sftp|ssh|sudo|http|proxy|auth|login|ldap|mysql|maria|pg|postgres|redis|mongo|rabbitmq|basic|app|api|my)[_.\-]?pass")
_KEYLIKE = r"token|(?:api|access|secret|private|encryption|signing|auth|account|master|shared)[_\-. ]?key|credential"
_NAME = (rf"(?:(?P<pass>{_PASS})|(?P<key>{_KEYLIKE}))"
         r"(?:[_-]?hash)?(?:[_-]?\d{1,2}|[_-](?:prod|production|dev|staging|test|old|new|current|value|base))?(?![\w-])")
_KEY = re.compile(_NAME, re.I)
_NOT_SECRET = re.compile(r"(?-i:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))(?:max|progress|nextpage|page|paging|pagination|next|prev|previous|sync|resume|cursor|continuation|continue"
                         r"|start|starting|end|scroll|delta|watch|marker|per|total|cost|num|input|output|prompt|completion)[_\-. ]?$", re.I)
_GAP = r"[ \t]{0,200}"
_CLOSE = r"(?:\\{0,8}[\"'`]\]?)?"
_SEP = (_GAP + r"(?::[ \t]{0,9}[A-Za-z_][\w.\[\]|]{0,40}[ \t]{0,9}=(?=[ \t]*[\"'`]|[ \t]+\S)|=>|:=|[!=]?==?|:(?!:))"
        + _GAP + r"(?:\*\*[ \t]{1,9}|![\w.:/\-]{1,40}[ \t]{1,9})?")
_IN = r"(?:(?!(?P=q))(?:\\{3}[\"']|\\.|[^\n\\])|''(?=\w)){1,8192}"
_QUOTED = re.compile(_CLOSE + _SEP + r"\s{0,200}[rbfu]{0,2}(?P<q>\\{0,8}[\"']|(?<=[\s=(,])`)(?P<v>" + _IN + ")", re.I)
_LITERAL = re.compile(r"\\{0,8}[\"']" + _SEP + r"(?P<v>null|true|false|-?\d[\d.eE+\-]*)(?=\s*[,}\]])")
_WHOLE = re.compile(r"(?P<sep>=)(?P<v>[^\n\"']{1,8192})(?=[\"'])")
_BLOCK = re.compile(_CLOSE + _GAP + r":" + _GAP + r"[|>][+\-]?[ \t]{0,9}\r?\n(?P<i>[ \t]{1,40})(?P<v>\S[^\n]{0,8191}(?:\n(?P=i)[^\n]{1,8191}){0,200})")
_BARE = re.compile(_CLOSE + r"(?P<sep>" + _SEP + r")(?P<v>[^\s\"'`]\S{0,8191})")
_PROSE = re.compile(r"[ \t]{1,9}(?:is|was)[ \t]{1,9}(?P<v>\S{6,8192})")
_XML = re.compile(r">(?P<v>[^<\n]{1,8192})</")
_ATTR = re.compile(r"\\{0,8}[\"']?[ \t]{0,40},?\s{0,200}\\{0,8}[\"']?value\\{0,8}[\"']?[ \t]{0,40}[:=][ \t]{0,40}"
                   r"(?:(?P<q>\\{0,8}[\"'])(?P<v>" + _IN + r")|(?P<w>[^\s\"']{1,8192}))", re.I)
_ATTR_LEAD = re.compile(r"(?:name|key)\\{0,8}[\"']?[ \t]{0,9}[:=][ \t]{0,9}\\{0,8}[\"']?[\w.\-]{0,60}$", re.I)
_CALL = re.compile(r"[\"'],\s{0,40}(?P<q>[\"'])(?P<v>" + _IN + ")")
_CALL_LEAD = re.compile(r"(?:define|env|environ\.get|setdefault)\(\s?[\"'][\w.\-]{0,50}$", re.I)
_FLAG = re.compile(r"[ \t]{1,40}(?:(?P<q>[\"'])(?P<v>" + _IN + r")|(?P<w>[^\s\-\"']\S{0,8191}))")
_FLAG_LEAD = re.compile(r"(?:^|\s)--[\w\-]*$")
_CHANGE = re.compile(r"[\"']?[ \t]{0,9}(?:->|=>)[ \t]{0,9}(?:(?P<q>[\"'])(?P<v>" + _IN + r")|(?P<w>[^\s\"']\S{0,8191}))")

_URL = re.compile(r"://[^\s/:@\"'<>]{0,100}:(?!\d{1,5}(?:[/?#]|$))(?P<v>[^\s\"'<>]{1,200})@")
_AUTH = re.compile(r"\b(?:Bearer[ \t]{1,40}(?P<v>[\w.~+/\-]{16,}=*)|Authorization\W{1,6}Basic[ \t]{1,40}(?P<w>[A-Za-z0-9+/]{8,}={0,2}))", re.I)
_NETRC = re.compile(r"\blogin[ \t]{1,40}\S{1,200}\s{1,200}password[ \t]{1,40}(?P<v>\S+)")
_CURL = re.compile(r"\bcurl\b[^\n]{0,500}?\s(?:-u|--user)[ =]?[\"']?[^\s:\"']{1,100}:(?P<v>[^\s\"']{1,8192})")
_SQL = re.compile(r"\b(?:PASSWORD|IDENTIFIED BY)[ \t]{1,40}(?P<q>')(?P<v>" + _IN + ")", re.I)

_EMPTY = frozenset({
    "none", "null", "nil", "true", "false", "undefined", "string", "str", "text", "bytes", "varchar", "char", "any",
    "object", "required", "optional", "password", "passwd", "secret", "token", "credential", "number", "boolean",
})
_TEMPLATE = re.compile(r"\$\{.*\}|\$\(.*\)|\$[A-Z_][A-Z0-9_]*|\$\d|\$[a-z]+(?:_[a-z]+)+|%s|%\(\w+\)s|%\w+%|<[^>]*>|\{.*\}|\[.*\]"
                       r"|\*{3,}|x{4,}|\.{3,}|•+", re.S)
_OPEN = re.compile(r"\\?\$[({]|\{\{")
_ID = r"[$A-Za-z_][\w$]*"
_CODE = re.compile(rf"{_ID}(?:(?:\??\.|->|::){_ID})*(?:\?\.)?[(\[].*|{_ID}(?:\??\.{_ID})+[,;)}}\]]*"
                   r"|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+[,;)}\]]+|[A-Z]\w*<.*>[,;)]*|![A-Za-z_]\w*[,;)]+|:[a-z_]+|[({&|\[].*", re.S)
_WORD_END = re.compile(r"[ \t]*(?:#[^\n]*)?(?:[\r\n]|$)")
_PATH = re.compile(r"/|~|[A-Za-z]:[\\/]")


def _real(value: str, keylike: bool) -> bool:
    if not value.strip() or _TEMPLATE.fullmatch(value) or _TEMPLATE.fullmatch(value.rstrip("`'\"),;.")) or value.rstrip(",;)").lower() in _EMPTY:
        return False
    if value.isdigit() and len(value) < 4:
        return False
    if keylike:
        return len(value) >= 6 and not re.search(r"\s", value) and (len(value) >= 16 or any(c.isdigit() for c in value))
    return True


def _bare(text: str, m: re.Match, v: re.Match) -> bool:
    value, sep, keylike = v["v"], v["sep"].strip(), bool(m["key"])
    ends_line = _WORD_END.match(text, v.end()) is not None
    if _OPEN.match(value):
        return False
    if m.group().isupper() and (v["sep"] == "=" or (sep == ":" and ends_line and value[0] not in "{[(&|>")):
        # a shell or compose line: the rest is the value, a common word included
        return value.lower() in ("password", "secret", "token") or _real(value, keylike and len(value) < 8)
    if not _real(value, keylike) or _CODE.fullmatch(value):
        return False
    if re.fullmatch(r"[A-Za-z_$]+[,;)}\]]*", value):
        # a plain word is a value in YAML when it ends the line, in key=word when nothing is attached, else a variable
        return (not keylike and re.fullmatch(r"[A-Z]?[a-z]{2,}", value) is not None
                and ((sep == ":" and ends_line) or (v["sep"] == "=" and text[v.end():v.end() + 1] in ("", " ", "\r", "\n"))))
    return len(value.strip("`*.,;:)}]")) >= 4


def field_name(node: dict, key) -> str:
    """The name that describes node[key]: {"name": "DB_PASSWORD", "value": ...} carries it beside the value."""
    if key in ("value", "Value"):
        key = next((node[k] for k in ("name", "key", "Name", "Key") if k in node), None)
    return key if isinstance(key, str) else ""


def _counter(m: re.Match, lead: str) -> bool:
    return m.group().lower().startswith("token") and _NOT_SECRET.search(lead) is not None


def is_secret_field(key: str, value: str) -> bool:
    """A structured field whose name says that its value is a credential."""
    last = None
    for last in _KEY.finditer(key):
        pass
    if last is None or last.end() != len(key) or _counter(last, key[:last.start()]) or (key.upper() in ("PWD", "OLDPWD") and _PATH.match(value)):
        return False
    return _real(value, bool(last["key"]))


def _after(text: str, m: re.Match) -> tuple[int, int] | None:
    end, keylike = m.end(), bool(m["key"])
    lead = text[max(0, m.start() - 80):m.start()]
    if _counter(m, lead):
        return None
    opened = re.search(r"[\"'][\w.\-]*$", lead)
    if opened and (v := _WHOLE.match(text, end)) and v.end() < len(text) and text[v.end()] == lead[opened.start()]:
        ok = _bare(text, m, v) or (" " in v["v"] and _real(v["v"], keylike))
    elif v := _QUOTED.match(text, end):
        ok = not (m.group() == "PWD" and _PATH.match(v["v"])) and _real(v["v"], keylike)
    elif v := _LITERAL.match(text, end):
        ok = _real(v["v"], keylike)
    elif v := _BLOCK.match(text, end):
        ok = True
    elif v := _BARE.match(text, end):
        folder = m.group() == "PWD" and re.search(r"(?:^|\W)(?:OLD)?$", lead) and _PATH.match(v["v"])
        ok = not folder and _bare(text, m, v)
    elif v := _PROSE.match(text, end):
        ok = not keylike and re.search(r"\d", v["v"]) and _real(v["v"], keylike)
    elif re.search(r"<[\w:.\-]*$", lead) and (v := _XML.match(text, end)):
        ok = _real(v["v"], keylike)
    elif _FLAG_LEAD.search(lead) and (v := _FLAG.match(text, end)):
        ok = _real(v[_group(v)], keylike)
    elif _ATTR_LEAD.search(lead) and (v := _ATTR.match(text, end)):
        ok = _real(v[_group(v)], keylike)
    elif _CALL_LEAD.search(lead) and (v := _CALL.match(text, end)):
        ok = _real(v["v"], keylike)
    else:
        return None
    return v.span(_group(v)) if ok else None


def _group(m: re.Match) -> str:
    return "w" if m.groupdict().get("w") is not None else "v"


def find(text: str) -> Iterator[Detection]:
    def hit(span: tuple[int, int]) -> Detection:
        return Detection(*span, "SECRET", 0.9)

    pos = 0
    while m := _KEY.search(text, pos):
        found = _after(text, m)
        pos = found[1] if found else m.end()
        if found:
            yield hit(found)
            # a plan or diff shows the old value, then the new one
            if new := _CHANGE.match(text, pos):
                yield hit(new.span(_group(new)))
                pos = new.end()
    for rx in (_URL, _AUTH, _NETRC, _CURL, _SQL):
        for m in rx.finditer(text):
            if not _TEMPLATE.fullmatch(m[_group(m)]):
                yield hit(m.span(_group(m)))
