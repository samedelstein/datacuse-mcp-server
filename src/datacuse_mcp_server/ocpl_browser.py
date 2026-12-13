"""OCPL Playwright browser session: login, account pages, holds, renewals.

Playwright is imported lazily so the data tools work without a browser
install; only the browser-backed tools need it.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime
from typing import Any, Optional
from urllib.parse import quote

from .config import OCPL_CATALOG_BASE_URL, OCPL_PLAYWRIGHT_PROFILE_DIR
from .http import _strip_html_to_lines
from .ocpl_catalog import (
    _catalog_item_from_control_number,
    _extract_account_tables,
    _extract_polaris_item_control_number,
    _get_catalog_item_detail,
    _match_pickup_branch,
    _ocpl_catalog_ref,
    _require_catalog_host,
)

OCPL_BROWSER_RUNTIME_LOCK = threading.RLock()


OCPL_BROWSER_RUNTIME: dict[str, Any] = {
    "playwright": None,
    "context": None,
    "headless": None,
}


def _ensure_ocpl_profile_dir() -> str:
    os.makedirs(OCPL_PLAYWRIGHT_PROFILE_DIR, exist_ok=True)
    return OCPL_PLAYWRIGHT_PROFILE_DIR


def _ocpl_account_url() -> str:
    return f"{OCPL_CATALOG_BASE_URL}/patronaccount/default.aspx?ctx=1.1033.0.0.6"


def _ocpl_holds_url() -> str:
    return f"{OCPL_CATALOG_BASE_URL}/patronaccount/requests.aspx?ctx=1.1033.0.0.6"


def _ocpl_loans_url() -> str:
    return f"{OCPL_CATALOG_BASE_URL}/patronaccount/itemsout.aspx?ctx=1.1033.0.0.6"


def _is_ocpl_logged_in_text(text: str) -> bool:
    lowered = text.lower()
    return ("log out" in lowered and "my account" in lowered) or "welcome," in lowered


def _is_ocpl_login_url(url: str) -> bool:
    return "logon.aspx" in (url or "").lower()


def _is_ocpl_browser_authenticated(page: Any, text: Optional[str] = None) -> bool:
    body_text = text if text is not None else page.inner_text("body")
    if _is_ocpl_login_url(page.url):
        return False
    return _is_ocpl_logged_in_text(body_text)


def _close_ocpl_browser_runtime() -> None:
    with OCPL_BROWSER_RUNTIME_LOCK:
        context = OCPL_BROWSER_RUNTIME.get("context")
        playwright = OCPL_BROWSER_RUNTIME.get("playwright")
        OCPL_BROWSER_RUNTIME["context"] = None
        OCPL_BROWSER_RUNTIME["playwright"] = None
        OCPL_BROWSER_RUNTIME["headless"] = None
    if context is not None:
        try:
            context.close()
        except Exception:
            pass
    if playwright is not None:
        try:
            playwright.stop()
        except Exception:
            pass


def _ocpl_browser_context(headless: bool = True, force_new: bool = False) -> Any:
    profile_dir = _ensure_ocpl_profile_dir()
    with OCPL_BROWSER_RUNTIME_LOCK:
        existing_context = OCPL_BROWSER_RUNTIME.get("context")
        existing_headless = OCPL_BROWSER_RUNTIME.get("headless")
        if force_new and existing_context is not None:
            _close_ocpl_browser_runtime()
            existing_context = None
        if existing_context is not None and (headless or existing_headless is False):
            return existing_context
        if existing_context is not None and headless is False and existing_headless is True:
            _close_ocpl_browser_runtime()
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Install project dependencies and "
                "Chromium (`python -m playwright install chromium`) to use the "
                "browser-backed library tools."
            ) from exc
        try:
            playwright = sync_playwright().start()
            context = playwright.chromium.launch_persistent_context(
                profile_dir,
                headless=headless,
                viewport={"width": 1440, "height": 1100},
            )
        except (PlaywrightError, OSError) as exc:
            raise RuntimeError(
                "Playwright could not launch the OCPL browser session. Install Chromium with `python -m playwright install chromium`, then rerun the browser-login tool from your local MCP host."
            ) from exc
        OCPL_BROWSER_RUNTIME["playwright"] = playwright
        OCPL_BROWSER_RUNTIME["context"] = context
        OCPL_BROWSER_RUNTIME["headless"] = headless
        return context


def _ocpl_browser_page(context: Any) -> Any:
    return context.pages[0] if context.pages else context.new_page()


def _browser_catalog_search_url(query: str) -> str:
    return (
        f"{OCPL_CATALOG_BASE_URL}/Search/searchresults.aspx"
        f"?ctx=1.1033.0.0.6&type=Keyword&term={quote(query, safe='')}&by=KW&sort=RELEVANCE&limit=TOM=*&query=&page=0"
    )


def _browser_catalog_cn_search_url(control_number: str) -> str:
    return (
        f"{OCPL_CATALOG_BASE_URL}/Search/searchresults.aspx"
        f"?type=Keyword&by=CN&term={quote(control_number, safe='')}&page=0"
    )


def _browser_wait_for_logged_in(page: Any, timeout_secs: int) -> bool:
    deadline = time.time() + timeout_secs
    while time.time() < deadline:
        try:
            text = page.inner_text("body")
        except Exception:
            text = ""
        if _is_ocpl_browser_authenticated(page, text):
            return True
        time.sleep(1)
    return False


def _ocpl_browser_login_status() -> dict[str, Any]:
    context = _ocpl_browser_context(headless=True)
    page = _ocpl_browser_page(context)
    page.goto(_ocpl_account_url(), wait_until="networkidle", timeout=60000)
    text = page.inner_text("body")
    return {
        "authenticated": _is_ocpl_browser_authenticated(page, text),
        "page_url": page.url,
        "profile_dir": _ensure_ocpl_profile_dir(),
        "live_session_open": OCPL_BROWSER_RUNTIME.get("context") is not None,
        "messages": [line for line in _strip_html_to_lines(text) if "message" in line.lower()][:10],
    }


def _resolve_item_ref_for_browser(item_ref_or_url: str) -> tuple[str, str]:
    control_number = _extract_polaris_item_control_number(item_ref_or_url)
    item_ref = _ocpl_catalog_ref(control_number)
    return control_number, item_ref


def _require_ocpl_browser_auth(page: Any) -> str:
    text = page.inner_text("body")
    if not _is_ocpl_browser_authenticated(page, text):
        raise RuntimeError(
            "The OCPL browser session is not logged in. Run open_library_login_browser() and complete the login in the opened browser window."
        )
    return text


def _browser_is_request_page(page: Any) -> bool:
    lowered_url = page.url.lower()
    if "/search/request.aspx" in lowered_url:
        return True
    if (
        page.locator(
            "input[name*='buttonRequest'], input[value*='Submit Request'], button:has-text('Submit Request')"
        ).count()
        > 0
    ):
        return True
    return False


def _browser_open_request_page(page: Any, item: dict[str, Any]) -> None:
    detail_url = item.get("detail_url")
    request_url = item.get("request_url")
    candidate_urls = [url for url in [request_url, detail_url] if url]
    if not candidate_urls:
        raise RuntimeError(
            f"Could not resolve an OCPL detail or request URL for {item['item_ref']}"
        )
    for candidate_url in candidate_urls:
        _require_catalog_host(candidate_url, "request/detail URL")
        page.goto(candidate_url, wait_until="networkidle", timeout=60000)
        if _browser_is_request_page(page):
            return
        request_link = page.locator(
            "a[href*='/search/request.aspx'], a:has-text('Place Request'), a:has-text('Request It')"
        ).first
        if request_link.count() > 0:
            request_link.click()
            page.wait_for_load_state("networkidle", timeout=60000)
            if _browser_is_request_page(page):
                return
    raise RuntimeError("Could not locate the OCPL request page for this item")


def _browser_pickup_options(page: Any) -> list[dict[str, str]]:
    select = page.locator("select[name*='pickup'], select[id*='pickup']").first
    if select.count() == 0:
        return []
    options = select.locator("option").evaluate_all(
        """nodes => nodes.map(node => ({
            value: node.value || "",
            label: (node.textContent || "").replace(/\\s+/g, " ").trim()
        }))"""
    )
    return [option for option in options if option.get("value")]


def _select_browser_pickup_branch(page: Any, pickup_branch: Optional[str]) -> list[dict[str, str]]:
    select = page.locator("select[name*='pickup'], select[id*='pickup']").first
    if select.count() == 0:
        return []
    pickup_options = _browser_pickup_options(page)
    if pickup_branch:
        match = next(
            (
                option
                for option in pickup_options
                if _match_pickup_branch(option["label"], pickup_branch)
            ),
            None,
        )
        if match is None:
            raise ValueError(f"Unknown pickup branch '{pickup_branch}' for this request")
        select.select_option(match["value"])
        page.wait_for_load_state("networkidle", timeout=60000)
    else:
        current = select.input_value()
        if not current and pickup_options:
            raise ValueError(
                f"pickup_branch is required for this request. Options: {[option['label'] for option in pickup_options]}"
            )
    return pickup_options


def _browser_hold_submit_result(
    page: Any, item_ref: str, title: str, pickup_options: list[dict[str, str]]
) -> dict[str, Any]:
    text = page.inner_text("body")
    lines = _strip_html_to_lines(text)
    lowered = text.lower()
    success = any(
        phrase in lowered
        for phrase in (
            "your request has been placed",
            "go to your list of hold requests",
            "your hold has been placed",
            "request placed successfully",
        )
    )
    return {
        "authenticated": _is_ocpl_browser_authenticated(page, text),
        "item_ref": item_ref,
        "title": title,
        "page_url": page.url,
        "success": success,
        "pickup_options": pickup_options,
        "messages": [
            line
            for line in lines
            if any(
                word in line.lower() for word in ["request", "hold", "pickup", "available", "ready"]
            )
        ][:20],
    }


def _browser_account_tables(url: str) -> dict[str, Any]:
    context = _ocpl_browser_context(headless=True)
    page = _ocpl_browser_page(context)
    page.goto(url, wait_until="networkidle", timeout=60000)
    text = _require_ocpl_browser_auth(page)
    return {
        "authenticated": True,
        "source": "ocpl_catalog",
        "page_url": page.url,
        "profile_dir": _ensure_ocpl_profile_dir(),
        "tables": _extract_account_tables(page.content(), page.url),
        "messages": [line for line in _strip_html_to_lines(text) if "message" in line.lower()][:10],
    }


def _browser_renew_items(loan_ids: Optional[str] = None) -> dict[str, Any]:
    context = _ocpl_browser_context(headless=True)
    page = _ocpl_browser_page(context)
    page.goto(_ocpl_loans_url(), wait_until="networkidle", timeout=60000)
    _require_ocpl_browser_auth(page)
    requested_ids = {value.strip() for value in (loan_ids or "").split(",") if value.strip()}
    checkboxes = page.locator("input[type='checkbox']")
    selected_fields: list[str] = []
    for index in range(checkboxes.count()):
        checkbox = checkboxes.nth(index)
        name = checkbox.get_attribute("name") or ""
        value = checkbox.get_attribute("value") or "on"
        if requested_ids and name not in requested_ids and value not in requested_ids:
            continue
        checkbox.check()
        selected_fields.append(name or value)
    if requested_ids and not selected_fields:
        raise ValueError(f"No loan checkbox matched loan_ids: {sorted(requested_ids)}")
    if not selected_fields:
        raise ValueError("No renewable loan checkboxes found on the OCPL items-out page")
    renew_button = page.locator(
        "input[name*='renew'], input[value*='Renew'], button:has-text('Renew')"
    ).first
    if renew_button.count() == 0:
        raise RuntimeError("Could not locate a renewal action on the OCPL items-out page")
    renew_button.click()
    page.wait_for_load_state("networkidle", timeout=60000)
    text = _require_ocpl_browser_auth(page)
    return {
        "authenticated": True,
        "source": "ocpl_catalog",
        "page_url": page.url,
        "selected_loan_fields": selected_fields,
        "tables": _extract_account_tables(page.content(), page.url),
        "messages": [
            line
            for line in _strip_html_to_lines(text)
            if "renew" in line.lower() or "due" in line.lower()
        ][:20],
    }


def _browser_place_hold(
    item_ref_or_url: str, pickup_branch: Optional[str] = None
) -> dict[str, Any]:
    control_number, item_ref = _resolve_item_ref_for_browser(item_ref_or_url)
    item = _catalog_item_from_control_number(control_number)
    context = _ocpl_browser_context(headless=True)
    page = _ocpl_browser_page(context)
    _browser_open_request_page(page, item)
    _require_ocpl_browser_auth(page)
    pickup_options = _select_browser_pickup_branch(page, pickup_branch)
    activation_input = page.locator("input[name*='activation'], input[id*='activation']").first
    if activation_input.count() > 0 and not activation_input.input_value().strip():
        today = datetime.now()
        activation_input.fill(f"{today.month}/{today.day}/{today.year}")
    submit_button = page.locator(
        "input[name*='buttonRequest'], input[value*='Submit Request'], button:has-text('Submit Request')"
    ).first
    if submit_button.count() == 0:
        raise RuntimeError("Could not locate the OCPL submit-request action")
    submit_button.click()
    page.wait_for_load_state("networkidle", timeout=60000)
    return _browser_hold_submit_result(page, item_ref, item["title"], pickup_options)


def _library_session_state() -> dict[str, Any]:
    runtime_open = OCPL_BROWSER_RUNTIME.get("context") is not None
    if not runtime_open:
        return {
            "source": "ocpl_catalog",
            "live_session_open": False,
            "authenticated": False,
            "page_url": None,
            "profile_dir": _ensure_ocpl_profile_dir(),
            "messages": ["No live OCPL browser session is currently open."],
        }
    return _ocpl_browser_login_status()


def _verify_hold_for_item(item_ref: str) -> dict[str, Any]:
    holds = _browser_account_tables(_ocpl_holds_url())
    item_detail = _get_catalog_item_detail(item_ref)
    title = (item_detail.get("title") or "").strip().lower()
    matching_rows: list[dict[str, Any]] = []
    for table in holds.get("tables", []):
        for row in table.get("rows", []):
            haystack = " ".join(str(value) for value in row.values()).lower()
            if title and title in haystack:
                matching_rows.append(row)
    return {
        "verified": bool(matching_rows),
        "item_ref": item_ref,
        "title": item_detail.get("title"),
        "page_url": holds.get("page_url"),
        "matching_rows": matching_rows[:10],
        "holds_response": holds,
    }
