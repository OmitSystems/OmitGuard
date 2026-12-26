# Hermes Agent host facts (B0, spike S0)

The evidence files cited on this page are not part of the public repository.

Source of truth for B1. Every fact below comes from the NousResearch/hermes-agent source tree (tag v0.23.5, commit a428f5344f777ccafe389c79d5b09384abef1437, clean checkout) or from a run on a real install on Windows 11, date 2026-12-02. Paths are relative to the repo root unless stated. Anything not confirmed on a real install is marked UNVERIFIED. Experiment evidence is in `docs/decisions/2026-12-02-hermes-spike-s0-evidence/`; the decision is in `docs/decisions/2026-12-02-hermes-spike-s0.md`.

## Install facts

- Real install used: Hermes Agent v0.23.5 (2026.9.24), install method git, Python 3.14.9, installed by the Windows setup program. Install directory `%LOCALAPPDATA%\hermes\hermes-agent`. The data directory on this install is `%LOCALAPPDATA%\hermes` (not `~/.hermes`, which the docs name). It resolves as `HERMES_HOME` env var, else the platform default (`hermes_constants.py` `get_hermes_home`, line 208).
- All experiments ran against an isolated `HERMES_HOME` under the scratchpad, never the real data directory.
- Plugin sources, later overriding earlier (hermes_cli/plugins.py module docstring, lines 3 to 7): bundled `<repo>/plugins/<name>/`, user `$HERMES_HOME/plugins/<name>/`, project `./.hermes/plugins/<name>/` (opt-in via `HERMES_ENABLE_PROJECT_PLUGINS`), and pip packages in the entry-point group `hermes_agent.plugins` (`ENTRY_POINTS_GROUP`, hermes_cli/plugins_discovery.py line 29).
- Plugins are opt-in: `plugins.enabled` in `config.yaml` is an allow-list and `plugins.disabled` wins over it (hermes_cli/plugins_discovery.py lines 112 to 130, `_get_disabled_plugins` and `_get_enabled_plugins`). `hermes plugins install ... --enable` and `hermes plugins enable <name>` write it.

### Install command (VERIFIED on a real install, from a local git repo)

```
hermes plugins install <identifier> [--force] [--ref COMMIT_SHA] [--no-deps | --yes-deps] [--enable | --no-enable]
```

`<identifier>` is a catalog name, a Git URL, or `owner/repo[/subdir]` shorthand (hermes_cli/plugins_cmd.py `_resolve_git_url`, lines 305 to 341; a `#subdir` fragment also works on any URL). `owner/repo` resolves to `https://github.com/owner/repo.git`. `--ref` takes one immutable 40-character commit SHA. `file://` and `http://` URLs are accepted with a security warning.

Verified: `hermes plugins install "file:///<path>/repo#adapters/hermes" --yes-deps --enable` from a local git repo whose `adapters/hermes/` held `plugin.yaml` and `__init__.py` installed to `$HERMES_HOME/plugins/spike/` and enabled it (evidence: raw-install-transcript.txt). The target directory name came from the manifest `name`, not the subdirectory name. A public `owner/repo` install over the network was not run: UNVERIFIED.

Other verified commands: `hermes plugins list`, `hermes plugins enable|disable <name>`, `hermes plugins remove <name>`, `hermes plugins doctor <path-or-id>` (reported "OK: runtime discovery, manifest parsing, import, and registration passed" with "1 tool(s), 2 hook(s)" for the spike plugin).

### Repo layout the installer expects

A directory containing `plugin.yaml` and `__init__.py` exposing `register(ctx)`, at the repo root or in a subdirectory named by `owner/repo/path` or `#path` (docs, website/docs/developer-guide/plugins/index.md; installer warns when none of `plugin.yaml`, `plugin.json`, `__init__.py` exist, hermes_cli/plugins_cmd_install.py lines 583 and 717-718). Manual alternative, VERIFIED: copy the directory to `$HERMES_HOME/plugins/<name>/` and enable it.

Trap (VERIFIED): the CLI runs the agent inside a persistent background Hermes process. After editing plugin code in place, the old code kept running until `hermes plugins disable <name>` then `hermes plugins enable <name>`. Environment variables set on the `hermes chat` command line did not reach the hook either (the hook ran in that background process). Drive tests through a control file, not env vars.

