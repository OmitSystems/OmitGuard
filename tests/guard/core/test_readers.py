import os
import sys
import zipfile

import pytest

K = "k" * 16


def fetch(*a, **k):
    from omit_guard.api import fetch as f
    return f(*a, **k)


def raises_code():
    from omit_guard.errors import GuardError
    return pytest.raises(GuardError)


@pytest.fixture(autouse=True)
def _data_dir(guard_env, tmp_path, monkeypatch):
    from omit_guard import names
    data = tmp_path / "data"
    data.mkdir()
    (data / "names.json").write_text('{"enabled": false}')
    monkeypatch.setenv("OMIT_DATA_DIR", str(data))
    names._reset_cache()


def write(tmp_path, name, data):
    p = tmp_path / "src" / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(data.encode() if isinstance(data, str) else data)
    return p


def make_docx(tmp_path, text):
    p = tmp_path / "src" / "a.docx"
    p.parent.mkdir(exist_ok=True)
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    return p


def test_txt_md_csv_roundtrip_redacted(tmp_path):
    for name in ("a.txt", "a.md", "a.csv"):
        r = fetch(str(write(tmp_path, name, "mail ann@ex.com\n")), session_key=K)
        assert r.text == "mail <EMAIL_ADDRESS_1>\n" and r.kind == name.split(".")[1]


def test_html_stripped_with_stdlib(tmp_path):
    r = fetch(str(write(tmp_path, "a.html", "<html><script>var x=1</script><p>Hi <b>ann@ex.com</b></p><style>p{}</style></html>")), session_key=K)
    assert "<p>" not in r.text and "var x" not in r.text and "<EMAIL_ADDRESS_1>" in r.text


def test_eml_display_names_redacted_structurally_with_names_off(tmp_path):
    eml = "From: Jane Roe <jr@ex.com>\r\nTo: \"Bob Lee\" <bl@ex.com>\r\nCc: Cy Dee <cd@ex.com>\r\nReply-To: Eve Fay <ef@ex.com>\r\nSubject: hi\r\n\r\nbody\r\n"
    r = fetch(str(write(tmp_path, "m.eml", eml)), session_key=K)
    for n in ("Jane Roe", "Bob Lee", "Cy Dee", "Eve Fay", "jr@ex.com"):
        assert n not in r.text
    assert r.counts["PERSON"] == 4 and r.text.count("<PERSON_") == 4 and "Reply-To: <PERSON_4>" in r.text


def test_eml_display_name_in_body_redacted_and_counts_match(tmp_path):
    eml = "From: Jane Roe <jr@ex.com>\r\nSubject: hi\r\n\r\nThanks, Jane Roe here. Jane Roe.\r\n"
    r = fetch(str(write(tmp_path, "m.eml", eml)), session_key=K)
    assert "Jane Roe" not in r.text and r.counts["PERSON"] == 3 and r.counts["EMAIL_ADDRESS"] == 1


def test_eml_other_headers_dropped(tmp_path):
    r = fetch(str(write(tmp_path, "m.eml", "From: A B <a@ex.com>\r\nX-Secret: zzz\r\nSubject: s\r\n\r\nb")), session_key=K)
    assert "X-Secret" not in r.text and "Subject: s" in r.text


def test_data_dir_is_refused_including_dotdot(tmp_path):
    from omit_guard.api import data_dir
    inside = data_dir() / "guard.db"
    inside.write_bytes(b"x")
    with raises_code() as e:
        fetch(str(inside), session_key=K)
    assert e.value.code == "GUARD_SOURCE_NOT_ALLOWED"
    with raises_code() as e:
        fetch(str(data_dir() / ".." / data_dir().name / "guard.db"), session_key=K)
    assert e.value.code == "GUARD_SOURCE_NOT_ALLOWED"


def test_data_dir_refused_through_symlink(tmp_path):
    from omit_guard.api import data_dir
    (data_dir() / "guard.db").write_bytes(b"x")
    link = tmp_path / "link.txt"
    try:
        os.symlink(data_dir() / "guard.db", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with raises_code() as e:
        fetch(str(link), session_key=K)
    assert e.value.code == "GUARD_SOURCE_NOT_ALLOWED"


def test_docx_text_via_zipfile(tmp_path):
    r = fetch(str(make_docx(tmp_path, "Call 4111 1111 1111 1111")), session_key=K)
    assert "<CREDIT_CARD_1>" in r.text and r.kind == "docx"


def test_docx_zip_bomb_refused(tmp_path):
    p = tmp_path / "src" / "bomb.docx"
    p.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"A" * 20_000_000)
    with raises_code() as e:
        fetch(str(p), session_key=K)
    assert e.value.code == "GUARD_OVERSIZE"


