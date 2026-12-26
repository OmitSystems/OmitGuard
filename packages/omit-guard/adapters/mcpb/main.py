import pathlib
import platform
import sys

_server = pathlib.Path(__file__).resolve().parent
_lib = _server / "lib-x86_64" if platform.machine().lower() in ("x86_64", "amd64") and (_server / "lib-x86_64").is_dir() else _server / "lib"
sys.path.insert(0, str(_lib))

from omit_guard.mcp_server import main

raise SystemExit(main())
