import os
import runpy
import sys
from pathlib import Path
from typing import Sequence

from .errors import GuardError

HOOK_FILES = {"post-tool-use": "post_tool_use.py", "pre-tool-use": "pre_tool_use.py", "session-start": "session_start.py"}


def _script(name: str, plugin_root: Path | None) -> Path:
    root = plugin_root if plugin_root is not None else os.environ.get("CLAUDE_PLUGIN_ROOT")
    if not root:
        raise GuardError("GUARD_SOURCE_UNREADABLE")
    script = Path(root) / "hooks" / HOOK_FILES[name]
    if not script.is_file():
        raise GuardError("GUARD_SOURCE_UNREADABLE")
    return script


def run_hook(name: str, *, plugin_root: Path | None = None) -> int:
    script = _script(name, plugin_root)
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as e:
        if isinstance(e.code, int) and e.code:
            raise GuardError("GUARD_HOOK_FAILED") from None
    except Exception:
        raise GuardError("GUARD_HOOK_FAILED") from None
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1 or argv[0] not in HOOK_FILES:
        print("GUARD_BAD_ARGUMENT", file=sys.stderr)
        return 2
    try:
        return run_hook(argv[0])
    except GuardError as e:
        print(e.code, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
