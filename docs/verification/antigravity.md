# Antigravity CLI and Gemini CLI host facts and verdict (task V3)

The evidence files cited on this page are not part of the public repository.

Source of truth for E3. Facts come from raw vendor docs (fetched 2026-12-03, excerpts under `docs/verification/evidence/antigravity/docs/`) and from runs on a real install. Anything not run is marked Unverified with the reason. Run evidence is under `docs/verification/evidence/antigravity/live/`, the deny and failure matrix is `docs/verification/evidence/antigravity/deny-matrix.md`.

## Environment

- Antigravity CLI `agy` 1.5.23, Windows 11 (10.0.26300), binary `%LOCALAPPDATA%\agy\bin\agy.exe`. Gemini CLI `gemini` 0.62.0 (npm global).
- Auth found: `agy` was already signed in (`agy usage` returned quota without a prompt; tokens live in the OS keyring, so a changed `USERPROFILE` keeps the sign-in). Gemini CLI had an old `oauth-personal` login in `~/.gemini` (October 2025); no live Gemini CLI session was attempted (see Gemini CLI section).
- Isolation: every live run set `USERPROFILE` and `HOME` to a scratch directory, so `agy` read and wrote `<scratch>/.gemini/...` and never the real `~/.gemini`. No documented Antigravity flag or env var for an alternate home exists; the override is the OS home variable and was verified: the real `~/.gemini/config/plugins` has no probe plugin and no real user file was written by these runs. Gemini CLI documents `GEMINI_CLI_HOME`.
- Model sessions used: 11 of 20 allowed, all `gemini-4-hydrogen-low` (cheapest listed by `agy models`), headless, a throwaway project directory, only fake seeds. The first attempt used `--dangerously-skip-permissions` and was refused by the harness before it ran; later runs used `--settings` with allow rules for `mcp(*)`, `command(type *)` and `read_file(*)`.

## Migration status (raw docs)

- Spec 3.3 says "CLI is mid-migration, build against Antigravity". CONFIRMED and stronger: the Gemini CLI README banner (fetched 2026-12-03) says Gemini CLI is now for Gemini Code Assist Standard or Enterprise and Code Assist for GitHub; free individual access and Google AI Pro or Ultra moved to Antigravity CLI on 2026-06-18. See `docs/gemini-readme-status-banner.md`.
- Antigravity docs: `agy` keeps `~/.gemini/` as its home. Antigravity CLI app data is `~/.gemini/antigravity-cli`; shared config is `~/.gemini/config/` (hooks.json, mcp_config.json, plugins/). First launch offers to migrate Gemini CLI assets; `agy plugin import gemini` converts Gemini extensions to plugins (`docs/antigravity-migration-from-gemini-cli.md`).
- Target for E3: Antigravity CLI (`agy`). Gemini CLI stays a secondary host only for Code Assist enterprise users.

## Spec 3.3 claims against the raw docs

