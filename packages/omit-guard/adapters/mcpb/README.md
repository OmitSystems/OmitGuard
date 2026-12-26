Omit Guard for Claude Desktop: a stdio MCP server in an `.mcpb` bundle that carries its dependencies and the pinned names model, so it starts with names on and never touches the network.
Strength is Unverified: it was not run inside Claude Desktop, which has no output rewrite hook, so the model can still read raw files through its other tools; use `guard_fetch` for sensitive sources.
Build one bundle per platform with `python build_bundle.py --platform win32|darwin`; it needs Python 3.11 on the host and prints the measured size. To add names later or reinstall, run `omit-guard names install`.
