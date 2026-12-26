import importlib
import importlib.util
import pathlib
import sys

import pytest

HERMES_DIR = pathlib.Path(__file__).resolve().parents[4] / "packages" / "omit-guard" / "adapters" / "hermes"
NAME = "omit_hermes_plugin"


def load_plugin():
    spec = importlib.util.spec_from_file_location(NAME, HERMES_DIR / "__init__.py",
                                                  submodule_search_locations=[str(HERMES_DIR)])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[NAME] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeCtx:
    def __init__(self):
        self.tools, self.hooks, self.cli = {}, {}, {}

    def register_tool(self, name, toolset, schema, handler, **kw):
        self.tools[name] = (schema, handler)

    def register_hook(self, hook_name, callback, **kw):
        self.hooks[hook_name] = callback

    def register_cli_command(self, name, help, setup_fn, handler_fn=None, description=""):
        self.cli[name] = (setup_fn, handler_fn)


@pytest.fixture
def plugin():
    for m in [m for m in sys.modules if m == NAME or m.startswith(NAME + ".")]:
        del sys.modules[m]
    return load_plugin()


@pytest.fixture
def ctx(plugin):
    c = FakeCtx()
    plugin.register(c)
    return c


@pytest.fixture
def gate(plugin):
    return importlib.import_module(f"{NAME}.gate")


@pytest.fixture
def tools(plugin):
    return importlib.import_module(f"{NAME}.tools")


@pytest.fixture(autouse=True)
def _no_agent_env(monkeypatch):
    for v in ("HERMES_AGENT", "AI_AGENT", "HERMES_SESSION_ID"):
        monkeypatch.delenv(v, raising=False)
