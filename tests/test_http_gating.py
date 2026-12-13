"""Credential/browser tools are stdio-only by default; HTTP needs opt-in."""

import pytest
from helpers import patch_everywhere

from datacuse_mcp_server import server as s


@pytest.fixture
def http_mode(monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.delenv("DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP", raising=False)
    patch_everywhere(monkeypatch, "_RUNTIME_TRANSPORT", None)


def test_barcode_tools_refused_over_http(http_mode):
    for call in (
        lambda: s.get_library_account("123", "9999"),
        lambda: s.list_library_loans("123", "9999"),
        lambda: s.list_library_holds("123", "9999"),
        lambda: s.renew_library_items("123", "9999"),
        lambda: s.place_library_hold("ocpl:catalog:1", "123", "9999"),
    ):
        with pytest.raises(PermissionError, match="stdio"):
            call()


def test_browser_account_tools_refused_over_http(http_mode):
    for call in (
        lambda: s.open_library_login_browser(),
        lambda: s.check_library_login_status(),
        lambda: s.get_library_session_state(),
        lambda: s.close_library_browser_session(),
        lambda: s.get_library_account_browser(),
        lambda: s.list_library_loans_browser(),
        lambda: s.list_library_holds_browser(),
        lambda: s.renew_library_items_browser(),
        lambda: s.place_library_hold_browser("ocpl:catalog:1"),
        lambda: s.manage_library_book("x", action="place_hold"),
        lambda: s.manage_library_book("x", action="verify_hold"),
    ):
        with pytest.raises(PermissionError, match="stdio"):
            call()


def test_public_tools_still_work_over_http(http_mode, monkeypatch):
    patch_everywhere(monkeypatch, "_geographic_sources", lambda **k: [{"source_id": "x"}])
    assert s.list_geographic_sources() == [{"source_id": "x"}]


def test_credential_tools_allowed_with_explicit_opt_in(http_mode, monkeypatch):
    monkeypatch.setenv("DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP", "1")
    patch_everywhere(
        monkeypatch,
        "_library_session_state",
        lambda: {"authenticated": False, "live_session_open": False},
    )
    assert s.get_library_session_state()["authenticated"] is False


def test_main_rejects_unknown_transport(monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "carrier-pigeon")
    with pytest.raises(SystemExit, match="MCP_TRANSPORT"):
        s.main()


def test_main_refuses_non_loopback_http_without_opt_in(monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HTTP_HOST", "0.0.0.0")
    monkeypatch.delenv("DATACUSE_ALLOW_UNAUTHENTICATED_HTTP", raising=False)
    monkeypatch.delenv("MCP_HTTP_AUTH_TOKEN", raising=False)
    with pytest.raises(SystemExit, match="non-loopback|loopback"):
        s.main()


def test_main_http_loopback_uses_env_at_runtime(monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HTTP_HOST", "127.0.0.1")
    monkeypatch.setenv("MCP_HTTP_PORT", "2999")
    monkeypatch.setenv("MCP_HTTP_PATH", "/mcp")
    calls = {}
    monkeypatch.setattr(s.mcp, "run", lambda **k: calls.update(k))
    s.main()
    assert calls == {"transport": "http", "host": "127.0.0.1", "port": 2999, "path": "/mcp"}


def test_main_rejects_bad_port(monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "http")
    monkeypatch.setenv("MCP_HTTP_PORT", "99999")
    with pytest.raises(SystemExit, match="MCP_HTTP_PORT"):
        s.main()
