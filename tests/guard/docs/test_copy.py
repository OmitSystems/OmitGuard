import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs" / "guard"
VERIF = ROOT / "docs" / "verification"
HOSTS = ["hermes", "claude-code", "claude-desktop", "codex", "copilot-cli", "antigravity", "any-mcp-host"]
SUBCOMMANDS = {"setup", "install", "unwrap", "hook", "names", "trace", "sessions", "session", "policy", "status", "init", "proxy", "serve"}
RANK = {"Unverified": 0, "Advisory": 1, "Strong": 2}
REQUIRED_LINES = [
    "Agent Guard redacts detected values, not all sensitive data.",
    "Postal addresses and usernames are not detected in v1.",
    'Passwords and keys are found by a known token format, or by a name beside the value, such as `DB_PASSWORD=`, `"password":` or `user:pass@host`. A password with no such name near it is not detected, and neither is one held in a list or a nested object below the name, such as `"password": ["x"]` inside text, a short flag such as `mysql -pX`, a `Cookie:` header, or a name and value with another field between them. In source code, a value that looks like a variable or a call stays readable, and a label such as `password: "Enter it here"` can be hidden.',
    "Names are found by an imperfect English model (spaCy `md`) and non-English names are not covered. Email header display names are redacted only when a .eml or .msg file is read through `guard_fetch`, not for mail that reaches the model through hooks or the proxy.",
    "What you type in the prompt box is not protected. Agent Guard covers tool and file content only.",
    "Pictures and recordings are not read. The Claude Code hook passes images, PDF files and audio to the model unredacted, image pixels and PDF text included. An MCP server wrapped by `omit-guard proxy` has its non-text parts replaced with a note.",
    "`omit-guard trace` is hygiene, not a security boundary. On a host where the agent has a shell, a compromised agent can read the original file or the store.",
    "On first run, `omit-guard setup` downloads the names model once from github.com after you answer y/N, showing the URL and size. Servers, hooks and the proxy never download. Air-gapped: `omit-guard names install --from WHEEL`.",
    "Until the model is installed, names are `missing` and every call fails closed with `GUARD_NAMES_MODEL_MISSING`.",
    "URL wrapped servers are Unverified. TLS verification cannot be disabled; TLS-inspecting networks can produce `GUARD_TLS_ERROR`, and v1 has no custom CA or workaround.",
]


def read(path):
    return pathlib.Path(path).read_text(encoding="utf-8")


def all_text():
    return "\n".join(read(p) for p in sorted(DOCS.glob("*.md")))


def pages():
    return [(h, read(DOCS / f"install-{h}.md")) for h in HOSTS]


def verdict(host, surface):
    f = VERIF / f"{host}.md"
    if not f.exists():
        return None
    m = re.search(rf"^Gate {surface}: (Strong|Advisory|Unverified)\s*$", read(f), re.M)
    return m.group(1) if m else None


def table_rows():
    rows = []
    for line in read(DOCS / "status-wording.md").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[0] not in ("Host", "---"):
            rows.append(tuple(cells))
    return rows


def test_every_host_has_an_install_page():
    for h in HOSTS:
        assert (DOCS / f"install-{h}.md").exists()


def test_limits_block_contains_each_required_line_verbatim():
    text = read(DOCS / "limits.md")
    for line in REQUIRED_LINES:
        assert line in text


def test_every_install_page_includes_limits_block_verbatim():
    block = "\n".join("- " + line for line in REQUIRED_LINES) + "\n"
    for h, text in pages():
        assert block in text, h
        assert block in read(DOCS / "README.md")


def test_limits_come_after_first_use_steps_but_pages_state_fresh_install_first():
    for h, text in pages():
        assert text.index("## 1. Fresh-install behaviour") < text.index("## 4. First run") < text.index("## 6. Verify") < text.index("## Limits")


def test_no_em_dash_en_dash_or_arrow_anywhere_in_docs_guard():
    text = all_text() + "\n".join(read(p) for p in DOCS.glob("*.json")) + read(ROOT / "packages/omit-guard/NOTICE")
    assert not re.search("[\u2013\u2014\u2192\u2190\u21d2]|->|=>", text)


def test_no_host_row_says_strong_without_a_passing_verification_file():
    for host, _, surface, word in table_rows():
        if host == "any-mcp-host":
            continue
        v = verdict(host, surface)
        if word == "Strong":
            assert v == "Strong", (host, surface)


def test_no_row_exceeds_its_verification_verdict():
    for host, _, surface, word in table_rows():
        v = verdict(host, surface)
        if host == "any-mcp-host":
            continue
        if v is None:
            assert word in ("Unverified", "Advisory"), (host, surface)
            assert host == "claude-desktop" or word == "Unverified"
        else:
            assert RANK[word] <= RANK[v], (host, surface)


def test_table_covers_every_host_with_a_verification_file():
    present = {h for h in HOSTS if (VERIF / f"{h}.md").exists()}
    assert present <= {h for h, *_ in table_rows()}


def test_proxy_row_scopes_strong_to_wrapped_stdio_only():
    rows = [r for r in table_rows() if r[0] == "any-mcp-host"]
    assert len(rows) == 1
    assert rows[0] == ("any-mcp-host", "omit-guard stdio proxy", "wrapped-stdio-server",
                       "Strong for the wrapped stdio server only")


def test_gate_rows_never_exceed_verification_files():
    from omit_guard.gate import GATE

    for host, row in GATE.items():
        for surface in ("mcp", "builtin"):
            v = verdict(host, surface)
            if v is not None:
                assert row[surface] == v, (host, surface)


