import pytest

from omit_guard.patterns import PatternDetector, iban_ok, luhn_ok, verhoeff_ok
from omit_guard.types import ENTITY_TYPES


def hits(text, *types):
    found = PatternDetector().detect(text, frozenset(types or ENTITY_TYPES))
    return [(text[d.start:d.end], d.entity_type) for d in found]


MUST = [
    ("mail jo.doe+x@example.co.uk now", "jo.doe+x@example.co.uk", "EMAIL_ADDRESS"),
    ("call +1 (415) 555-0132 today", "+1 (415) 555-0132", "PHONE_NUMBER"),
    ("card 4111 1111 1111 1111 ok", "4111 1111 1111 1111", "CREDIT_CARD"),
    ("iban GB82 WEST 1234 5698 7654 32", "GB82 WEST 1234 5698 7654 32", "IBAN_CODE"),
    ("host 192.168.1.10 up", "192.168.1.10", "IP_ADDRESS"),
    ("addr 2001:db8::1 up", "2001:db8::1", "IP_ADDRESS"),
    ("key AKIAIOSFODNN7EXAMPLE end", "AKIAIOSFODNN7EXAMPLE", "SECRET"),
    ("tok ghp_" + "a1B2" * 9 + " x", "ghp_" + "a1B2" * 9, "SECRET"),
    ("xoxb-1234567890-abcdefghij", "xoxb-1234567890-abcdefghij", "SECRET"),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2ln z", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2ln", "SECRET"),
    ("SSN 123-45-6789", "123-45-6789", "NATIONAL_ID"),
    ("social security 123456789", "123456789", "NATIONAL_ID"),
    ("aadhaar 2341 2341 2346 x", "2341 2341 2346", "NATIONAL_ID"),
    ("nino AB123456C", "AB123456C", "NATIONAL_ID"),
    ("PAN ABCDE1234F", "ABCDE1234F", "TAX_ID"),
    ("ph (415) 555-0132 x", "(415) 555-0132", "PHONE_NUMBER"),
    ("ph 415.555.0132 x", "415.555.0132", "PHONE_NUMBER"),
    ("phone: 4155550132", "4155550132", "PHONE_NUMBER"),
    ("mobile 04155550132", "04155550132", "PHONE_NUMBER"),
    ("ph 1-415-555-0132 x", "1-415-555-0132", "PHONE_NUMBER"),
    ("ph 020 7946 0958 x", "020 7946 0958", "PHONE_NUMBER"),
    ("ph (020) 7946 0958 x", "(020) 7946 0958", "PHONE_NUMBER"),
    ("ph 06 12 34 56 78 x", "06 12 34 56 78", "PHONE_NUMBER"),
    ("tel: 0044 20 7946 0958", "0044 20 7946 0958", "PHONE_NUMBER"),
    ("ph 415 555 0132 x", "415 555 0132", "PHONE_NUMBER"),
    ("key ASIAIOSFODNN7EXAMPLE end", "ASIAIOSFODNN7EXAMPLE", "SECRET"),
    ("k sk-ant-api03-" + "aB3_" * 8, "sk-ant-api03-" + "aB3_" * 8, "SECRET"),
    ("k sk-" + "aB3d" * 10, "sk-" + "aB3d" * 10, "SECRET"),
    ("k github_pat_" + "aB3_" * 6, "github_pat_" + "aB3_" * 6, "SECRET"),
    ("k glpat-" + "aB3_" * 5, "glpat-" + "aB3_" * 5, "SECRET"),
    ("k AIza" + "aB3_" * 8 + "xyz", "AIza" + "aB3_" * 8 + "xyz", "SECRET"),
    ("k sk_live_" + "aB3d" * 6, "sk_live_" + "aB3d" * 6, "SECRET"),
    ("k rk_live_" + "aB3d" * 6, "rk_live_" + "aB3d" * 6, "SECRET"),
    ("SSN is 123 45 6789", "123 45 6789", "NATIONAL_ID"),
]


@pytest.mark.parametrize("text,span,etype", MUST)
def test_must_match(text, span, etype):
    assert (span, etype) in hits(text)