Trap (VERIFIED): Hermes' deferred tool search (`tools.tool_search.enabled`, default auto) replaces plugin tools with the bridge `tool_search`, `tool_describe`, `tool_call` in the model's tool list. `transform_tool_result` still fires with the real tool name (raw-q2b-bridge-capture.jsonl).

## plugin.yaml schema

Parsed by `parse_manifest_file` (hermes_cli/plugins_manifest.py line 551). Unknown keys never fail loading (warned). In code every key is optional: `name` defaults to the directory name, others to empty. For catalog admission (`hermes plugins validate`) `name`, `version` and `description` are required (hermes_cli/plugin_validate.py lines 104 to 111). Known keys (`_KNOWN_MANIFEST_FIELDS`, plugins_manifest.py line 32):

| Key | Required | Meaning |
|---|---|---|
| `name` | optional in code, required for catalog | plugin id; install directory name |
| `version` | optional in code, required for catalog | string |
| `description` | optional in code, required for catalog | string |
| `author` | optional | string or mapping |
| `kind` | optional | one of `standalone` (default), `backend`, `exclusive`, `platform`, `model-provider` |
| `provides_tools` | optional | list of tool names `register()` registers; used by `validate` and listings, does not gate loading |
| `provides_hooks` | optional | list of hook names; `hooks:` is an accepted alias |
| `requires_env`, `optional_env` | optional | env var gates and install prompts |
| `requires_hermes` | optional | Hermes version constraint, checked at install |
| `manifest_version` | optional | 1 or 2 (max supported 2) |
| `api_version` | optional | plugin API generation |
| `requires_plugins` | optional | advisory dependencies |
| `python_dependencies` / `pip_dependencies` / `external_dependencies` | optional | declared requirements, consent at install |
| `python_runtime` | optional | `external` for a self-managed interpreter |
| `config_schema`, `config_keys` | optional | plugin settings description |
| `capabilities` | optional | privileged host surfaces needing consent (for example `tools.override`) |
| `platforms`, `label`, `license`, `homepage`, `tags`, `emits`, `listens`, `hermes`, `depends`, `provides_locales`, `provides_browser_providers`, `provides_web_providers`, `requires_auth`, `oauth` | optional | other metadata |

Minimum that was run on the real install and passed `plugins doctor`:

```yaml
name: spike
version: 0.0.1
description: throwaway S0 spike
provides_tools:
  - seed_tool
provides_hooks:
  - transform_tool_result
  - transform_llm_output
```

## Registration API

The loader imports the plugin module and calls `register(ctx)` once (hermes_cli/plugins_loader.py `_load_plugin` line 585, `register` lookup line 642). If `register` raises, the plugin is disabled and Hermes continues (docs).

`ctx.register_tool` (hermes_cli/plugins_context.py lines 282 to 286):

```python
def register_tool(
    self, name: str, toolset: str, schema: dict, handler: Callable,
    check_fn: Callable | None = None, requires_env: list | None = None, is_async: bool = False,
    description: str = "", emoji: str = "", override: bool = False,
) -> Optional[PluginRegistration]
```

- `schema` is the OpenAI-style function description: `{"name": ..., "description": ..., "parameters": {JSON schema object}}`. VERIFIED: `{"name": "seed_tool", "description": "...", "parameters": {"type": "object", "properties": {}}}` registered and was offered to the model.
- `handler(args: dict, **kwargs) -> str`: receives the model's arguments as a dict, returns a JSON string, must not raise, accepts `**kwargs` (docs "Key rules for handlers"; VERIFIED with a handler returning `json.dumps({...})`).
- A name already claimed by another toolset is rejected unless `override=True`, which needs `plugins.entries.<plugin_id>.allow_tool_override: true` (plugins_context.py lines 287 to 303).

`ctx.register_hook(hook_name, callback, *, hold_stream=False)` (plugins_context.py line 799). Unknown hook names warn but are stored.

`ctx.register_cli_command(name, help, setup_fn, handler_fn=None, description="")` (plugins_context.py lines 490 to 493). `setup_fn(subparser)` builds the argparse tree for `hermes <name>`; `handler_fn(args)` becomes `set_defaults(func=...)`. VERIFIED: `register_cli_command(name="omit", ...)` with a `trace` subparser ran as `hermes omit trace <token>` (evidence: q1b-cli.md).

## Hook signatures (quoted from source)

