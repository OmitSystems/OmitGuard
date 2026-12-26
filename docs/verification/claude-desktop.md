# Claude Desktop host verification (D2)

Claude Desktop runs the Omit Guard `.mcpb` bundle as a stdio MCP server only. It has no hook surface the bundle can use, so there is no output rewrite step in front of the model, and no V task covers it. Nothing here was run inside Claude Desktop: the host was not available, so every host behaviour below is read from documentation or Unverified.

## What was checked

- Bundle format, read from the mcpb manifest spec (`MANIFEST.md`, manifest_version 0.3): `server.type` is one of `node`, `python`, `binary`, `uv`; a `python` bundle must carry all dependencies in `server/lib` or `server/venv`; `uv` has the host install dependencies from `pyproject.toml`; `binary` is a self-contained executable.
- Offline decision: `uv` is rejected because the host fetches dependencies, so the bundle would need the network. `binary` is rejected for now because a frozen spacy build per platform cannot be built or tested here. `python` with a per-platform `server/lib` (win32 and darwin, darwin with arm64 and x86_64 wheel sets) carries every dependency and the pinned `en_core_web_md` wheel, so it never downloads. Its one host requirement is a Python 3.11 interpreter on PATH; that requirement is not network access.
- A real win32 build was made and unpacked: 103.0 MB bundle including a 33.5 MB model wheel. In that unpacked bundle a fresh data directory reached names `on` from the bundled wheel and `guard_redact` replaced a name and an email.

## Unverified

- How Claude Desktop substitutes an unset optional `user_config.data_dir` in `mcp_config` env.
- That Claude Desktop finds a Python 3.11 interpreter for a `python` server on a clean machine, and the darwin bundle (not built here).
- Whether Desktop keeps the server's cwd unrelated, which is why the manifest sets `OMIT_GUARD_SESSION=claude-desktop`.

## Reason for the verdict

Unverified for MCP tools and for the built-in tool surface: nothing was run inside Claude Desktop. Desktop has no hook to stop the model reading raw files through its other tools, so the best this could be is Advisory, and that needs a run in the real host.

Gate mcp: Unverified
Gate builtin: Unverified
