import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "guard"


def test_documented_commands_exist_and_url_is_never_strong():
    text = (DOCS / "install-claude-code.md").read_text(encoding="utf-8") + (DOCS / "install-any-mcp-host.md").read_text(encoding="utf-8")
    for command in ("uvx omit-guard install claude-code", "omit-guard setup --check", "omit-guard unwrap --host claude-code --all", "omit-guard proxy --host NAME --url URL --header-env HEADER=ENVVAR"):
        assert command in text
    for line in text.splitlines():
        if "URL" in line and "wrapped" in line:
            assert "Strong" not in line


def test_tls_limit_and_shared_block_are_exact():
    required = "URL wrapped servers are Unverified. TLS verification cannot be disabled; TLS-inspecting networks can produce `GUARD_TLS_ERROR`, and v1 has no custom CA or workaround."
    assert required in (DOCS / "limits.md").read_text(encoding="utf-8")
    for page in DOCS.glob("install-*.md"):
        assert required in page.read_text(encoding="utf-8")


def test_documented_verdicts_do_not_exceed_gate_or_status_rows():
    from omit_guard.gate import gate_for
    assert gate_for("codex")["mcp"] == "Unverified"
    assert gate_for("copilot-cli")["mcp"] == "Unverified"
    assert gate_for("antigravity")["mcp"] == "Advisory"
    status = (DOCS / "status-wording.md").read_text(encoding="utf-8")
    assert "wrapped-url-server" not in status
