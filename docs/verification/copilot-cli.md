# GitHub Copilot CLI verification (V2)

The evidence files cited on this page are not part of the public repository.

Status: DOCS-ONLY. Copilot CLI is not installed on this machine and was not installed, authenticated or run. Steps 2 to 8 are NOT RUN. Every claim below is from documentation and is Unverified-by-test.

Sources, all fetched 2026-12-03 (read-only `gh api` on the public repo, raw markdown with Liquid tags, github/docs `main` at commit `6df4d01f8e8fb1fb0512441818e1f1b54c3edf12`). Raw copies are in `docs/verification/evidence/copilot-cli/`.

- Hooks reference: `content/copilot/reference/hooks-reference.md` (published at https://docs.github.com/en/copilot/reference/hooks-configuration), copy `evidence/copilot-cli/hooks-reference.raw.md`
- Plugin reference: `content/copilot/reference/copilot-cli-reference/cli-plugin-reference.md`, copy `evidence/copilot-cli/cli-plugin-reference.raw.md`
- Creating a plugin: `content/copilot/how-tos/copilot-cli/customize-copilot/plugins-creating.md`, copy `evidence/copilot-cli/plugins-creating.raw.md`
- MCP servers: `content/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers.md` (read, not copied)
- CLI repo README (install commands): https://raw.githubusercontent.com/github/copilot-cli/main/README.md, copy `evidence/copilot-cli/readme-install.txt`. The CLI repo has no `docs/` directory; hooks are documented only in github/docs.

Host version tested: none (not installed). OS: Windows 11.

## Host facts

Everything here is Unverified-by-test.

### Spec 3.3 names

- `postToolUse` exists (PascalCase alias `PostToolUse` selects the VS Code compatible payload). Confirmed in docs, not by test.
- `modifiedResult` exists in `postToolUse` output. Confirmed in docs, not by test.
- Neither name is WRONG. The spec 3.3 row stays Unverified.

### Hook config

- Config is JSON, `{"version": 1, "hooks": {"<event>": [entry, ...]}}`, optional `disableAllHooks`.
- Locations loaded and combined (policy, user, project, plugins): policy `/etc/github-copilot/policy.d/*.json` or `C:\ProgramData\GitHub\Copilot\policy.d\*.json` (or `HKLM\Software\Policies\GitHub\Copilot`); repo `.github/hooks/*.json`; user `~/.copilot/hooks/*.json` (`%USERPROFILE%\.copilot\hooks\`, or `$COPILOT_HOME/hooks/`); inline `hooks` field in `.github/copilot/settings.json`, `.github/copilot/settings.local.json`, `~/.copilot/settings.json` (also `.claude/settings.json` and `.claude/settings.local.json` in the repo); plugin `hooks.json` or `hooks/hooks.json`.
- Command entry keys: `type` ("command", default), `bash`, `powershell`, `command` (cross-platform fallback; `windows`, `linux`, `osx` override it per platform), `exec` plus `args` (CLI only, no shell, do not combine with bash/powershell/command), `cwd`, `env`, `timeoutSec` (`timeout` is an alias, `timeoutSec` wins), `matcher` on events that support it. HTTP entries: `type: "http"`, `url`, `headers`, `allowedEnvVars`, `timeoutSec`. Prompt entries: `type: "prompt"`, `prompt`, `sessionStart` only.
- Event names, camelCase and PascalCase pairs: `sessionStart`, `sessionEnd`, `userPromptSubmitted`/`UserPromptSubmit`, `userPromptTransformed`, `preToolUse`/`PreToolUse`, `postToolUse`/`PostToolUse`, `postToolUseFailure`/`PostToolUseFailure`, `permissionRequest`, `agentStop`/`Stop`, `subagentStart`, `subagentStop`, `errorOccurred`, `preCompact`, `notification`.

### postToolUse

- camelCase stdin: `{sessionId, timestamp (epoch ms), cwd, toolName, toolArgs, toolResult: {resultType: "success", textResultForLlm}}`.
- PascalCase `PostToolUse` stdin: `{hook_event_name, session_id, timestamp (ISO 8601), cwd, tool_name, tool_input, tool_result: {result_type, text_result_for_llm}}`.
- Stdout output: `{"modifiedResult": {"resultType": "success", "textResultForLlm": "..."}, "additionalContext": "..."}`. `modifiedResult` must have `resultType: "success"`; with `"failure"` the failure routes downstream and `postToolUseFailure` fires. `{}` or empty keeps the original. `additionalContext` is appended after the tool output, joined across hooks, capped at 10 KB.
- Docs: "`modifiedResult` is honored by both SDK programmatic hooks and command/HTTP config-file `postToolUse` hooks."
- Matcher: regex on `toolName`, compiled `^(?:PATTERN)$`, full-name match, invalid regex skips the hook, omit to match every tool. Documented runtime tool names include `bash`, `powershell`, `view`, `create`, `edit`, `grep`, `glob`, `web_fetch`, `task`, `ask_user`.
- Failed tools fire `postToolUseFailure` (stdin has `error`), not `postToolUse`.
- Output must be one JSON document on stdout; lines that are single-line `{"type":"progress",...}` objects are stripped first. Empty or unparseable output is treated as no output (original result kept). Output cap 10 MiB per invocation.

### Built-in vs MCP: UNRESOLVED

The docs do not say whether `postToolUse` fires for, or `modifiedResult` is honored for, built-in tools, MCP tools, or both. No tool kind is excluded in text, and the documented `toolName` list is built-ins only. How an MCP tool is named in `toolName` is not documented. Both need a live run (step 3).

### preToolUse deny exists

- stdin: `{sessionId, timestamp, cwd, toolName, toolArgs}` (PascalCase: `tool_name`, `tool_input`).
- Output: `permissionDecision` (`allow`, `deny`, `ask`), `permissionDecisionReason`, `modifiedArgs`. Multiple hooks: any `deny` blocks. Under cloud agent `ask` becomes `deny`.
- PascalCase `PreToolUse` uses Claude matcher semantics and maps `view` to `Read`, `bash`/`powershell` to `Bash`, `edit` to `Edit`, `create` to `Write`, `web_fetch` to `WebFetch`, `task` to `Agent`.

### Failure semantics

- Default `timeoutSec` is 30. No maximum is documented.
- Exit 0: stdout parsed as JSON. Exit 2: warning (stderr shown), run continues; for `preToolUse` and `permissionRequest` it is a deny. Other non-zero: logged, run continues (fail-open), except `preToolUse` which denies.
- Timeout: process killed, error logged, execution continues, fail-open for every event including `preToolUse`.
- So for `postToolUse` a crash, non-zero exit, empty or invalid output, or timeout all let the ORIGINAL result through. The docs give no way to make `postToolUse` fail closed. Per the Rule applied this blocks Strong on the Killed and Slow tests unless a live run shows otherwise. Fail-closed has to come from a `preToolUse` deny (documented fail-closed on crash and exit 2, but fail-open on timeout) or from the proxy.
- HTTP `preToolUse` hooks are fail-open on network error, timeout and non-2xx.

### Plugin manifest and layout

Two formats, selected by `$schema` in `plugin.json`.

Agent Plugins 1.0 (manifest has `$schema` of `https://agent-plugins.org/schemas/1.0.0/plugin.schema.json` or `1.1.0`):
- `plugin.json` at the plugin root. Closed schema, only these keys: `$schema` (required), `name` (required, 1 to 64 chars, lowercase letters, digits, hyphens, periods, no `--` or `..`), `version`, `description`, `author` (`name`, `email`, `url`), `homepage`, `repository`, `license`, `keywords`, `extensions` (map keyed by reverse-domain namespace). Unknown top-level keys are reported and ignored. An unsupported Agent Plugins version is rejected, contributing nothing.
- Skills: `skills/<name>/SKILL.md`, fixed path.
- MCP servers: `mcp.json` at the root, with `$schema` `https://agent-plugins.org/schemas/1.0.0/mcp.schema.json` and `{"mcpServers": {name: {type: "stdio"|"streamable-http"|"sse", command, args, cwd, env}}}`. For stdio, `${PLUGIN_ROOT}` and `${PLUGIN_DATA}` are expanded in `args`, `env` values and `cwd` (aliases `CLAUDE_PLUGIN_DATA`, `COPILOT_PLUGIN_DATA`). Remote server values are not expanded.
- Hooks: `com.github.copilot/hooks/hooks.json` (client-specific; agents in `com.github.copilot/agents/`, commands `com.github.copilot/commands/`, rules `.../rules/`, LSP `.../lsp.json`).

Legacy (no Agent Plugins `$schema`):
- Manifest searched in order: `.plugin/plugin.json`, `plugin.json`, `.github/plugin/plugin.json`, `.claude-plugin/plugin.json`.
- Keys: `name` (required, kebab-case, max 64), `description` (max 1024), `version`, `author`, `homepage`, `repository`, `license`, `keywords`, `category`, `tags`, plus component paths `agents` (default `agents/`), `skills` (default `skills/`, root `SKILL.md` fallback), `commands`, `hooks` (path or inline object; default `hooks.json` or `hooks/hooks.json`), `extensions`, `mcpServers` (path or inline; default `.mcp.json` or `.github/mcp.json`), `lspServers`.
- Example from docs: `{"name": "my-dev-tools", "description": "...", "agents": "agents/", "skills": ["skills/", "extra-skills/"], "hooks": "hooks.json", "mcpServers": ".mcp.json"}`.
- Suggestion for E2 (judgement, not a doc claim): the legacy format is the one whose docs show a manifest key for hooks; Agent Plugins 1.0 puts hooks at `com.github.copilot/hooks/hooks.json`. Either works per docs; pick one and verify with `copilot plugin list` plus a live hook fire.

### Install and registration

- Plugin install: `copilot plugin install SPEC` (alias `add`; `copilot plugins` is a legacy alias). SPEC is `plugin@marketplace`, `OWNER/REPO`, `OWNER/REPO:PATH/TO/PLUGIN`, a git URL, or a local path such as `./my-plugin`. Local-path installs are cached; reinstall to pick up edits. Others: `copilot plugin list [--json]`, `uninstall NAME`, `update NAME|--all`, `enable NAME`, `disable NAME`, `copilot plugin marketplace add|list|browse|update|remove`.
- Installed to `~/.copilot/installed-plugins/MARKETPLACE/PLUGIN-NAME` or `~/.copilot/installed-plugins/_direct/SOURCE-ID/`.
- Marketplace manifest `marketplace.json` (also `.plugin/`, `.github/plugin/`, `.claude-plugin/`).
- Standalone MCP registration without a plugin: `copilot mcp add`, or `~/.copilot/mcp-config.json` as `{"mcpServers": {name: {"type": "local"|"http", "command", "args", "env", "tools": ["*"]}}}`; project files `.mcp.json` or `.github/mcp.json`. `.vscode/mcp.json` is not read.
- Installing the CLI itself (not run): `npm install -g @github/copilot`, `winget install GitHub.Copilot`, `brew install copilot-cli`, `curl -fsSL https://gh.io/copilot-install | bash`. Auth: `/login` in the CLI, or a PAT.

## Strength cells

| Cell | Value |
|---|---|
| postToolUse rewrite | Unverified |
| MCP tools via proxy | Unverified |
| guard_fetch | Unverified |
| built-in tools | Unverified |

Rule applied: Strong only if seeded, slow and killed tests all pass. None ran. Docs alone also indicate postToolUse is fail-open on crash and timeout, so Strong is unlikely for the hook row.

## Live steps

| Step | Status | Reason |
|---|---|---|
| 2 Real install | NOT RUN | Copilot CLI not installed; still needed: install, authenticate, then rerun V2 steps 2 to 8 |
| 3 Rewrite matrix | NOT RUN | same |
| 4 Seeded value | NOT RUN | same |
| 5 Slow hook | NOT RUN | same |
| 6 Killed hook | NOT RUN | same |
| 7 Windows behaviour | NOT RUN | same |
| 8 Cold start vs timeout | NOT RUN | same |

Commands for the user or a later session (scratch dir outside the repo):

```
npm install -g @github/copilot
copilot --version
copilot            # then /login
```

Step 2 hook, `~/.copilot/hooks/dump.json`, with a script that appends stdin to a file and prints `{}`:

```
{"version": 1, "hooks": {"postToolUse": [{"type": "command", "powershell": "python C:/scratch/dump.py", "timeoutSec": 30}]}}
```

Then in one session run a built-in file read (`view`), a shell command (`powershell`), and an MCP tool call; compare the dumped stdin field list with the Host facts above, in particular the `toolName` of the MCP tool.

Step 3: change the script to print `{"modifiedResult": {"resultType": "success", "textResultForLlm": "REPLACED"}}` and ask the model to quote the tool output, per tool kind; grep `~/.copilot` session logs for `SEED-ALPHA-7731`.

Step 4: register `omit-guard proxy -- <data server>` as an MCP server (`copilot mcp add`) and call `guard_fetch`; count raw hits of `SEED-ALPHA-7731` and `jane.roe@example.com` in the model-visible output, session log and hook stderr.

Step 5: hook sleeps longer than `timeoutSec` (set 2); record whether the original reaches the model. Step 6: kill the hook mid-run, and exit with 1, 2 and 3; record whether raw output reaches the model.

Step 7: set `powershell` and `bash` fields, test a path with spaces, CRLF output, and the seeded name Zoe Muller with a u-diaeresis. Step 8: time five cold hook runs, record min, median, max ms against `timeoutSec`; also run with the names model missing and check for `GUARD_NAMES_MODEL_MISSING` text and zero raw output.

## Plan defects

- The task file says evidence goes in `docs/verification/copilot-cli-evidence/`; the dispatch said `docs/verification/evidence/copilot-cli/`. The latter was used.
- Step 1 says "from the raw docs and a real install"; a real install was impossible here, so Host facts are docs-only and E2 must treat plugin layout as Unverified-by-test.
- The task file speaks of a single rewrite field; the docs show `modifiedResult` plus `additionalContext`, `preToolUse` `modifiedArgs`, and no statement that `postToolUse` covers built-ins.

Gate mcp: Unverified
Gate builtin: Unverified