MUST_NOT = [
    "order 4111 1111 1111 1112",
    "iban GB82 WEST 1234 5698 7654 33",
    "invoice 123456789 total",
    "ref 12345678901 shipped",
    "version 999.1.1.1 build",
    "AKIAshort", "ghp_short",
    "x = 123-45-67890",
    "ABCDE12345",
    "uses std::vector<int> and Foo::bar::baz",
    "call Foo::bar() then ::std::move(x)",
    "label a:b:c and 12:30:45 time",
    "id 2341 2341 2345 x",
    "nino BG123456A",
    "ph 1234 5698 7654 33",
]


@pytest.mark.parametrize("text", MUST_NOT)
def test_must_not_match(text):
    assert hits(text) == []


CODE = [
    "def f(a, b):\n    return a[0] + b[1] * 1000000000\n",
    "SELECT id FROM t WHERE n = 1234567890123;",
    "const re = /[A-Z]{5}[0-9]{4}[A-Z]/;  // regex literal",
    'port: 8080\ntimeout: 30\nretries: 3\n',
    "id 123e4567-e89b-12d3-a456-426614174000 ok",
    "0x7fff5fbff8c0 0xDEADBEEFCAFE BASE64 SGVsbG8gd29ybGQ=",
]


@pytest.mark.parametrize("text", CODE)
def test_source_and_config_not_flagged(text):
    assert hits(text) == []


def test_pem_block_is_one_secret():
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIB\nabc=\n-----END RSA PRIVATE KEY-----"
    assert hits("a\n" + pem + "\nb") == [(pem, "SECRET")]


def test_types_filter():
    assert hits("a@b.co 192.168.1.1", "IP_ADDRESS") == [("192.168.1.1", "IP_ADDRESS")]


def test_empty_and_huge_do_not_raise():
    assert PatternDetector().detect("", frozenset(ENTITY_TYPES)) == []
    for filler in ("a", "eyJ", "1", "a@", ":", "-----BEGIN A-----"):
        PatternDetector().detect(filler * (1_000_000 // len(filler)), frozenset(ENTITY_TYPES))


def test_overlap_resolved_longest_wins():
    out = PatternDetector().detect("AKIAIOSFODNN7EXAMPLE", frozenset(ENTITY_TYPES))
    assert hits("AKIAIOSFODNN7EXAMPLE") == [("AKIAIOSFODNN7EXAMPLE", "SECRET")]


KNOWN_LIMITS = [
    "4155550132",
    "415 5550132",
    "a@b.c",
    "user@localhost",
    "::1",
    "josé@example.com",
]


@pytest.mark.parametrize("text", KNOWN_LIMITS)
def test_known_limits_stay_undetected(text):
    assert hits(text) == []


@pytest.mark.parametrize("text", ["a@b.co " * 100000, "(1" * 500000], ids=["emails", "parens"])
def test_dense_input_is_fast(text):
    import time
    t0 = time.perf_counter()
    PatternDetector().detect(text, frozenset(ENTITY_TYPES))
    assert time.perf_counter() - t0 < 5


def test_sorted_and_non_overlapping():
    out = PatternDetector().detect("a@b.co 192.168.1.1 ABCDE1234F", frozenset(ENTITY_TYPES))
    assert [d.start for d in out] == sorted(d.start for d in out)
    assert all(a.end <= b.start for a, b in zip(out, out[1:]))


def test_checksums():
    assert luhn_ok("4111111111111111") and not luhn_ok("4111111111111112")
    assert iban_ok("GB82WEST12345698765432") and not iban_ok("GB82WEST12345698765433")
    assert verhoeff_ok("234123412346") and not verhoeff_ok("234123412345")


def test_email_on_non_public_and_punycode_domains():
    for host in ("example.invalid", "a.local", "a.corp", "a.internal", "mail.xn--p1ai"):
        assert hits(f"to a.b@{host} now", "EMAIL_ADDRESS") == [(f"a.b@{host}", "EMAIL_ADDRESS")]
