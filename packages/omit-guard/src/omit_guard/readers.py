import io
import os
import re
import stat
import urllib.parse
import urllib.request
import zipfile
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses
from html.parser import HTMLParser
from typing import Mapping
from xml.parsers import expat

from .errors import GuardError

MAX_BYTES = 1_000_000
OMITTED_NOTE = "[omit-guard: some content was not read]"
_ZIP_MEMBER_MAX = 10_000_000
_PDF_PAGES_MAX = 500
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]+://")
_KINDS = {".txt": "txt", ".md": "md", ".html": "html", ".htm": "html", ".eml": "eml",
          ".msg": "msg", ".docx": "docx", ".pdf": "pdf", ".csv": "csv"}
_NAME_HEADERS = ("From", "To", "Cc", "Reply-To")
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_BLOCK = frozenset({"p", "td", "th", "tr", "br", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6"})
_TEXT_ATTRS = frozenset({"title", "alt", "aria-label", "placeholder", "value", "srcdoc", "content"})
_DROPPED_DOCX = re.compile(r"^word/(header|footer|footnotes|endnotes|comments)[^/]*\.xml$")


def _unreadable() -> GuardError:
    return GuardError("GUARD_SOURCE_UNREADABLE")


def _unc(p: str) -> bool:
    return p.replace("/", "\\").startswith("\\\\")


def _resolve(source: str) -> str:
    if _unc(source):
        raise GuardError("GUARD_SOURCE_NOT_ALLOWED")
    if _SCHEME.match(source):
        u = urllib.parse.urlparse(source)
        if u.scheme.lower() != "file" or u.netloc not in ("", "localhost"):
            raise GuardError("GUARD_SOURCE_NOT_ALLOWED")
        source = urllib.request.url2pathname(urllib.parse.unquote(u.path))
        if _unc(source):
            raise GuardError("GUARD_SOURCE_NOT_ALLOWED")
    return source


def _inside(path: str, root: str) -> bool:
    a, b = os.path.normcase(path), os.path.normcase(root)
    try:
        return os.path.commonpath([a, b]) == b
    except ValueError:
        return False


def _allowed(path: str) -> bool:
    from .api import data_dir
    if _unc(path) and not re.match(r"^\\\\\?\\[A-Za-z]:\\", path.replace("/", "\\")):
        return False
    return not _inside(path, os.path.realpath(str(data_dir())))


def _load_bytes(source: str) -> tuple[bytes, str]:
    path = os.path.realpath(_resolve(source))
    if not _allowed(path):
        raise GuardError("GUARD_SOURCE_NOT_ALLOWED")
    with open(path, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise _unreadable()
        if st.st_size > MAX_BYTES:
            raise GuardError("GUARD_OVERSIZE")
        if os.path.normcase(os.path.realpath(path)) != os.path.normcase(path) or not _allowed(path):
            raise GuardError("GUARD_SOURCE_NOT_ALLOWED")
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise GuardError("GUARD_OVERSIZE")
    return data, _KINDS.get(os.path.splitext(path)[1].lower(), "txt")


def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
    if "\x00" in text:
        raise _unreadable()
    return text


class _Strip(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.omitted = False
        self._skip = 0

    def _attrs(self, attrs):
        if any(k in _TEXT_ATTRS and (v or "").strip() for k, v in attrs):
            self.omitted = True

    def handle_starttag(self, tag, attrs):
        self._attrs(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        if tag in _BLOCK:
            self.out.append("\n")

    def handle_startendtag(self, tag, attrs):
        self._attrs(attrs)
        if tag in _BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag in _BLOCK:
            self.out.append("\n")

    def handle_comment(self, data):
        if data.strip():
            self.omitted = True

    def unknown_decl(self, data):
        self.omitted = True

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)


def _html(text: str) -> tuple[str, bool]:
    p = _Strip()
    p.feed(text)
    p.close()
    if p._skip:
        p.omitted = True
    lines = (" ".join(line.split()) for line in "".join(p.out).split("\n"))
    return "\n".join(line for line in lines if line), p.omitted


def _refuse(*_):
    raise _unreadable()


def _docx_text(xml: bytes) -> str:
    out: list[str] = []
    in_t = False

    def start(name, attrs):
        nonlocal in_t
        if name == _W_NS + "t":
            in_t = True
        elif name == _W_NS + "tab":
            out.append("\t")
        elif name == _W_NS + "br":
            out.append("\n")

    def end(name):
        nonlocal in_t
        if name == _W_NS + "t":
            in_t = False
        elif name == _W_NS + "p":
            out.append("\n")

    def chars(data):
        if in_t:
            out.append(data)

    p = expat.ParserCreate(namespace_separator="}")
    p.StartDoctypeDeclHandler = _refuse
    p.EntityDeclHandler = _refuse
    p.StartElementHandler = start
    p.EndElementHandler = end
    p.CharacterDataHandler = chars
    p.Parse(xml, True)
    return "".join(out)


def _docx(data: bytes) -> tuple[str, bool]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        omitted = any(_DROPPED_DOCX.match(n) for n in z.namelist())
        info = z.getinfo("word/document.xml")
        if info.file_size > _ZIP_MEMBER_MAX:
            raise GuardError("GUARD_OVERSIZE")
        with z.open(info) as f:
            xml = f.read(_ZIP_MEMBER_MAX + 1)
    if len(xml) > _ZIP_MEMBER_MAX:
        raise GuardError("GUARD_OVERSIZE")
    return _docx_text(xml), omitted


def _pdf(data: bytes) -> str:
    import pypdfium2
    doc = pypdfium2.PdfDocument(data)
    try:
        out = []
        for i in range(min(len(doc), _PDF_PAGES_MAX)):
            out.append(doc[i].get_textpage().get_text_range())
            if sum(map(len, out)) > MAX_BYTES:
                raise GuardError("GUARD_OVERSIZE")
        return "\n".join(out)
    finally:
        doc.close()


def structural_names(headers: Mapping[str, str]) -> list[str]:
    names: list[str] = []
    for h in _NAME_HEADERS:
        v = headers.get(h)
        if v:
            for display, _addr in getaddresses([v]):
                display = display.strip()
                if len(display) > 1 and display not in names:
                    names.append(display)
    return names


def _compose(headers: Mapping[str, str], subject: str, date: str, body: str) -> tuple[str, list[str]]:
    lines = [f"{h}: {headers[h]}" for h in _NAME_HEADERS if headers.get(h)]
    if subject:
        lines.append(f"Subject: {subject}")
    if date:
        lines.append(f"Date: {date}")
    return "\n".join(lines) + "\n\n" + body, structural_names(headers)


def _eml(data: bytes) -> tuple[str, list[str], bool]:
    msg = BytesParser(policy=policy.default).parsebytes(data)
    headers = {h: " ".join(str(msg[h]).split()) for h in _NAME_HEADERS if msg[h] is not None}
    part = msg.get_body(preferencelist=("plain", "html"))
    body, omitted = "", False
    if part is not None:
        body = part.get_content()
        if part.get_content_type() == "text/html":
            body, omitted = _html(body)
    for p in msg.walk():
        if not p.is_multipart() and (p.get_content_disposition() == "attachment"
                                     or p.get_content_maintype() != "text"):
            omitted = True
    text, names = _compose(headers, " ".join(str(msg["Subject"] or "").split()),
                           " ".join(str(msg["Date"] or "").split()), body)
    return text, names, omitted


def _msg(data: bytes) -> tuple[str, list[str], bool]:
    import extract_msg
    m = extract_msg.Message(io.BytesIO(data))
    try:
        headers = {"From": m.sender or "", "To": m.to or "", "Cc": m.cc or ""}
        text, names = _compose(headers, m.subject or "", str(m.date or ""), m.body or "")
        return text, names, bool(m.attachments)
    finally:
        m.close()


def _spans(text: str, names: list[str]) -> list[tuple[int, int]]:
    found: set[tuple[int, int]] = set()
    for name in names:
        rx = re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, name.split())) + r"(?!\w)", re.IGNORECASE)
        found.update(m.span() for m in rx.finditer(text))
    return sorted(found)


def load(source: str) -> tuple[str, str, str, list[tuple[int, int]]]:
    try:
        data, kind = _load_bytes(source)
        names: list[str] = []
        omitted = False
        if kind == "html":
            text, omitted = _html(_decode(data))
        elif kind == "eml":
            text, names, omitted = _eml(data)
        elif kind == "msg":
            text, names, omitted = _msg(data)
        elif kind == "docx":
            text, omitted = _docx(data)
        elif kind == "pdf":
            text = _pdf(data)
        else:
            text = _decode(data)
        spans = _spans(text, names)
        if omitted:
            text += "\n" + OMITTED_NOTE
        if len(text.encode("utf-8", "replace")) > MAX_BYTES:
            raise GuardError("GUARD_OVERSIZE")
        kb = len(data) // 1000
        return text, kind, f"{kind} source ({kb} KB)" if kb else f"{kind} source", spans
    except GuardError:
        raise
    except Exception:
        raise _unreadable() from None


def read_source(source: str) -> tuple[str, str, str]:
    text, kind, label, _ = load(source)
    return text, kind, label
