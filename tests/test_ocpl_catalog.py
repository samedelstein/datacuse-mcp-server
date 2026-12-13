import pytest
from helpers import FakeResponse, patch_everywhere

from datacuse_mcp_server import server as s

RESULT_HTML = """
<div class="content-module--search-result">
  <a href="/polaris/search/title.aspx?cn=12345">Baseball Book</a>
  <div>Publisher, Date:</div><div>Acme, 2024</div>
  <div>Description:</div><div>About baseball</div>
  <div>2024</div>
</div>
<div class="content-module--search-result"><p>broken node, no title link</p></div>
"""


def test_search_catalog_skips_malformed_results(monkeypatch):
    patch_everywhere(
        monkeypatch,
        "_submit_catalog_search",
        lambda *a, **k: ("https://catalog.onlib.org/polaris/search/", RESULT_HTML),
    )
    results = s._search_catalog_results("baseball")
    assert len(results) == 1
    assert results[0]["control_number"] == "12345"
    assert results[0]["title"] == "Baseball Book"


def test_search_library_catalog_validates_input():
    with pytest.raises(ValueError):
        s.search_library_catalog(query="   ")
    with pytest.raises(ValueError):
        s.search_library_catalog(query="x", field="bogus")


@pytest.mark.parametrize("bad", ["ocpl:catalog:../../etc", "ocpl:catalog:12/34", "ocpl:catalog:"])
def test_control_number_validation(bad):
    with pytest.raises(ValueError):
        s._extract_polaris_item_control_number(bad)


def test_choose_catalog_match_no_match_returns_none():
    results = [{"title": "Scholastic Year in Sports"}]
    assert s._choose_catalog_match(results, "quantum chromodynamics") is None
    assert s._choose_catalog_match(results, "scholastic year in sports") is results[0]
    assert s._choose_catalog_match(results, "Scholastic") is results[0]


def test_match_pickup_branch_token_based():
    assert s._match_pickup_branch("Petit Branch Library", "Petit") is True
    assert s._match_pickup_branch("Petit Branch Library", "Petit Branch Library") is True
    assert s._match_pickup_branch("Central Library", "a") is False
    assert s._match_pickup_branch("Central Library", "Cent") is False
    assert s._match_pickup_branch("Central Library", "Petit") is False


class _FakeSession:
    def __init__(self, pages):
        self.pages = pages  # list of FakeResponse, popped in order
        self.posts = []

    def get(self, url, **kwargs):
        return self.pages.pop(0)

    def post(self, url, data=None, **kwargs):
        self.posts.append((url, data))
        return self.pages.pop(0)


LOGIN_FORM = """
<form action="/polaris/logon.aspx" method="post">
  <input name="txtBarcode" value=""><input name="txtPassword" type="password" value="">
  <input name="buttonLogin" type="submit" value="Log In">
</form>
"""


def test_login_failure_detected(monkeypatch):
    session = _FakeSession(
        [
            FakeResponse(text=LOGIN_FORM, url="https://catalog.onlib.org/polaris/logon.aspx"),
            FakeResponse(
                text="<p>Invalid barcode or PIN.</p>" + LOGIN_FORM,
                url="https://catalog.onlib.org/polaris/logon.aspx",
            ),
        ]
    )
    patch_everywhere(monkeypatch, "_new_polaris_session", lambda: session)
    with pytest.raises(ValueError):
        s._login_to_polaris(
            "https://catalog.onlib.org/polaris/patronaccount/default.aspx", "123", "9999"
        )


def test_login_rejects_external_form_action(monkeypatch):
    evil_form = LOGIN_FORM.replace("/polaris/logon.aspx", "https://evil.example.test/steal")
    session = _FakeSession(
        [
            FakeResponse(text=evil_form, url="https://catalog.onlib.org/polaris/logon.aspx"),
        ]
    )
    patch_everywhere(monkeypatch, "_new_polaris_session", lambda: session)
    with pytest.raises(ValueError):
        s._login_to_polaris(
            "https://catalog.onlib.org/polaris/patronaccount/default.aspx", "123", "9999"
        )
    assert session.posts == []  # credentials never posted off-host


def test_renew_no_matching_loan_ids_errors(monkeypatch):
    page = """
    <form action="/polaris/patronaccount/itemsout.aspx">
      <input type="checkbox" name="chk1" value="111">
      <input type="submit" name="buttonRenew" value="Renew">
    </form>"""
    session = _FakeSession([])
    patch_everywhere(
        monkeypatch,
        "_login_to_polaris",
        lambda *a, **k: (
            session,
            FakeResponse(
                text=page, url="https://catalog.onlib.org/polaris/patronaccount/itemsout.aspx"
            ),
        ),
    )
    with pytest.raises(ValueError, match="loan"):
        s.renew_library_items("123", "9999", loan_ids="does-not-exist")
    assert session.posts == []


def test_parse_availability_rows_fallback():
    html = "<div>Type</div><div>Central</div><div>(2 of 3 available)</div><div>Adult</div><div>796.357</div><div>Shelf</div><div>In</div><div>Book</div>"
    rows = s._parse_availability_rows(html, "https://catalog.onlib.org/x")
    assert rows and rows[0]["branch"] == "Central"


def test_parse_detail_page():
    html = """<h1>Baseball Book</h1><div>Title:</div><div>Baseball Book</div>
    <div>Author:</div><div>Smith, Jane</div><div>ISBN:</div><div>9780000000000</div>"""
    out = s._parse_detail_page(html, "https://catalog.onlib.org/polaris/search/title.aspx?cn=123")
    assert out["title"] == "Baseball Book"
    assert out["authors"] == ["Smith, Jane"]
    assert out["isbn"] == "9780000000000"
