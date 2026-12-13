import sys, types
# Stub heavy optional deps so pure-helper tests run without network or browsers.
for name in ("bs4",):
    if name not in sys.modules:
        try:
            __import__(name)
        except ModuleNotFoundError:
            m = types.ModuleType(name); m.BeautifulSoup = object; sys.modules[name] = m
try:
    import playwright.sync_api  # noqa
except ModuleNotFoundError:
    pw = types.ModuleType("playwright"); api = types.ModuleType("playwright.sync_api")
    api.Error = type("Error", (Exception,), {}); api.sync_playwright = lambda: None
    pw.sync_api = api; sys.modules["playwright"] = pw; sys.modules["playwright.sync_api"] = api
sys.path.insert(0, "src")
