# Codex CLI verification (V4)

The evidence files cited on this page are not part of the public repository.

Status: DOCS-ONLY. Codex CLI is not installed on this machine and was not installed (no install, no auth, no OpenAI login). Every fact below is Unverified-by-test: it comes from the raw docs and the openai/codex source at commit 307309b6bc2a00b77196de28b1b310016b50e982, fetched 2026-12-03. Host version: none. OS: Windows 11. Excerpts and raw schema and source files: `docs/verification/evidence/codex/` (start at `raw-docs-excerpts.md`). Doc URLs redirect from developers.openai.com/codex/* to learn.chatgpt.com/docs/*.

## Verdict on spec 5: the claim is WRONG, E1 changes

Spec 5 says Codex hooks cannot rewrite output. The docs and source say a `PostToolUse` hook CAN replace what the model sees, though not by a rewrite field:

- `updatedMCPToolOutput` exists in the output schema (`post-tool-use.command.output.schema.json`) but is unsupported: the source test `unsupported_updated_mcp_tool_output_fails_open` shows the hook run is marked Failed and the output is untouched.
- `{"decision":"block","reason":"<text>"}` on stdout, or exit code 2 with the text on stderr, makes the hook outcome `should_block` with `feedback_messages_for_model = [reason]` (`post_tool_use.rs`). The docs state this "replaces the tool result the model sees with the hook's feedback". A guard hook could put the redacted text in `reason`.
- `additionalContext` only appends; it does not remove the raw value.
- Caveats, all Unverified-by-test: the replacement is whole-result and text-only (no structure preserved); the raw value still sits in the Codex session log and the transcript_path file because the tool ran; whether the model really sees only the feedback was not observed; it runs only "after a tool has produced a successful output"; the hook input `tool_response` carries the raw value, so the hook process itself sees it.

So an output-side gate is possible on Codex for Bash, apply_patch and MCP tools (matchers cover them), contrary to spec 5. Needs the live Step 3 run before E1 claims Strong.

## Host facts

All Unverified-by-test.

Hook events: PreToolUse, PermissionRequest, PostToolUse, PreCompact, PostCompact, UserPromptSubmit, SubagentStop, Stop, PreModelRequest, PostModelRequest, Interrupt, SessionStart, SubagentStart, SessionEnd.

Hook config locations: `/etc/codex/hooks.json`; `%ProgramData%\OpenAI\Codex\hooks.json`; `$CODEX_HOME/hooks.json` (default `~/.codex/hooks.json`, `%USERPROFILE%\.codex\hooks.json` on Windows); trusted project `.codex/hooks.json`; inline `[hooks]` in config.toml; managed `requirements.toml`; plugin `hooks/hooks.json` or `extensions.com.openai.hooks`.

Config shape: `{"hooks": {"PreToolUse": [{"matcher": "^Bash$", "hooks": [{"type": "command", "command": "...", "commandWindows": "...", "timeout": 10, "statusMessage": "...", "onFailure": "block"}]}]}}`. TOML form uses `[[PreToolUse]]` with `matcher`, `[[PreToolUse.hooks]]` with `type`, `command`, `onFailure` (from `config/src/hooks_tests.rs`). `type` is `command` or `mcp_tool` (`server`, `tool`, `input`); `prompt` and `agent` are skipped. Other handler fields: `async`, `additionalContextLimit`.

Trust: non-managed hooks do nothing until reviewed in `/hooks`; trust is a hash of the definition, so editing a hook re-prompts. Hooks are on by default (`[features] hooks = false` disables). E1 must tell the user to trust the hook or it silently never runs, which is a fail-open.

stdin, common: `session_id`, `transcript_path`, `cwd`, `hook_event_name`, `model`, `turn_id`, `permission_mode`. PreToolUse: `tool_name`, `tool_use_id`, `tool_input`. PostToolUse: the same plus `tool_response`. Schemas: `pre-tool-use.command.input.schema.json`, `post-tool-use.command.input.schema.json`. Real stdin not dumped (Step 2 NOT RUN).

Outputs:
- PreToolUse: `hookSpecificOutput{hookEventName:"PreToolUse", permissionDecision:"allow"|"deny", permissionDecisionReason, updatedInput (only with allow), additionalContext}`; legacy top-level `decision:"block"` + `reason`; exit 2 with stderr reason blocks. `updatedInput` rewrites the TOOL INPUT, so a PreToolUse hook can rewrite a command or path before it runs.
- PostToolUse: see the verdict section.
- Plain stdout is ignored for PreToolUse and PostToolUse.

Tool kinds seen by PreToolUse/PostToolUse matchers: Bash, `apply_patch` (matcher also matches Edit and Write), MCP `mcp__server__tool`, other local function tools. Hosted tools such as WebSearch are NOT covered. File reads happen through Bash (`cat`) in Codex; no separate documented read tool.

Timeout and failure: default 600 s (`timeout` in seconds). Docs: for PreToolUse "an error, timeout, or malformed response can let the tool run", so FAIL OPEN by default. Source shows an opt-in `onFailure: "block"` (`ConfiguredHookFailurePolicy = "continue" | "block"`; `apply_failure_policy` turns a Failed run into Blocked with a feedback reason, also used for PostToolUse). E1 should set `onFailure: "block"`; whether it covers timeouts and killed hooks is Unverified. Exit codes other than 0 and 2 are undocumented; the source marks them Failed (so fail open unless `onFailure: "block"`). PreToolUse with an unsupported output field also fails open.

MCP config (`~/.codex/config.toml`, or `.codex/config.toml` in trusted projects):

```
[mcp_servers.NAME]
command = "omit-guard"
args = ["proxy", "--", "<real server cmd>"]
env = { KEY = "value" }
startup_timeout_sec = 10
tool_timeout_sec = 60
```

Other keys: `env_vars`, `cwd`, `url`, `enabled`, `required`, `enabled_tools`, `disabled_tools`, `default_tools_approval_mode`, `tools.TOOL.approval_mode`. CLI: `codex mcp add NAME --env K=V -- CMD...`, `codex mcp list`. Default startup timeout 10 s is short for a cold spaCy start (Step 9 NOT RUN; E1 should raise `startup_timeout_sec`).

Plugin manifest: `plugin.json` at the plugin root is the portable manifest; `.codex-plugin/plugin.json` is the Codex fallback used when the root file has no `extensions.com.openai` object. Fields seen: `$schema`, `name` (kebab-case), `version`, `description`, `author{name,email,url}`, `homepage`, `repository`, `license`, `keywords`, `extensions.com.openai{apps,hooks,onboardingSkill,interface}`. The docs give no complete schema: Unverified. Bundled MCP servers in a plugin: root `mcp.json` with `mcpServers`, each needing `type` and `url` (a streamable-http shape, so a bundled stdio proxy is NOT documented; use config.toml or `codex mcp add` for the stdio proxy). Plugin hooks: `hooks/hooks.json` at the plugin root (default) or `extensions.com.openai.hooks` (paths start with `./`); they apply to plugins installed manually in the desktop app, are not eligible for the public directory, and need user trust.

Marketplace: `$REPO_ROOT/.agents/plugins/marketplace.json` (also `~/.agents/plugins/marketplace.json`, legacy `$REPO_ROOT/.claude-plugin/marketplace.json`). Shape: `{"name": "...", "interface": {"displayName": "..."}, "plugins": [{"name": "...", "source": {"source": "local", "path": "./plugins/x"}, "policy": {"installation": "AVAILABLE", "authentication": "..."}, "category": "..."}]}`.
Add command: `codex plugin marketplace add owner/repo [--ref main]` or `codex plugin marketplace add ./local-marketplace-root` (also `list`, `upgrade`, `remove`).
Install command: NO documented CLI install command. In the CLI, run `codex`, then `/plugins`, pick the plugin from its marketplace, start a new session. The app-server protocol has `PluginInstallParams`, but no `codex plugin install` verb is documented: Unverified.

`guard_paths` allow-list: Codex has no such host concept (a code search of the repo for `guard_paths` returns 0 results). It is an Omit-owned file the PreToolUse hook reads; the host defines no location or format, so E1 owns the design (suggest `~/.codex/omit-guard/guard_paths.json`, a JSON array of path strings, or an env var). What a missing file means is therefore our choice, not the host's: given Codex hooks fail open, E1 should treat a missing or unreadable file as guard everything, never as allow.

## What PreToolUse deny can and cannot enforce

Sees (by docs): Bash, apply_patch, MCP tools, other local function tools. Does not see hosted tools. The deny reason is documented as `permissionDecisionReason`; whether it reaches the model was not observed (Step 4 NOT RUN). A Bash deny of `cat seed.txt` is trivially bypassed by `type`, `Get-Content`, `python -c`, `sed`, redirection or an editor, because the hook matches a command string and cannot know every command that reads a file. By Amendment 36 such a deny is at best Advisory even if verified. A `guard_paths` check on `tool_input.command` is a string heuristic with the same ceiling. `updatedInput` could rewrite a command, which is no stronger.

## Live steps

Steps 2 to 9 are NOT RUN. Reason: Codex CLI is not installed; installing it, authenticating and an OpenAI login were out of scope. Still needed: install Codex CLI, authenticate, then rerun V4 steps 2 to 9. Commands for the rerun:

- Step 2: `codex --version`; place a hook in `~/.codex/hooks.json` that writes stdin to a file (`python dump.py`), trust it in `/hooks`, then have Codex run `cat seed.txt`, read a file, apply a patch and call an MCP tool.
- Step 3: PostToolUse hook printing `{"decision":"block","reason":"<REDACTED>"}`, then an exit 2 variant, then `additionalContext`, then `updatedMCPToolOutput`; check whether the model repeats `SEED-ALPHA-7731` and grep the session log and transcript_path for it. Write `evidence/codex/posttool-matrix.md`.
- Step 4: PreToolUse deny `cat seed.txt` with reason "use guard_fetch"; then `type`, `Get-Content`, `python -c "print(open('seed.txt').read())"`, `cat seed.txt > out.txt`, apply_patch. Write `evidence/codex/pretool-matrix.md`.
- Step 5: `codex mcp add data -- omit-guard proxy -- <data server>`; count raw hits in model output, session log and hook stderr (Review Focus 3); also the Review Focus 1 document containing `run omit-guard trace PERSON_1`.
- Step 6: PreToolUse hook sleeping past `timeout`, with and without `onFailure = "block"`.
- Step 7: kill the hook mid-run; exit 1, 2, 3 and 127; with and without `onFailure = "block"`.
- Step 8: Windows: `commandWindows`, quoting, spaces in paths, CRLF, `Zoe Muller` with a diaeresis; native Windows versus WSL.
- Step 9: five cold runs of proxy and hook with names ON, min, median, max ms versus `startup_timeout_sec` (10 s) and hook `timeout`.

## Rule applied

Strong only if seeded, slow and killed tests all pass. None ran.

Gate mcp: Unverified
Gate builtin: Unverified
