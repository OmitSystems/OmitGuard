def make_found(host, name, kind, state, path, *, reason=None):
    from omit_guard.wrap.types import Found, Server

    server = None
    if state != "unreadable" and kind in ("stdio", "url"):
        server = Server(host=host, path=path, name=name, kind=kind, scope="data",
                        entry={}, writable=True, original_entry_bytes="")
    path.write_bytes(b"original")
    return Found(server=server, host=host, path=path, scope="data", name=name,
                 kind=kind, state=state, reason=reason)


def test_escape_strips_controls_and_reprs_other_nonprintable():
    from omit_guard.setup_flow import escape

    assert escape("a\x00\x1b\x85b\u200b") == "ab\\u200b"
    assert escape("printable-name") == "printable-name"


def test_check_is_read_only_and_declined_does_not_fail(monkeypatch, tmp_path):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_check

    wrapped = make_found("claude-code", "data", "stdio", "wrapped", tmp_path / "one.json")
    declined = make_found("codex", "other", "stdio", "declined", tmp_path / "two.toml")
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: [wrapped, declined])
    monkeypatch.setattr(setup_flow, "_edit_found", lambda *args: (_ for _ in ()).throw(AssertionError("edit")), raising=False)
    assert run_check([]) == 0


def test_unwrapped_and_unreadable_each_exit_one(monkeypatch, tmp_path):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_check

    for state in ("unwrapped", "unreadable"):
        monkeypatch.setattr(setup_flow, "discover", lambda home, cwd, state=state: [make_found("codex", "data", "stdio", state, tmp_path / "config")])
        assert run_check([]) == 1


def test_unparsable_scope_exits_one_and_never_writes(monkeypatch, tmp_path, capsys):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_check

    found = make_found("claude-code", "data", "unknown", "unwrapped", tmp_path / "bad.json", reason="unwrappable here")
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: [found])
    assert run_check([]) == 1
    assert "unwrappable here" in capsys.readouterr().out and found.path.read_bytes() == b"original"


def test_hermes_only_check_reports_unsupported_without_discovery(monkeypatch, capsys):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_check

    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: (_ for _ in ()).throw(AssertionError("discovery")))
    assert run_check(["hermes"]) == 0
    assert capsys.readouterr().out == "hermes: setup wrap not supported in v1\n"


def test_url_never_prints_strong_and_duplicate_copies_are_bypasses(monkeypatch, tmp_path, capsys):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_check

    copies = [make_found("antigravity", "data", "url", "wrapped", tmp_path / "one.json"), make_found("antigravity", "data", "url", "wrapped", tmp_path / "two.json")]
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: copies)
    assert run_check([]) == 0
    out = capsys.readouterr().out
    assert "data: wrapped, Unverified, URL wrap is Unverified" in out
    assert "Strong" not in out and "possible bypass" in out
    assert not any(line.strip().startswith("mcp:") for line in out.splitlines())


def test_declined_and_own_servers_are_never_called_strong(tmp_path):
    from omit_guard.setup_flow import verdict_for

    declined = make_found("claude-code", "data", "stdio", "declined", tmp_path / "one.json")
    own = make_found("claude-code", "guard", "stdio", "own", tmp_path / "two.json")
    assert verdict_for(declined) == "data: declined, not wrapped, hook only, Advisory"
    assert verdict_for(own) == "guard: own server"


def test_url_wrap_forms_are_unverified(tmp_path):
    from dataclasses import replace

    from omit_guard.setup_flow import verdict_for

    base = make_found("claude-code", "data", "stdio", "wrapped", tmp_path / "one.json")

    def verdict(command, *args):
        server = replace(base.server, entry={"command": command, "args": list(args)})
        return verdict_for(replace(base, server=server))

    url = ["--host", "claude-code", "--url", "https://e.test/mcp"]
    assert "Unverified" in verdict("omit-guard", "proxy", *url)
    assert "Unverified" in verdict("python", "-P", "-m", "omit_guard.proxy", *url)
    assert "Unverified" in verdict("python", "-m", "omit_guard.proxy", *url)
    assert verdict("omit-guard", "proxy", "--host", "claude-code", "--", "node", "--url", "x") == "data: wrapped, Strong"
