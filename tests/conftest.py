import sys
import types

# Stub heavy optional deps so pure-helper tests run without network or browsers.
for name in ("bs4",):
    if name not in sys.modules:
        try:
            __import__(name)
        except ModuleNotFoundError:
            m = types.ModuleType(name)
            m.BeautifulSoup = object
            sys.modules[name] = m
try:
    import playwright.sync_api  # noqa
except ModuleNotFoundError:
    pw = types.ModuleType("playwright")
    api = types.ModuleType("playwright.sync_api")
    api.Error = type("Error", (Exception,), {})
    api.sync_playwright = lambda: None
    pw.sync_api = api
    sys.modules["playwright"] = pw
    sys.modules["playwright.sync_api"] = api
sys.path.insert(0, "src")


import pytest as _pytest


@_pytest.fixture(autouse=True)
def _reset_transport(monkeypatch):
    monkeypatch.delenv("MCP_TRANSPORT", raising=False)
    monkeypatch.delenv("DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP", raising=False)
    import sys as _sys

    for _name, _mod in list(_sys.modules.items()):
        if _mod is not None and _name.startswith("datacuse_mcp_server"):
            if hasattr(_mod, "_RUNTIME_TRANSPORT"):
                _mod._RUNTIME_TRANSPORT = None
    yield
