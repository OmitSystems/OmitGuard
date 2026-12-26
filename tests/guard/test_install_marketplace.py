import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_root_marketplace_has_one_plugin_and_existing_source():
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert marketplace["name"] == "omit" and len(marketplace["plugins"]) == 1
    assert marketplace["plugins"][0] == {"name": "omit-guard", "source": "./packages/omit-guard/adapters/claude"}
    assert (ROOT / marketplace["plugins"][0]["source"]).is_dir()


def test_public_export_contains_exactly_one_marketplace(tmp_path):
    dest = tmp_path / "public"
    result = subprocess.run([sys.executable, str(ROOT / "tools" / "export_public.py"), str(dest)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    marketplaces = list(dest.rglob("marketplace.json"))
    assert marketplaces == [dest / ".claude-plugin" / "marketplace.json"]
    assert (dest / "packages" / "omit-guard" / "adapters" / "claude" / "hooks" / "hooks.json").is_file()


@pytest.mark.skipif(shutil.which("claude") is None, reason="Claude Code is not installed")
def test_claude_validates_exported_marketplace(tmp_path):
    dest = tmp_path / "public"
    subprocess.run([sys.executable, str(ROOT / "tools" / "export_public.py"), str(dest)], check=True, capture_output=True)
    result = subprocess.run(["claude", "plugin", "validate", str(dest)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