def test_sizes_are_decimal_mb_and_match_sizes_json():
    text = all_text()
    assert "MiB" not in text
    sizes = json.loads(read(DOCS / "sizes.json"))
    measured = {s["mb"] for s in sizes.values()}
    quoted = {float(x) for x in re.findall(r"(\d+(?:\.\d+)?) MB", text)}
    assert quoted and quoted <= measured
    assert sizes["model_wheel"]["mb"] == round(sizes["model_wheel"]["bytes"] / 1_000_000, 1)


def test_install_pages_show_setup_before_first_use_and_state_missing_behaviour():
    for h, text in pages():
        head = text.split("## 2.")[0]
        assert "GUARD_NAMES_MODEL_MISSING" in head and "omit-guard setup" in head, h
        assert "fails closed" in head, h


def test_install_commands_exist_in_cli_help():
    prose = "\n".join(line for line in all_text().splitlines() if not line.lstrip().startswith("|"))
    for m in re.finditer(r"omit-guard +([a-z][a-z-]*)", prose):
        assert m.group(1) in SUBCOMMANDS, m.group(0)


def test_no_page_claims_all_sensitive_data_or_typed_prompt_protection():
    text = all_text().replace("not all sensitive data", "")
    for phrase in ("all sensitive data", "protects your prompt", "tamper-proof"):
        assert phrase not in text
    assert not re.search(r"\bsecure\b", text, re.I)


def test_no_page_presents_names_download_as_automatic():
    text = all_text().lower()
    assert "automatically download" not in text and "downloads automatically" not in text
    for h, page in pages():
        if "downloads the names model" in page:
            assert "y/N" in page


def test_free_means_everything_and_only_accuracy_is_paid():
    for h, text in pages():
        assert "Free means everything" in text and "names included" in text
        assert "only paid part is the fine-tuned Accuracy model" in text, h
    assert "names included" in read(DOCS / "README.md")


def test_notice_file_lists_required_components():
    text = read(ROOT / "packages/omit-guard/NOTICE")
    for name in ("numpy", "certifi", "tqdm", "MPL-2.0", "en_core_web_md", "OntoNotes"):
        assert name in text


ADAPTER_HOST = {"antigravity": "antigravity", "claude": "claude-code", "codex": "codex",
                "copilot": "copilot-cli", "hermes": "hermes", "mcpb": "claude-desktop"}
NEGATED = re.compile(r"(?:\bnot|\bnever|\bcannot be|\bno longer) (?:Strong|Advisory)")


BUILTIN_WORDS = re.compile(r"\bhooks?\b|built-in|\bunwrapped\b|\bRead\b|\bBash\b", re.I)
MCP_WORDS = re.compile(r"\bMCP\b|\bproxy\b|\bwrapped\b", re.I)


def over_claims(text, row):
    lower = min(RANK[row["mcp"]], RANK[row["builtin"]])
    bad = []
    for clause in re.split(r"[.;\n]", NEGATED.sub("", text)):
        if BUILTIN_WORDS.search(clause):
            ceiling = RANK[row["builtin"]]
        elif MCP_WORDS.search(clause):
            ceiling = RANK[row["mcp"]]
        else:
            ceiling = lower
        bad += [w for w, r in RANK.items() if re.search(rf"\b{w}\b", clause) and r > ceiling]
    return bad


def test_adapter_copy_never_claims_more_than_its_gate_row_per_mechanism():
    from omit_guard.gate import GATE

    adapters = ROOT / "packages" / "omit-guard" / "adapters"
    for name, host in ADAPTER_HOST.items():
        files = [p for p in (adapters / name).rglob("*")
                 if p.is_file() and p.name in ("README.md", "plugin.json", "manifest.json", "plugin.yaml", "SKILL.md")]
        assert files, name
        for f in files:
            assert not over_claims(read(f), GATE[host]), (f.name, host)


def test_hook_path_called_strong_fails_for_claude_code():
    row = {"mcp": "Strong", "builtin": "Advisory"}
    assert over_claims("The hook path for built-in tools is Strong.", row) == ["Strong"]
    assert not over_claims("Only MCP servers wrapped by the proxy are Strong; the hook path is Advisory.", row)


def test_every_adapter_manifest_declares_the_same_licence():
    adapters = ROOT / "packages" / "omit-guard" / "adapters"
    files = [adapters / "claude/.claude-plugin/plugin.json", adapters / "copilot/plugin.json",
             adapters / "codex/plugin.json", adapters / "antigravity/plugin.json", adapters / "mcpb/manifest.json"]
    assert {json.loads(read(f))["license"] for f in files} == {"MIT"}
    assert "license: MIT" in read(adapters / "hermes" / "plugin.yaml")


def test_no_copy_says_guard_fetch_reads_a_url():
    pkg = ROOT / "packages" / "omit-guard"
    files = [p for p in (pkg / "adapters").rglob("*")
             if p.is_file() and p.suffix in (".md", ".json", ".yaml", ".py") and "__pycache__" not in p.parts]
    files += list(DOCS.glob("*.md")) + list(DOCS.glob("*.json")) + [pkg / "src" / "omit_guard" / "mcp_server.py"]
    claim = re.compile(r"file or URL|web ?pages?|\bURLs?\b[^\n]{0,40}guard_fetch|guard_fetch[^\n]{0,80}\b(?:URLs?|https?)\b", re.I)
    for f in files:
        assert not claim.search(read(f)), f.name
