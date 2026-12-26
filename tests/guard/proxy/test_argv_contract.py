import pytest

from omit_guard.proxy import ProxyOptions, main, parse_argv


def test_parse_url_argv():
    got = parse_argv(["--host", "antigravity", "--url", "https://example.test/mcp", "--header-env", "Authorization=AUTH_TOKEN"])
    assert got == ProxyOptions("antigravity", None, "https://example.test/mcp", (("Authorization", "AUTH_TOKEN"),))


def test_parse_stdio_argv():
    got = parse_argv(["--host", "codex", "--", "node", "srv.js", "--host", "child"])
    assert got.command == ("node", "srv.js", "--host", "child") and got.url is None


@pytest.mark.parametrize("argv", [
    ["--", "node"], ["--host", "x"], ["--host", "../x", "--", "node"],
    ["--host", "x", "--url", "https://e.test", "--", "node"],
    ["--host", "x", "--url", "https://e.test", "--header-env", "Cookie=X"],
    ["--host", "x", "--url", "https://e.test", "--header-env", "X=BAD-NAME"],
    ["--host", "x", "--url", "https://e.test", "--header-env", "Bad Header=X"],
    ["--host", "x", "--url", "https://e.test", "--header-env", "X=ONE", "--header-env", "x=TWO"],
    ["--host", "x", "--header-env", "X=VALUE", "--", "node"],
])
def test_bad_argv_uses_one_fixed_error(argv, capsys):
    assert main(argv) == 2
    assert capsys.readouterr().err == "GUARD_BAD_ARGUMENT\n"
