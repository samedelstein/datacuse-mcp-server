"""Playwright hold flow with a mocked page. No real browser, no login."""

import pytest
from helpers import patch_everywhere

from datacuse_mcp_server import server as s


class FakeLocator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    @property
    def first(self):
        return self

    def count(self):
        return self.page.counts.get(self.selector, 0)

    def nth(self, index):
        return FakeCheckbox(self.page, index)

    def click(self):
        self.page.clicked.append(self.selector)

    def check(self):
        self.page.checked.append(self.selector)

    def input_value(self):
        return self.page.input_values.get(self.selector, "")

    def fill(self, value):
        self.page.filled[self.selector] = value

    def select_option(self, value):
        self.page.selected = value

    def evaluate_all(self, _script):
        return self.page.pickup_options

    def locator(self, _selector):
        return self


class FakeCheckbox(FakeLocator):
    def __init__(self, page, index):
        super().__init__(page, f"checkbox-{index}")
        self.index = index

    def get_attribute(self, name):
        return self.page.checkboxes[self.index].get(name)

    def check(self):
        self.page.checked.append(self.index)


class FakePage:
    def __init__(
        self, text="Log Out My Account", url="https://catalog.onlib.org/polaris/search/request.aspx"
    ):
        self._text = text
        self.url = url
        self.counts = {}
        self.clicked = []
        self.checked = []
        self.filled = {}
        self.input_values = {}
        self.selected = None
        self.pickup_options = []
        self.checkboxes = []
        self.goto_urls = []

    def inner_text(self, _selector):
        return self._text

    def content(self):
        return "<html><body>account</body></html>"

    def goto(self, url, **kwargs):
        self.goto_urls.append(url)
        self.url = url

    def wait_for_load_state(self, *args, **kwargs):
        pass

    def locator(self, selector):
        return FakeLocator(self, selector)


PICKUP_SELECTOR = "select[name*='pickup'], select[id*='pickup']"


def test_select_pickup_branch_unknown_branch():
    page = FakePage()
    page.counts[PICKUP_SELECTOR] = 1
    page.pickup_options = [{"value": "1", "label": "Central Library"}]
    with pytest.raises(ValueError, match="Unknown pickup branch"):
        s._select_browser_pickup_branch(page, "Nonexistent Branch")


def test_select_pickup_branch_matches_token():
    page = FakePage()
    page.counts[PICKUP_SELECTOR] = 1
    page.pickup_options = [
        {"value": "1", "label": "Central Library"},
        {"value": "2", "label": "Petit Branch Library"},
    ]
    s._select_browser_pickup_branch(page, "Petit")
    assert page.selected == "2"


def test_hold_submit_result_not_fooled_by_form_text():
    # The request form itself says "hold request"; that is not success.
    page = FakePage(text="Log Out My Account Place a hold request Pickup branch Submit Request")
    out = s._browser_hold_submit_result(page, "ocpl:catalog:1", "T", [])
    assert out["success"] is False

    page = FakePage(text="Log Out My Account Your request has been placed.")
    out = s._browser_hold_submit_result(page, "ocpl:catalog:1", "T", [])
    assert out["success"] is True


def test_browser_renew_no_matching_ids_errors(monkeypatch):
    page = FakePage(url="https://catalog.onlib.org/polaris/patronaccount/itemsout.aspx")
    page.counts["input[type='checkbox']"] = 1
    page.checkboxes = [{"name": "chk1", "value": "111"}]
    patch_everywhere(monkeypatch, "_ocpl_browser_context", lambda headless=True: object())
    patch_everywhere(monkeypatch, "_ocpl_browser_page", lambda context: page)
    with pytest.raises(ValueError, match="loan"):
        s._browser_renew_items(loan_ids="nope")
    assert page.checked == []


def test_browser_open_request_page_rejects_external_url():
    page = FakePage()
    item = {
        "item_ref": "ocpl:catalog:1",
        "request_url": "https://169.254.169.254/latest/meta-data/",
        "detail_url": "file:///etc/passwd",
    }
    with pytest.raises(ValueError):
        s._browser_open_request_page(page, item)
    assert page.goto_urls == []
