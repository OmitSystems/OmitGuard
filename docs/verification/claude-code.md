# Claude Code and Cowork host verification (V1)

The evidence files cited on this page are not part of the public repository.

Task V1 of Omit Agent Guard. Every fact below came from raw documentation fetched as markdown on 2026-12-03 or from a live observation on the real host, never from memory. Anything that was not observed or read is marked Unverified. Evidence is under `docs/verification/evidence/claude-code/`.

- Host: Claude Code 2.1.335 (`claude --version`), Windows 11 Pro 10.0.26300, logged in. Model for all live sessions: the `haiku` alias, which the host reported as `claude-haiku-5-5`.
- Live sessions: 22 model sessions (limit 25), all `claude -p` with `--max-turns` 6 to 10, in a throwaway project directory with its own `.claude/settings.json`, `--setting-sources project`, `--strict-mcp-config` and `--mcp-config`. Fake seeded values only. The real user settings were never edited. One empty directory (`~/.claude/plugins/data/agprobe-inline`) was created by `--plugin-dir` and removed.
- Raw docs read (markdown, fetched 2026-12-03): `https://code.claude.com/docs/en/hooks.md`, `plugins-reference.md`, `plugin-marketplaces.md`, `plugins/marketplace-reference.md`, `mcp.md`, and for Cowork `https://claude.com/docs/cowork/overview.md`, `https://claude.com/docs/plugins/platform-support.md`. Excerpts with line ranges: `evidence/claude-code/docs-excerpts/`.

## Host facts

D1 copies only from this section.

### Hook events and JSON names (VERIFIED against raw docs and live stdin dumps)

Hook input arrives as one JSON document on stdin, UTF-8, no CRLF seen. Fields observed live (`stdin-dumps/`):

| Event | Fields |
|---|---|
| PreToolUse | `session_id`, `transcript_path`, `cwd`, `prompt_id`, `permission_mode`, `effort` (object with `level`), `hook_event_name`, `tool_name`, `tool_input`, `tool_use_id`; for MCP tools also `mcp_server` (object with `name`, `source`) |
| PostToolUse | the PreToolUse fields plus `tool_response` and `duration_ms` |