How callbacks are invoked (hermes_cli/plugins_dispatch.py lines 250 to 273): `callback(**kwargs)`. A callback that declares `**kwargs` gets every field; a narrow signature gets only the names it declares. An `async def` callback is resolved (`resolve_plugin_command_result`), so sync and async are both accepted. Return values: only non-`None` results are collected (line 275 docstring).

`transform_tool_result` (declared in `VALID_HOOKS`, hermes_cli/plugins.py line 116; fired at model_tools.py lines 894 to 910, called at line 1015):

```python
hook_results = invoke_hook("transform_tool_result", tool_name=function_name, args=function_args,
                           result=result, **ids.hook_kwargs(), duration_ms=duration_ms,
                           status=status, error_type=error_type, error_message=error_message)
return next((r for r in hook_results if isinstance(r, str)), result)
```

- Parameters, keyword only: `tool_name: str`, `args: dict`, `result` (a str for registry tools), `task_id`, `session_id`, `conversation_id`, `tool_call_id`, `turn_id`, `api_request_id`, `duration_ms: int`, `status: str`, `error_type: str | None`, `error_message: str | None`, `telemetry_schema_version`. VERIFIED live: the callback received `tool_name`, `args`, `result` plus `api_request_id, conversation_id, duration_ms, error_message, error_type, session_id, status, task_id, telemetry_schema_version, tool_call_id, turn_id`.
- Return: a `str` replaces the result (first string wins across plugins). `None` or any non-str leaves the result unchanged. VERIFIED.
- Receives the tool name and arguments: yes.
- Sync, runs on a worker thread with a 30 s cap (`plugins.hook_callback_timeout`).
- Fail open: exception, timeout and a 60 s suppression window after a timeout all deliver the RAW result (q4-failure.md). Runs after `post_tool_call` and before the result enters history.

`transform_llm_output` (VALID_HOOKS line 118; fired by `apply_llm_output_transform`, agent/turn_finalizer.py lines 524 to 560):

- Parameters, keyword only: `response_text: str`, `session_id: str`, `model: str`, `platform: str`, `turn_id`, `telemetry_schema_version`. VERIFIED live.
- Return: a non-empty `str` replaces the reply; `None` or empty leaves it unchanged.
- The replacement is stored in history and replayed next turn (Q3). Omit Agent Guard registers this hook only to append a warning to a reply that contains placeholders (never to restore values). Registration is covered by unit tests with a fake context; it was not run on a live Hermes.

`register_hook` and `register_cli_command`: see Registration API above.

## Verdicts

Hermes can never be Strong: `transform_tool_result` fails open on exception, on a 30 s hang and for 60 s after a timeout (the hook is not called at all in that window). The B1 plugin wraps the hook in try/except, self-times-out at 10 s in a worker thread, refuses once 3 timed-out workers are still alive, and returns the fixed withheld string. A killed or never-loaded hook still delivers the raw result.

Live evidence on a real Hermes v0.23.5 is in `evidence/hermes/live-run-2026-12-16.md`: install, doctor with 4 tools and 1 hook, a seeded run where the model received placeholders only, and how the package becomes importable (uv into the Hermes venv, no direct URL dependencies). All three requirements below are met for builtin Advisory; mcp stays Unverified because MCP-server tools through the hook were not run.

Earlier evidence: with the throwaway spike plugin the seeded value was redacted live (direct and `tool_call` bridge) and absent from history, state.db, logs and provider payloads (spike Q2, Q5); the B1 gate and tools pass unit tests and a subprocess leak probe. The B1 plugin itself was never installed in a real Hermes.

To move `builtin` to Advisory, all of these are required:
1. `hermes plugins install` of this plugin on a real Hermes, then `hermes plugins doctor` reporting OK with 4 tools and 1 hook.
2. A live seeded run with THIS plugin showing the model received the placeholder.
3. A recorded answer to how `omit_guard` becomes importable inside Hermes' own Python interpreter (`plugin.yaml` declares no `python_dependencies`); until then loading may fail.

MCP-server tools through the hook were not run live. Reply restoration is not shipped (Q3 NO-GO). Images inside a multimodal dict result are not redacted and the result is passed as text, so image content is not covered. `hermes omit trace` is refused when `HERMES_AGENT`, `AI_AGENT` or `HERMES_SESSION_ID` is set (Hermes exports the first two into agent shell commands, tools/environments/base_session_env.py); this is a hygiene check, not a security boundary.

Gate mcp: Unverified
Gate builtin: Advisory
