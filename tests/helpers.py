"""Shared test doubles. No network, no credentials, no real browser."""

from __future__ import annotations

import importlib
import json
import sys


class FakeResponse:
    def __init__(
        self, json_data=None, text="", url="https://example.test/", status_code=200, content=b""
    ):
        self._json = json_data
        self.text = text
        self.url = url
        self.status_code = status_code
        self.content = (
            content
            or text.encode()
            or (
                json.dumps(json_data).encode()
                if json_data is not None and not isinstance(json_data, Exception)
                else b""
            )
        )

    def json(self):
        if isinstance(self._json, Exception):
            raise self._json
        return self._json

    @property
    def headers(self):
        return {}

    def iter_content(self, chunk_size=8192):
        data = self.content
        for i in range(0, len(data), chunk_size):
            yield data[i : i + chunk_size]

    def close(self):
        pass

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"{self.status_code} error", response=self)


def patch_everywhere(monkeypatch, name, value):
    """Patch `name` on server and every loaded submodule that bound it.

    Keeps tests valid across the server.py module split: patching only the
    re-export on `server` would miss the module that actually calls it.
    """
    patched = []
    for mod_name, module in list(sys.modules.items()):
        if module is None:
            continue
        if mod_name == "datacuse_mcp_server.server" or mod_name.startswith("datacuse_mcp_server."):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, value)
                patched.append(mod_name)
    assert patched, f"no module exposes {name!r}"
    return patched


def load_server():
    return importlib.import_module("datacuse_mcp_server.server")