`tool_response` shape depends on the tool (observed): Read is `{type:"text", file:{filePath, content, numLines, startLine, totalLines}}`; Bash is `{stdout, stderr, interrupted, isImage, noOutputExpected}`; a plain stdio MCP tool is a STRING containing JSON `{"result": "..."}` (the server's structuredContent); an MCP tool behind the proxy is an array of content blocks `[{"type":"text","text":"..."}]`. File paths in `tool_input` and `cwd` use backslashes on Windows.

Output (stdout JSON, exit 0). Casing is exact:

- Rewrite: `{"hookSpecificOutput":{"hookEventName":"PostToolUse","updatedToolOutput": <same shape as tool_response>}}`. `updatedMCPToolOutput` also exists (same place) and covers MCP tools only; the docs say to prefer `updatedToolOutput`. A replacement that does not match a built-in's shape may be ignored and the original delivered (docs warning).
- Deny: `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"..."}}`. Live: the model received `PreToolUse:Read hook error: Use guard_fetch for this source`. Top-level `decision`/`reason` are deprecated for PreToolUse. Exit 2 with a stderr message also blocks (docs).
- PostToolUse `decision:"block"` only adds the reason next to the original result (docs); it does not hide the original.
- Hook command fields (docs): `type`, `command`, `args` (exec form, no shell), `timeout` (seconds), `async`, `asyncRewake`, `shell` (`bash` or `powershell`), `onFailure` (`continue` or `block`, v2.1.295 or later), `if`, `statusMessage`, `once`.

### Timeout, failure and fail-open or closed (VERIFIED live, docs agree)

- Default `timeout` for `command` hooks is 600 seconds (docs). The spec's "60s" is WRONG. Live: a PostToolUse hook with no `timeout` slept 70 s, then redacted, and the model received the redacted text (s14).
- PostToolUse is FAIL OPEN in every failure mode. With a 5 s timeout and a hook that sleeps, crashes (exit 1), exits 2, or is killed (status 9), the model received the ORIGINAL output for Read, Bash and the MCP tool (s6, s7kill, s7exit1, s7exit2). `onFailure:"block"` on PostToolUse changed nothing for content: the original still reached the model (s8, s9); the docs say a failure there does what exit 2 does, which is show stderr next to a result that already ran. Telemetry also captures the original before the hook runs (docs).
- PreToolUse is fail open by default (timeout: the call ran and the model saw the file, s13) and FAIL CLOSED with `"onFailure":"block"` (timeout: `timed out; blocking because onFailure is "block"`; killed hook: `failed; blocking ...`; the model got no file, s11, s12).
- Exit-code semantics (docs): 0 success, JSON parsed; 2 blocking error on events that can block; any other code is a non-blocking error (a notice, the action proceeds). Plain-text stdout is not a failure. A timed-out hook is cancelled and its output discarded; the hook process was gone after the timeout (no orphan).
- Hooks matching one event run in parallel; the same handler in settings is deduplicated.
- `PreToolUse` does not fire for `@file` mentions in a prompt (docs); no hook of any kind sees them. This is a built-in coverage hole.

### How hooks are launched on Windows (VERIFIED live)

- Exec form (`command` plus `args`) spawns the executable directly: path with spaces needs no quoting; `CLAUDE_PROJECT_DIR` arrives with backslashes (`C:\...`).
- Shell form runs in Git Bash when installed (`C:\Program Files\Git\bin\bash.exe` here), otherwise PowerShell. A quoted venv python path inside a directory containing a space worked; bare `python` and `py -3` both resolved and worked (s15). Under shell form `CLAUDE_PROJECT_DIR` arrived with forward slashes (`C:/Users/...`). `resolve_session_key` gives the same key for both spellings and for upper-case (checked).
- Hook cwd equals the project directory. Non-ASCII: `Zoe M\u00fcller` arrived as UTF-8, round-tripped, and a hook that wrote ASCII-escaped JSON (`json.dumps`) was accepted. CRLF inside the stdin JSON: none.
- A project settings file's hooks ran in an UNTRUSTED workspace in `-p` mode, while its `permissions.allow` entries were ignored ("workspace has not been trusted"). Use `--allowedTools` for headless runs.
- A hook with matcher `*` also fires for `ToolSearch` and `Agent`; D1 must use an explicit matcher or skip tool names it does not cover (amendment 18).
- With names ON the hook cold start is about 3.5 s (see Step 8). Names OFF: 94 to 143 ms as logged by the host.

### CLAUDE_PROJECT_DIR and other variables

- `CLAUDE_PROJECT_DIR` is the project root where the session started. It is exported into the environment of command hooks (both forms; seen live) and of stdio MCP servers (docs, mcp.md line 117) and can be written `${CLAUDE_PROJECT_DIR}` in `command` and `args`; plugin MCP configs substitute it directly with no default. It stays put when Claude enters a worktree (docs). On Cowork and Claude Desktop it is Unverified.
- `CLAUDE_PLUGIN_ROOT` (installed plugin dir; changes on update, never write state there) and `CLAUDE_PLUGIN_DATA` (`~/.claude/plugins/data/<id>/`, kept across updates) are exported to hook processes and substituted in hook `command`/`args` and MCP `command`/`args`/`env` (seen live for a `--plugin-dir` plugin: `CLAUDE_PLUGIN_DATA` ended `agprobe-inline`). Not present in commands the model runs through Bash.
- Env vars set on the `claude` command line reach hooks and MCP servers that the host spawns. An MCP server entry's own `env` block is how PYTHONPATH and OMIT_DATA_DIR reached the proxy (live, s5).

### Plugin manifest schema (docs plugins-reference.md, VERIFIED by `claude plugin validate` on a probe plugin)

File `.claude-plugin/plugin.json`. The manifest is optional; without it components load from the standard layout. Only `name` is required. Unknown top-level keys are stripped with a validate warning; unknown keys inside `userConfig`, `channels`, `lspServers`, `monitors` entries are errors.

| Key | Type | Notes |
|---|---|---|
| `name` | string, required | kebab-case, no spaces, `@`, `:`; must not start with `claude-`, `anthropic-`, `cc-plugin-` or be `claude`, `claude-code` etc. (validate error). Components are namespaced under it |
| `displayName`, `version`, `description`, `author{name,email,url}`, `homepage`, `repository`, `license`, `keywords` | optional | `version` pins users to that version until it changes |
| `defaultEnabled` | boolean | default true |
| `engines` | object | `{"claude-code": ">=2.1.400"}`; field needs v2.1.323 or later and breaks v2.0.15 to 2.1.75 |
| `dependencies`, `network{hosts}`, `userConfig`, `channels`, `metadata`, `icon`, `documentationUrl`, `supportUrl`, `privacyPolicyUrl`, `termsOfServiceUrl`, `$schema` | optional | |
| `skills` | path or array of paths (directories) | adds to the default `skills/` scan |
| `commands` | path, array, or object map of name to `{source|content, description, ...}` | replaces default `commands/` |
| `agents` | `.md` paths | replaces default `agents/` |
| `hooks` | path to a `.json` file with a top-level `"hooks"` wrapper, an inline event map (no wrapper), or an array of either | loaded together with `hooks/hooks.json` |
| `mcpServers` | `.json` path, `.mcpb`/`.dxt` path or URL, inline map, or array | loaded together with `.mcp.json`; a later same name replaces |
| `lspServers`, `outputStyles`, `workflows`, `experimental{themes,monitors,evals}` | optional | |

Standard layout: `.claude-plugin/plugin.json`, `skills/<name>/SKILL.md`, `commands/`, `agents/`, `hooks/hooks.json`, `.mcp.json`, `bin/` (a top-level `bin/` cannot be installed in claude.ai or Cowork). Hook command example from the docs for plugins: `"command": "\"${CLAUDE_PLUGIN_ROOT}\"/scripts/x.sh"`, or exec form with `args`.

MCP tool names from a plugin-bundled server are `mcp__plugin_<plugin-name>_<server-name>__<tool>` (characters outside `A-Za-z0-9_-` become `_`); a hook matcher against the bare server key never fires; use `mcp__plugin_<plugin>_<server>__.*`. Docs only: the live plugin session used `--strict-mcp-config`, which excludes plugin servers, so this name was NOT observed (Unverified live).

### Marketplace (docs, VERIFIED by `claude plugin validate`, `marketplace add` and `install` run in a scratch config dir)

- File: `<marketplace root>/.claude-plugin/marketplace.json`. Required: `name` (letters, digits, `.`, `_`, `-`; reserved names listed in the docs), `owner{name}` (email, url optional), `plugins[]`. Optional: `description`, `version`, `metadata{description,version,pluginRoot}`, `forceRemoveDeletedPlugins`, `allowCrossMarketplaceDependenciesOn`, `renames`, `$schema`. Each plugin entry needs `name` and `source` (relative path from the marketplace root such as `./plugins/agprobe`, or `github`, `url`, `git-subdir`, `npm`, `archive`, `command` source objects) and may carry the manifest's component fields and `strict` (default true).
- Commands (shell): `claude plugin validate <path>`, `claude plugin marketplace add <path|owner/repo|git url>`, `claude plugin install <plugin>@<marketplace>`, `claude plugin list`, `claude plugin marketplace remove <name>`, `claude plugin uninstall`, `claude plugin enable|disable`, `claude plugin update`. In a session: `/plugin marketplace add ...` and `/plugin install name@marketplace` (opens the panel). `claude plugin install` has `--scope`. Output seen: `Successfully added marketplace: ag-probe-mp (declared in user settings)`, `Successfully installed plugin: agprobe@ag-probe-mp (scope: user)`.
- A local directory marketplace is loaded in place: `claude plugin list` shows `Read from: <marketplace>\plugins\agprobe`; the installed cache entry is `plugins/cache/<marketplace>/<plugin>/<version>`.
- Load without a marketplace while developing: `claude --plugin-dir <dir>` (verified live: the plugin hook ran). Teammates register with `claude plugin marketplace add <owner>/<repo>` (docs).
- Installing for real writes `settings.json` (`extraKnownMarketplaces`, `enabledPlugins`) and `~/.claude/plugins/*`. That was proven only in a scratch `CLAUDE_CONFIG_DIR`; no install into the real user scope was done.

## Spec 3.3 name check (Step 1)

Every name in spec 3.3 appears verbatim in the raw docs except where marked:

| Spec claim | Result |
|---|---|
| PostToolUse `updatedToolOutput`, `updatedMCPToolOutput` | present, `hookSpecificOutput`, exact casing; `updatedToolOutput` covers built-ins, `updatedMCPToolOutput` MCP only (VERIFIED live) |
| "which covers built-ins is unresolved" | RESOLVED: `updatedToolOutput` |
| PreToolUse deny that redirects | present, `permissionDecision:"deny"`, `permissionDecisionReason` (VERIFIED live) |
| "Claude Code 60s" hook timeout | WRONG: default 600 s for command, http and mcp_tool hooks (30 s `UserPromptSubmit`, 10 s `MessageDisplay`); flag the spec |
| original output passes through on crash, non-blocking exit or timeout | CONFIRMED for PostToolUse live; `onFailure:"block"` exists and closes the gate only for PreToolUse |

## Matrix (Step 3)

Which text the model's next message contains for the seeded id (`evidence/claude-code/builtins-matrix.md`):

| Tool | `updatedToolOutput` | `updatedMCPToolOutput` |
|---|---|---|
| Read | replacement | original |
| Bash `cat` | replacement | original |
| MCP tool | replacement | replacement |

The transcript JSONL keeps the original `structuredContent` of a plain MCP tool in `mcpMeta` even after a rewrite (1 raw hit); through the proxy there is none.

## Test results

All counts are in `evidence/claude-code/test-results.md`. Raw values: id `SEED-ALPHA-7731`, email `seed.user@example.test`, card `4111 1111 1111 1111`. The guard core does not detect `SEED-ALPHA-7731` (not an entity type); the plan's seeded value must therefore be the email and card (plan defect).

Test 1, seeded value (s5, s17, s18, s19). A real hook calling `omit_guard.api.redact_text` for Read and Bash, the proxy-wrapped data server, and `guard_fetch` on a file, all active at once, names off. The model quoted `<EMAIL_ADDRESS_1>` and `<CREDIT_CARD_1>` from all four sources: ONE numbering across hook, proxy and server (Review Focus 2 and 3 satisfied live). Raw email and card counts: 0 in the transcript JSONL, 0 in the host debug log, 0 in stderr, 0 in the `-p` output. Without the guard (s3, s4, s6) the email and card appear 7 to 12 times in the transcript.

Test 2, slow (Step 5). Host timeout 5 s, hook sleeps 30 s, then also with `onFailure:"block"`: the host logs `timed out after 5000ms ... cancelled` and the model received the ORIGINAL for Read, Bash and MCP (s6, s8). At the default timeout (no field) a 70 s hook is honoured (s14), so the default is not 60 s; the full 600 s default was not waited out (docs only). Slow inside the proxy, live: proxy timeout 3 s over a 15 s tool returned the fixed `GUARD_TIMEOUT`, 0 raw (s18); unit tests `tests/guard/proxy/test_caps_timeout_order.py` (`test_timeout_replies_to_host_and_cancels_child`, `test_timer_firing_during_slow_scrub_drops_late_response`) and `test_scrub_types.py::test_redaction_failure_is_fail_closed`.

Test 3, killed (Step 6). Hook killed (status 9), exit 1 and exit 2 on PostToolUse: model received the ORIGINAL every time; exit 2 only adds the stderr text as a message (s7kill, s7exit1, s7exit2, s9). Wrapped server that crashes mid-call, and a proxy process terminated mid-call: the model received `GUARD_TIMEOUT` and `Connection closed` respectively, 0 raw (s18, s19).

Windows (Step 7): see Host facts. Seeded values were replaced under exec form and under shell form with spaces in the path; no breakage found. WebFetch: could not be observed (a local http URL is upgraded to https by the tool and fails; a public URL failed DNS in this environment; PostToolUse does not fire on failure; WebFetch also ran inside a web-fetch subagent when the tool was deferred). Its tool_response shape and rewrite are Unverified.

Cold start (Step 8): names ON (`en_core_web_md` 3.8.0, spacy 3.8.13, Python 3.11.9), fresh process, five runs: min 3462 ms, median 3505 ms, max 4360 ms (`logs/cold-start-names-on.txt`). Against the host default of 600 s this is far under; against a deliberately small timeout (5 s) the max leaves under 1 s of margin. No warm helper is needed for the default; if D1 sets a short `timeout` it must stay at or above 30 s.

## Cowork (Step 9)

Cowork is a Claude Desktop feature. It cannot be run from this environment (no Desktop session, and driving a GUI with a real account was out of scope), so Steps 1, 4, 5 and 6 were NOT repeated there. From the raw docs only:

- Cowork loads the plugins, connectors and skills enabled on the claude.ai account, synced at session start, and "doesn't read the Claude Code CLI's `~/.claude` directory" (cowork overview).
- Plugin support table (platform-support.md): hooks (`hooks/hooks.json`) load in Cowork; local stdio MCP servers (a command the app starts, including `.mcpb`) load "when the Cowork session runs on your computer"; MCP servers that reference `${user_config.*}` are ignored when an option has no default; a plugin with a top-level `bin/` cannot be installed.
- hooks.md: in a Cowork cloud session Claude Code ignores `updatedToolOutput` and `updatedMCPToolOutput` for some tools, such as `AskUserQuestion` and `ExitPlanMode`, and Claude then reads the original.
- Whether Cowork passes the same hook stdin, honours the same timeouts, or exports `CLAUDE_PROJECT_DIR` is not documented in what was read: Unverified.

Cowork strength cell: Unverified, reason: cannot be tested here; docs say hooks and local MCP load but nothing proves a seeded, slow or killed test. The `gate.py` row `cowork` stays all Unverified.

## Strength cells

Rule applied: Strong only if the seeded, slow and killed tests all pass on the real host, and a fail-open hook can never be Strong.

| Row | Strength | Evidence |
|---|---|---|
| MCP tools via proxy (wrapped server only) | Strong | live seeded (0 raw in transcript, debug log, stderr, output), live slow (`GUARD_TIMEOUT`), live killed server and killed proxy (fixed error or `Connection closed`), one numbering with the hook active. The gate is the proxy process itself, which the host cannot bypass for a wrapped server. Unwrapped MCP servers have no gate and, for plain servers, their `structuredContent` is stored raw in the host transcript |
| `guard_fetch` | Strong for what it returns (live seeded: placeholders only) | it is a tool the model may choose not to call; nothing forces the model to use it, so it does not close the built-in gap |
| Built-in tools (Read, Bash, Grep, WebFetch) | Advisory | `updatedToolOutput` rewrites Read and Bash (live) but every failure mode of a PostToolUse hook (timeout, crash, exit 1, exit 2, kill, even with `onFailure:"block"`) delivers the original. A PreToolUse deny with `onFailure:"block"` is fail closed (live) but is only a redirect the model must follow, cannot enumerate every built-in reader (Bash can read anything), and does not fire for `@file` mentions |
| Cowork | Unverified | see Cowork |

Built-in coverage for D1: use `hookSpecificOutput.updatedToolOutput` (it works on Read and Bash and MCP); `updatedMCPToolOutput` does nothing for built-ins. Pair it with a PreToolUse deny that carries `onFailure:"block"` for the redirect to `guard_fetch`. Treat both as Advisory and say so in the status line.

## Unverified

- WebFetch tool_response shape and rewrite (could not be observed, see Test results).
- The default 600 s hook timeout as an actual wait (only 70 s tested live).
- Plugin-bundled MCP tool naming and hook matching for a plugin installed in the real user scope (docs only; scratch install and `--plugin-dir` hook tested, MCP naming not).
- Glob, Edit and subagent tool results (not run), `@file` mention bypass (docs only), PostToolUse for MCP resources and prompts.
- A hook run inside a subagent's tool call (the web-fetch subagent) is not observed to fire for the inner WebFetch.
- Mac and Linux behaviour (only Windows 11 tested).
- Cowork entirely.
- The model-quoting method shows what the model reports; the transcript counts show what is stored. Haiku only.

## Plan defects found

1. Spec 3.3 and plan Step 1 claim a 60 s Claude Code hook timeout; the docs and a live test say 600 s default.
2. The plan's seeded value `SEED-ALPHA-7731` is not an entity the guard detects; Test 1 needs the email and card as the values that must vanish.
3. Earlier task files named `docs/verification/claude-code-evidence/`; this file uses `docs/verification/evidence/claude-code/`.
4. Step 3 says to compare original and replacement for built-ins; the field matrix shows `updatedToolOutput` is the field to use. Spec 3.3's "unresolved" should be edited.
5. The gate-row test `test_every_gate_row_equals_its_verification_file_verdict` maps both `claude-code` and `cowork` to this file, which would force Cowork to Strong and Advisory without any Cowork evidence. V1 set the `claude-code` row to mcp Strong, builtin Advisory and removed the `cowork` entry from that test's `FILES` map so the Cowork row stays Unverified. Amendment 33 and the test should be reconciled by the stream that owns them.
6. A matcher `*` PostToolUse hook also runs for `ToolSearch` and `Agent` tool calls; the plan's hook design should name tools explicitly.

## Re-run with names on, 2026-12-22

The runs above had names off. With names on, version 0.1.0 before the fix hung on Windows: the proxy did not answer the first message, and `serve` did not answer the first tool call, until more input arrived. Cause: importing numpy blocks while another thread reads a piped stdin. spaCy now loads before stdin is read.

After the fix, the built wheel in a fresh environment on Windows, one run each: the plugin hook on `Read`, and a stdio server behind `omit-guard proxy --host claude-code`. The model received `<PERSON_1>`, `<EMAIL_ADDRESS_1>` and `<CREDIT_CARD_1>` in both. The seeded name, email and card appeared 0 times in the stream output. The slow and killed tests were not repeated.

Second run the same day, after the hook was changed to read UTF-8 and to cover `Grep` and `PowerShell`: `Read`, `Grep`, `PowerShell`, `Bash` and a stdio server wrapped as `python -P -m omit_guard.proxy`, one run each, on text with an accented name, an email, a card number and curly quotes. The model received placeholders in all five. The raw name, email and card appeared 0 times in the stream output, and the remaining accented text was unchanged.

## Withheld output, 2026-12-23

The build above this date did not keep the result shape when it withheld output (`type` and `mode` were replaced too), so Claude Code ignored the replacement and the model received the ORIGINAL. Observed live on 2.1.356 with `Read` and the names model missing. After the fix, names model missing, one `-p` run each with `haiku`: `Read`, `Grep` content, `Grep` files_with_matches, `Bash` and `PowerShell` gave the model the withheld message, and the seeded email appeared 0 times in the stream output. `Read` with names on returned placeholders. The slow and killed tests were not repeated.

Gate mcp: Strong
Gate builtin: Advisory
