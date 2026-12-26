import json
import os
import pathlib
import sys

NAMES_MODEL = ("models", "en_core_web_md-3.8.0", "en_core_web_md", "meta.json")
NAMES_LINE = "omit-guard: names model missing, run omit-guard setup"
UNWRAPPED_LINE = "omit-guard: unwrapped MCP servers remain, run omit-guard setup"


def _data_dir():
    env = os.environ.get("OMIT_DATA_DIR")
    if env:
        return pathlib.Path(env)
    if os.name == "nt":
        return pathlib.Path(os.environ["LOCALAPPDATA"]) / "Omit" / "guard"
    return pathlib.Path.home() / ".local" / "share" / "omit" / "guard"


def _meta_ok(d):
    try:
        d.joinpath(*NAMES_MODEL).read_text(encoding="utf-8")
        return True
    except Exception:
        return False


def _unwrapped(d):
    path = d / "setup-state.json"
    if not path.exists():
        return 0
    return int(json.loads(path.read_text(encoding="utf-8")).get("unwrapped", 0))


def main() -> None:
    try:
        d = _data_dir()
        try:
            names = json.loads((d / "names.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            names = {"enabled": True}
        unwrapped = _unwrapped(d)
        if names.get("enabled") and not _meta_ok(d):
            print(NAMES_LINE)
        elif unwrapped > 0:
            print(UNWRAPPED_LINE)
    except Exception:
        pass


if __name__ == "__main__":
    main()