| Claim | Result |
|---|---|
| "AfterTool" event | WRONG for Antigravity: events are SessionStart, PreToolUse, PostToolUse, PreInvocation, PostInvocation, Stop. `AfterTool` exists only in Gemini CLI. `agy plugin validate` says `unknown event "AfterTool" is ignored`. |
| "deny with replacement reason" | WRONG for Antigravity: PostToolUse has no deny. The replacement is `{"overwriteResult": "<text>"}` on stdout (added in 1.5.21, absent from the public hooks page, found in the changelog and the binary's protobuf `PostToolHookResult.overwrite_result`, and confirmed live). Gemini CLI does document `decision: deny` plus `reason` replacing the result for `AfterTool` (Unverified live). |
| Build against Antigravity | CONFIRMED (see above). |

The public hooks page (`docs/antigravity-hooks.md`) is stale: it lists PostToolUse stdin without the tool output and says the output is `{}`. Live stdin has a `result` string field (added in 1.5.22 per the changelog).

## Host facts

### Plugin (extension) manifest

Antigravity calls extensions plugins. Gemini CLI calls them extensions; a different manifest, below.

- Manifest filename: `plugin.json` at the plugin root, or `.antigravity-plugin/plugin.json` (takes precedence). A UTF-8 BOM is accepted from 1.5.x. `agy plugin validate` also accepts a plugin directory, a `.zip`, a GitHub URL or a `marketplace.json`.
- Schema (https://antigravity.google/schemas/v1/plugin.json, `additionalProperties: false`, only `name` required by the schema): `$schema` string; `name` string matching `^[a-z0-9]+(-[a-z0-9]+)*$` (required by install, `--strict` and the Marketplace; defaults to the folder name locally); `displayName`, `description`, `version`, `logo` strings (logo is a relative path inside the plugin, 1:1 image); `disabled` boolean (default false); `suggestedPrompts` string array, at most 3; `skills` string or string array of extra skill directories; `author` string or object `{name, email, url}`; `homepage`, `repository`, `license` strings; `keywords` string array; `extensions` object of objects. Marketplace additionally needs displayName, description, version, logo, author. A manifest with only the fields used in the probe (`$schema`, `name`, `displayName`, `version`, `description`) passed `agy plugin validate --strict` with one note (no logo).
- Components are discovered by fixed paths at the plugin root, not declared in the manifest: `skills/<name>/SKILL.md`, `mcp_config.json`, `hooks.json` (hooks are read only from the root `hooks.json`; `hooks/hooks.json` is "never loaded"), `agents/<name>.md`, `rules/`. Verified live: the probe plugin installed with `skills: 1 (guard-note)`, `mcpServers: 1 (data)`, `hooks: 1 (probe)`.
- Hooks: `hooks.json` maps a group name to event arrays. `PreToolUse` and `PostToolUse` take `[{"matcher": "<regex on tool name, empty or * is all>", "hooks": [{"type": "command", "command": "...", "timeout": <seconds, default 30>}]}]`. `SessionStart`, `PreInvocation`, `PostInvocation`, `Stop` take a flat handler array. A group may set `"enabled": false`. Plugin hook commands run with the plugin root as cwd and are passed to `cmd.exe` as written on Windows. Do not use `${PLUGIN_ROOT}` in hook commands (older CLIs do not set it; the validator warns); use an absolute interpreter path.
- MCP servers: `mcp_config.json` with `{"mcpServers": {"<key>": {"command", "args", "env", "cwd"} or {"url" or "serverUrl", "headers", "oauth", "variables"}}}`. `${PLUGIN_ROOT}` and `${PLUGIN_DATA}` expand in `args`, `cwd` and `env` values. The server is namespaced `<plugin-name>_<server-key>` (live: `omit-guard-probe_data`). The workspace file is `.agents/mcp_config.json`, the global one `~/.gemini/config/mcp_config.json`.
- Skills: `skills/<skill-name>/SKILL.md` with frontmatter `name` (must match the directory, kebab-case) and `description`, optional `disable-model-invocation`.
- Install command (verified in an isolated home): `agy plugin install <local-dir | github-url | name@marketplace>`; it printed `Installed to <home>\.gemini\config\plugins\<name>` and `agy plugin list --json` showed it enabled with its skills, mcpServers and hooks. Related: `agy plugin validate [--strict] [--json] <dir>`, `agy plugin enable|disable|uninstall <name>`, `agy plugin import gemini|claude`. A plugin that declares MCP `variables` installs disabled until configured in `/plugin`. Manual alternative from the docs: copy the folder to `~/.gemini/config/plugins/<name>/` or the project `.agents/plugins/<name>/`.
- Workspace hooks without a plugin: `.agents/hooks.json` in the project, global `~/.gemini/config/hooks.json`. Hooks in `~/.gemini/antigravity-cli/settings.json` are not loaded.
- Registering an MCP server without a plugin: `agy mcp add|remove|list|enable|disable` (not run).

### Hook stdin and output (live, PostToolUse)

Stdin is one JSON object, camelCase, UTF-8 (sample per tool in `live/posttooluse-stdin-samples.json`): `conversationId`, `rootConversationId`, `workspacePaths`, `transcriptPath` (ends `transcript_full.jsonl`, the docs say `transcript.jsonl`), `artifactDirectoryPath`, `modelName`, `lastUserInput`, `hookEventName`, `cwd` (the agent cwd, not the hook cwd), `stepIdx`, `toolCall` `{id, name, args}`, `error` (string), `result` (string, the full tool output including `Created At` lines and CRLF). Tool names seen: `read_file` (args `Path`), `run_command` (args `CommandLine`, `WaitMsBeforeAsync`, `toolSummary`), `call_mcp_tool` (args `ServerName` = `<plugin>_<server>`, `ToolName`, `Arguments`). MCP tools are lazy by default, so a matcher for MCP must include `call_mcp_tool` (and `mcp_.*` for eager servers). The PostToolUse hook for the MCP call already receives the proxy-redacted result.

Output: `{}` leaves the result alone. `{"overwriteResult": "<string>"}` replaces what the model sees (live: model quoted the replacement for read_file and run_command). Gemini-style `decision` and exit code 2 are not meaningful for PostToolUse.

Hook timeout is in seconds (default 30 in the docs). The maximum is not documented: Unverified.

### Gemini CLI extension (secondary host)

- Manifest `gemini-extension.json` at the extension root. Keys: `name` (lowercase, digits, dashes, matches the directory), `version`, `description`, `mcpServers` (map; `${extensionPath}` substitution; `trust` not supported), `contextFileName`, `excludeTools`, `migratedTo`, `plan.directory`, `settings` array (`name`, `description`, `envVar`, `sensitive`). Hooks are NOT in the manifest: `hooks/hooks.json` in the extension, skills in `skills/<name>/SKILL.md`, sub-agents in `agents/*.md`, policies in `policies/*.toml`, commands in `commands/*.toml`.
- Gemini hooks (`AfterTool` etc.) live under a `hooks` object in `hooks/hooks.json`; timeout in milliseconds (default 60000); exit 0 JSON, exit 2 blocks, other exit codes warn and continue. `AfterTool` with `decision: "deny"` plus `reason` replaces the tool result; `hookSpecificOutput.additionalContext` appends.
- Install command (verified in an isolated `GEMINI_CLI_HOME`): `gemini extensions install <git-url | local-path> [--consent] [--skip-settings]`. It asks "Do you trust the files in this folder?" first; `--consent` does not skip that prompt, so a scripted install needs `y` on stdin. Result: `Extension "omit-guard-probe" installed successfully and enabled`, copied to `<home>/.gemini/extensions/<name>`; `gemini extensions list` showed MCP servers and skills but no hook line. `gemini extensions validate <path>` passed.
- Migration trap (verified): `agy plugin import gemini` copies the extension's `hooks/hooks.json` as `hooks.json` unchanged and reports `hooks: 1 installed`, but `agy plugin validate` then warns `unknown event "AfterTool" is ignored` and `hooks/hooks.json never loaded`. An imported Gemini hook does nothing in Antigravity. (The 1.5.5 changelog describes hook conversion on import only for Claude-style event and tool names such as `Bash`.)

## Strength cells

Rule applied: Strong only if the seeded, slow and killed tests all pass in the host. Fail-open hooks can never be Strong (amendment 36).

| Cell | Antigravity | Gemini CLI |
|---|---|---|
| PostToolUse (AfterTool for Gemini) gate | Advisory | Unverified |
| MCP tools via proxy | Advisory | Unverified |
| guard_fetch | Unverified | Unverified |
| built-in tools | Advisory | Unverified |

Reasons:
- Built-in tools Advisory, not Strong: seeded test passed (model saw only the replacement), but the slow hook (25 s over a 10 s timeout), exit 1, exit 2, invalid JSON and a self-killed hook all delivered the raw result to the model, matching the build-plugins doc ("Any non-zero exit code is logged ... and ignored (failing open)") and changelog 1.4.3 (a failed PostToolUse hook "keeps its result"). The original is also persisted at `brain/<conversation>/.system_generated/steps/<n>/output.txt` and the model read it back in a later turn (s5). Not Strong by either rule.
- MCP via proxy Advisory: seeded test passed live through a plugin-declared `mcp_config.json` running `python -m omit_guard.proxy --host antigravity -- <server>`; the model saw `<EMAIL_ADDRESS_1>` and `<CREDIT_CARD_1>`, and the host conversation files and logs held 0 raw email or card lines (s11). It is not Strong because slow and killed proxy cases were not run against this host, names ON was not run (no spaCy in the test venv), and an unwrapped MCP server or built-in tool still bypasses it.
- guard_fetch Unverified: `omit-guard serve` was not run in Antigravity in this task.
- Gemini CLI all Unverified: no live session. Free OAuth access ended for Gemini CLI on 2026-06-18, the old login is not a current plan, no API key or Code Assist licence was available, and a model call would be needed to fire any hook. Docs-based facts and the extension install above are recorded.

## Tests run

| Step | Result |
|---|---|
| 1 raw docs and migration | done, WRONG items listed above |
| 2 real install and stdin dump | plugin installed in an isolated home; PostToolUse stdin captured for read_file, run_command, call_mcp_tool; fields match the changelog, not the stale docs page |
| 3 replace gate | works for the turn; original persisted and readable; see deny-matrix.md |
| 4 seeded value through proxy | placeholders only in model output; raw email or card lines in the host record 0 (s11); `guard_fetch` and the overlapping hook plus server numbering (Review Focus 2) not run: no E3 hook exists yet. `SEED-ALPHA-7731` is not a detector type, so the proxy passes it through (15 lines): a seed defect in the task, not a leak |
| 5 slow hook | raw delivered after timeout |
| 6 killed and non-zero hook | raw delivered for exit 1, exit 2, invalid JSON, SIGTERM |
| 7 Windows | see below |
| 8 cold start | names OFF only, see below |

Grep counts of the raw seeds in the host record for the model-visible MCP path (s11): email 0, card 0, placeholder 15. For built-in reads (s2, s3) the host record holds raw seeds in the conversation database and the step output file, by design of the host.

## Windows behaviour

- `agy` runs natively on Windows 11. Agent shell commands run in Windows PowerShell 5.1 (`run_command` output shows `type : Cannot find path` PowerShell errors).
- Hook commands run through `cmd.exe`, passed as written; a double-quoted absolute interpreter path with forward slashes worked (`"C:/.../python.exe" C:/.../hook.py`). Single backslashes inside JSON strings in `hooks.json` and `mcp_config.json` are rejected by the validator (invalid escape); use forward slashes or doubled backslashes.
- Paths with spaces were not tested. CRLF appears in tool results (`\r\n`, and a trailing `\r` on read_file lines). A hook must tolerate it.
- Non-ASCII seed `Zoe Muller` with a diaeresis: read_file returns it correctly; `run_command` (`type` in PowerShell 5.1) returns mojibake (UTF-8 bytes decoded as cp1252, `Zoe MÃ¼ller`) because the shell decodes the file wrongly. The hook stdin carries whatever string the host produced, so a PERSON redaction of that mojibake string is a detector problem, not a host problem.
- A killed hook on Windows: the timed-out sleep hook never wrote its end marker, so the host terminated it; no orphan hook processes were found afterwards.

## Cold start against the timeout

The host timeout default is 30 s, the probe used 10 s. A hook-equivalent cold start (`python -c "from omit_guard import api; api.redact_text(...)"`, names OFF, five runs): min 152 ms, median 189 ms, max 357 ms. Names ON: Unverified (spaCy and the model are not in the lean test venv). No warm helper needed on this evidence for names OFF; do not build one.

## Instruction to E3

Build the Antigravity adapter as an Antigravity plugin (`plugin.json`, `hooks.json` with a `PostToolUse` handler returning `overwriteResult`, `mcp_config.json` running `python -m omit_guard.proxy --host antigravity -- <server>`, a skill). Target `agy`, not Gemini CLI. Use matcher `read_file|run_command|call_mcp_tool|search_web|mcp_.*` as needed and skip `guard_*` and already-proxied tools (amendment 18). The hook must set a self-timeout well under the host timeout and return the fixed withheld string on failure, but it can never make the cell Strong because the host fails open and stores the original. Gate row: both cells Advisory. Do not rely on `AfterTool`, `decision: deny`, exit code 2 or `${PLUGIN_ROOT}` in hook commands.

## Unverified

- Any live Gemini CLI behaviour (no usable auth).
- Hook timeout maximum; names ON timing; paths with spaces; `agy mcp add`; plugin-declared hook on `search_web` and eager `mcp_<server>_<tool>` tool names; the proxy slow and killed cases inside this host; `guard_fetch` in this host; image or non-text tool results.
- Whether `agy` ever reads `result` from a hook for `PostToolUse` on subagent tool calls.

## Plan defects

- Task assumes an `AfterTool` deny mechanism; Antigravity uses `PostToolUse` plus `overwriteResult`.
- The seed `SEED-ALPHA-7731` is not detected by any recognizer; Step 4 needs a detectable seed (the email or card) or a custom term.
- Seeded email `jane.roe@example.com` in the task was replaced by `seed.user@example.test` per the caller.
- Evidence folder is `docs/verification/evidence/antigravity/`, not `antigravity-evidence/`.
- Step 3 says "if the original is stored where the model can read it the cell is not Strong": it is, so only Advisory is reachable; the task could say so up front.

Gate mcp: Advisory
Gate builtin: Advisory
