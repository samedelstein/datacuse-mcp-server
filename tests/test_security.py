"""Adversarial tests: SSRF variants, redirects, leakage, resource bounds."""

import pytest
import requests
from helpers import FakeResponse, patch_everywhere

from datacuse_mcp_server import server as s

CATALOG = "https://catalog.onlib.org/polaris/search/title.aspx?cn=123"


@pytest.mark.parametrize(
    "url",
    [
        "http://catalog.onlib.org/polaris/search/title.aspx?cn=123",
        "https://catalog.onlib.org.evil.example.test/polaris/search/title.aspx?cn=123",
        "https://catalog.onlib.org@evil.example.test/polaris/search/title.aspx?cn=123",
        "https://user:pass@catalog.onlib.org/polaris/search/title.aspx?cn=123",
        "https://catalog.onlib.org:8443/polaris/search/title.aspx?cn=123",
        "https://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ],
)
def test_catalog_url_ssrf_variants_rejected(url):
    with pytest.raises(ValueError):
        s._get_catalog_item_detail(url)


def test_absolute_polaris_url_sanitizes_external_and_js():
    assert s._absolute_polaris_url("https://evil.example.test/x") == ""
    assert s._absolute_polaris_url("javascript:alert(1)") == ""
    assert s._absolute_polaris_url("/polaris/search/title.aspx?cn=1").startswith(
        "https://catalog.onlib.org/"
    )


def test_branch_and_event_urls_host_filtered(monkeypatch):
    s._cache.clear()
    html = (
        '<a href="https://evil.example.test/city-libraries/x">x</a>'
        '<a href="/locations/city-libraries/central-library">c</a>'
    )
    patch_everywhere(monkeypatch, "_fetch_text", lambda url: html)
    urls = s._ocpl_branch_urls()
    assert all("onlib.org" in u for u, _ in urls)
    assert len(urls) == 1

    s._cache.clear()
    html = '<a href="https://evil.example.test/event/123">x</a><a href="/event/456">y</a>'
    patch_everywhere(monkeypatch, "_fetch_text", lambda url: html)
    urls = s._ocpl_event_urls()
    assert urls == ["https://onlib-central.libcal.com/event/456"]


def test_fetch_rejects_redirect_to_private_address(monkeypatch):
    resp = FakeResponse(json_data={"ok": True}, url="http://169.254.169.254/latest/meta-data/")
    monkeypatch.setattr(s.requests, "request", lambda *a, **k: resp)
    with pytest.raises(RuntimeError, match="redirect"):
        s._fetch_json("https://www.arcgis.com/sharing/rest/search")


def test_fetch_retries_transient_5xx_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            return FakeResponse(json_data={}, status_code=503, url=args[1])
        return FakeResponse(json_data={"ok": True}, url=args[1])

    monkeypatch.setattr(s.requests, "request", flaky)
    patch_everywhere(monkeypatch, "_retry_sleep", lambda secs: None)
    assert s._fetch_json("https://example.test/x") == {"ok": True}
    assert calls["n"] == 3


def test_fetch_does_not_retry_4xx(monkeypatch):
    calls = {"n": 0}

    def not_found(*args, **kwargs):
        calls["n"] += 1
        return FakeResponse(json_data={}, status_code=404, url=args[1])

    monkeypatch.setattr(s.requests, "request", not_found)
    patch_everywhere(monkeypatch, "_retry_sleep", lambda secs: None)
    with pytest.raises(requests.HTTPError):
        s._fetch_json("https://example.test/x")
    assert calls["n"] == 1


def test_fetch_response_size_cap(monkeypatch):
    big = FakeResponse(text="x" * 10000, url="https://example.test/big")
    monkeypatch.setattr(s.requests, "request", lambda *a, **k: big)
    patch_everywhere(monkeypatch, "MAX_RESPONSE_BYTES", 1024)
    with pytest.raises(RuntimeError, match="too large"):
        s._fetch_text("https://example.test/big")


def test_cache_is_bounded():
    s._cache.clear()
    for i in range(s.MAX_CACHE_ENTRIES + 50):
        s._set_cache(f"k{i}", i)
    assert len(s._cache) <= s.MAX_CACHE_ENTRIES
    assert s._get_cache(f"k{s.MAX_CACHE_ENTRIES + 49}") is not None
    s._cache.clear()


def test_login_error_redacts_credentials(monkeypatch):
    form = (
        '<form action="/polaris/logon.aspx">'
        '<input name="txtBarcode"><input name="txtPassword" type="password">'
        '<input name="buttonLogin" type="submit" value="Log In"></form>'
    )

    class Session:
        def get(self, url, **k):
            return FakeResponse(text=form, url="https://catalog.onlib.org/polaris/logon.aspx")

        def post(self, url, data=None, **k):
            return FakeResponse(
                text=f"<p>Invalid barcode 21234012345678 PIN 4321.</p>{form}",
                url="https://catalog.onlib.org/polaris/logon.aspx",
            )

    patch_everywhere(monkeypatch, "_new_polaris_session", lambda: Session())
    with pytest.raises(ValueError) as exc:
        s._login_to_polaris(
            "https://catalog.onlib.org/polaris/patronaccount/default.aspx", "21234012345678", "4321"
        )
    assert "21234012345678" not in str(exc.value)
    assert "4321" not in str(exc.value)


def test_get_library_account_does_not_return_cookie_names(monkeypatch):
    class Session:
        class cookies:
            @staticmethod
            def keys():
                return ["ASP.NET_SessionId"]

    patch_everywhere(
        monkeypatch,
        "_login_to_polaris",
        lambda *a, **k: (
            Session(),
            FakeResponse(
                text="<p>account</p>",
                url="https://catalog.onlib.org/polaris/patronaccount/default.aspx",
            ),
        ),
    )
    out = s.get_library_account("123", "9999")
    assert "session_cookie_names" not in out


def test_query_features_validates_bbox_and_fields(monkeypatch):
    patch_everywhere(
        monkeypatch, "_normalize_query_target", lambda ref, layer_id: "root/X/FeatureServer/0"
    )
    patch_everywhere(monkeypatch, "_query_rest_dataset", lambda *a, **k: {"features": []})
    with pytest.raises(ValueError):
        s.query_features("rest:dataset:root/X/FeatureServer/0", bbox="not,a,bbox,x")
    with pytest.raises(ValueError):
        s.query_features("rest:dataset:root/X/FeatureServer/0", out_fields="name; DROP")


def test_catalog_search_paginates_beyond_first_page(monkeypatch):
    page1 = (
        '<div class="content-module--search-result">'
        '<a href="/polaris/search/title.aspx?cn=1">One</a></div>'
    )
    page2 = (
        '<div class="content-module--search-result">'
        '<a href="/polaris/search/title.aspx?cn=2">Two</a></div>'
    )
    pages = {1: page1, 2: page2, 3: ""}
    patch_everywhere(
        monkeypatch,
        "_submit_catalog_search",
        lambda session, query, search_by="KW", limit_filter="TOM=*", page=1: (
            "https://catalog.onlib.org/polaris/search/",
            pages[page],
        ),
    )
    results = s._search_catalog_results("x", limit=2)
    assert [r["title"] for r in results] == ["One", "Two"]


def test_fetch_does_not_retry_read_timeout(monkeypatch):
    calls = {"n": 0}

    def slow(*args, **kwargs):
        calls["n"] += 1
        raise requests.ReadTimeout("slow")

    monkeypatch.setattr(s.requests, "request", slow)
    with pytest.raises(requests.ReadTimeout):
        s._fetch_json("https://example.test/x")
    assert calls["n"] == 1