def test_docx_entity_declaration_refused(tmp_path):
    p = tmp_path / "src" / "x.docx"
    p.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", '<!DOCTYPE d [<!ENTITY a "bbbb">]><d>&a;</d>')
    with raises_code() as e:
        fetch(str(p), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_source_label_has_no_filename(tmp_path):
    p = write(tmp_path, "john.smith.payroll.txt", "x")
    r = fetch(str(p), session_key=K)
    assert "john" not in r.source_label.lower() and "payroll" not in r.source_label and str(tmp_path) not in r.source_label


@pytest.mark.parametrize("src", ["http://ex.com/a", "https://ex.com", "ftp://h/x", "\\\\srv\\share\\a.txt", "//srv/share/a.txt", "s3://b/k", "file://srv/share/a.txt"])
def test_not_allowed_sources(src):
    with raises_code() as e:
        fetch(src, session_key=K)
    assert e.value.code == "GUARD_SOURCE_NOT_ALLOWED"


def test_oversize(tmp_path):
    with raises_code() as e:
        fetch(str(write(tmp_path, "b.txt", "a" * 1_000_001)), session_key=K)
    assert e.value.code == "GUARD_OVERSIZE"


def test_original_byte_identical_and_no_sibling_files(tmp_path):
    p = write(tmp_path, "a.txt", "ann@ex.com")
    before = (p.read_bytes(), p.stat().st_mtime_ns, sorted(os.listdir(p.parent)))
    fetch(str(p), session_key=K)
    assert (p.read_bytes(), p.stat().st_mtime_ns, sorted(os.listdir(p.parent))) == before


def test_parser_error_carries_code_not_content(tmp_path, capsys):
    p = write(tmp_path, "bad.docx", "SEEDED-ann@ex.com not a zip")
    with raises_code() as e:
        fetch(str(p), session_key=K)
    out = capsys.readouterr()
    assert e.value.code == "GUARD_SOURCE_UNREADABLE" and "SEEDED" not in repr(e.value) + out.out + out.err and e.value.__cause__ is None


def test_missing_file_is_unreadable():
    with raises_code() as e:
        fetch("C:/nope/none.txt", session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_directory_is_unreadable(tmp_path):
    with raises_code() as e:
        fetch(str(tmp_path), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_msg_without_extra_is_unreadable_not_raw(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "extract_msg", None)
    with raises_code() as e:
        fetch(str(write(tmp_path, "a.msg", "ann@ex.com")), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_pdf_without_extractor_is_unreadable_not_raw(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdfium2", None)
    with raises_code() as e:
        fetch(str(write(tmp_path, "a.pdf", "ann@ex.com")), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_extract_msg_never_imported_at_module_level():
    import subprocess
    code = "import sys, omit_guard.readers; assert 'extract_msg' not in sys.modules"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    assert subprocess.run([sys.executable, "-c", code], env=env).returncode == 0


def test_unknown_extension_treated_as_txt(tmp_path):
    assert fetch(str(write(tmp_path, "a.log", "ann@ex.com")), session_key=K).kind == "txt"


def test_utf16_txt_and_csv_redacted_never_nul(tmp_path):
    for name in ("u.txt", "u.csv"):
        r = fetch(str(write(tmp_path, name, "mail ann@ex.com\n".encode("utf-16"))), session_key=K)
        assert "<EMAIL_ADDRESS_1>" in r.text and "\x00" not in r.text and "ann@" not in r.text


def test_utf16_be_bom(tmp_path):
    data = b"\xfe\xff" + "mail ann@ex.com".encode("utf-16-be")
    assert "<EMAIL_ADDRESS_1>" in fetch(str(write(tmp_path, "u.txt", data)), session_key=K).text


def test_nul_text_fails_closed(tmp_path):
    with raises_code() as e:
        fetch(str(write(tmp_path, "n.txt", "a\x00b ann@ex.com".encode())), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"
    with raises_code() as e:
        fetch(str(write(tmp_path, "n2.txt", "ann@ex.com".encode("utf-16-le"))), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


@pytest.mark.parametrize("src", ["file:////srv/share/a.txt", "\\/srv/share/a.txt", "/\\srv/share/a.txt", "\\\\?\\UNC\\srv\\share\\a.txt"])
def test_unc_variants_refused_without_filesystem_access(src, monkeypatch):
    import builtins

    def trap(real):
        def f(p, *a, **k):
            assert not str(p).replace("/", "\\").startswith("\\\\"), "UNC touched"
            return real(p, *a, **k)
        return f

    monkeypatch.setattr(os, "stat", trap(os.stat))
    monkeypatch.setattr(os.path, "realpath", trap(os.path.realpath))
    monkeypatch.setattr(builtins, "open", trap(builtins.open))
    with raises_code() as e:
        fetch(src, session_key=K)
    assert e.value.code == "GUARD_SOURCE_NOT_ALLOWED"


def test_docx_utf16_entity_refused(tmp_path):
    p = tmp_path / "src" / "u.docx"
    p.parent.mkdir(exist_ok=True)
    xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "bbbb">]><d>&a;</d>'.encode("utf-16")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", xml)
    with raises_code() as e:
        fetch(str(p), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_docx_bad_declared_encoding_refused(tmp_path):
    p = tmp_path / "src" / "b.docx"
    p.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", b'<?xml version="1.0" encoding="UTF-8"?><d>\xff\xfe</d>')
    with raises_code() as e:
        fetch(str(p), session_key=K)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_eml_names_case_insensitive_whitespace_and_boundaries(tmp_path):
    # "Roe, Jane" ordering is a documented limit and is not matched.
    eml = "From: Al Roe <a@ex.com>\r\nSubject: hi\r\n\r\nAlso al  roe and AL ROE met.\r\n"
    r = fetch(str(write(tmp_path, "m.eml", eml)), session_key=K)
    assert "Also" in r.text and "al  roe" not in r.text and "AL ROE" not in r.text
    assert r.counts["PERSON"] == 3


def test_eml_lookalike_display_name(tmp_path):
    eml = 'From: "<PERSON_1>" <x@ex.com>\r\nSubject: hi\r\n\r\nbody\r\n'
    r = fetch(str(write(tmp_path, "m.eml", eml)), session_key=K)
    assert "x@ex.com" not in r.text and r.counts["PERSON"] == 1 and "LITERAL" not in r.text


def test_eml_with_names_on_fake(fake_names, tmp_path):
    eml = "From: Jane Roe <jr@ex.com>\r\nSubject: hi\r\n\r\nJohn Smith and Jane Roe\r\n"
    r = fetch(str(write(tmp_path, "m.eml", eml)), session_key=K)
    assert "Jane Roe" not in r.text and "John Smith" not in r.text


def test_html_blocks_do_not_glue(tmp_path):
    r = fetch(str(write(tmp_path, "t.html", "<table><tr><td>ann</td><td>bob</td></tr></table><p>x</p><p>y</p>")), session_key=K)
    assert r.text.split("\n") == ["ann", "bob", "x", "y"]


def test_docx_paragraphs_and_tabs_separated(tmp_path):
    p = tmp_path / "src" / "p.docx"
    p.parent.mkdir(exist_ok=True)
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>aa</w:t><w:tab/><w:t>bb</w:t></w:r></w:p><w:p><w:r><w:t>cc</w:t></w:r></w:p></w:body></w:document>')
    assert fetch(str(p), session_key=K).text.startswith("aa\tbb\ncc")


def test_omission_note_for_dropped_content(tmp_path):
    from omit_guard.readers import OMITTED_NOTE
    assert OMITTED_NOTE == "[omit-guard: some content was not read]"
    eml = ("From: A B <a@ex.com>\r\nSubject: s\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=zz\r\n\r\n"
           "--zz\r\nContent-Type: text/plain\r\n\r\nbody\r\n--zz\r\nContent-Type: application/pdf\r\n"
           "Content-Disposition: attachment; filename=SECRETNAME.pdf\r\n\r\nSECRETBYTES\r\n--zz--\r\n")
    r = fetch(str(write(tmp_path, "a.eml", eml)), session_key=K)
    assert r.text.endswith(OMITTED_NOTE) and "SECRET" not in r.text
    r = fetch(str(write(tmp_path, "c.html", "<p>hi</p><!-- SECRETCOMMENT -->")), session_key=K)
    assert r.text.endswith(OMITTED_NOTE) and "SECRET" not in r.text
    p = tmp_path / "src" / "h.docx"
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>x</w:t></w:r></w:p></w:body></w:document>')
        z.writestr("word/header1.xml", "SECRETHEADER")
    r = fetch(str(p), session_key=K)
    assert r.text.endswith(OMITTED_NOTE) and "SECRET" not in r.text
    assert OMITTED_NOTE not in fetch(str(write(tmp_path, "plain.txt", "x")), session_key=K).text


def test_html_note_not_on_plain_attributes(tmp_path):
    from omit_guard.readers import OMITTED_NOTE
    r = fetch(str(write(tmp_path, "p.html", '<div class="a" id="b"><a href="http://x">hi</a><img src="i.png" alt=""><!-- --></div>')), session_key=K)
    assert OMITTED_NOTE not in r.text


@pytest.mark.parametrize("page", [
    '<p>hi</p><img alt="SECRETALT">',
    '<p>hi</p><!-- SECRETCOMMENT -->',
    '<p>hi</p><input placeholder="SECRETPH" title="SECRETT">',
    '<p>hi</p><![CDATA[ SECRETCDATA ]]>',
    '<p>hi</p><script>SECRETSCRIPT',
])
def test_html_note_once_when_text_dropped(tmp_path, page):
    from omit_guard.readers import OMITTED_NOTE
    r = fetch(str(write(tmp_path, "d.html", page)), session_key=K)
    assert r.text.count(OMITTED_NOTE) == 1 and "SECRET" not in r.text


def test_overlapping_header_names_are_both_covered():
    from omit_guard import readers

    text = "Anna Maria Lopez wrote"
    spans = readers._spans(text, ["Anna Maria", "Maria Lopez"])
    assert min(a for a, _ in spans) == 0 and max(b for _, b in spans) == len("Anna Maria Lopez")
