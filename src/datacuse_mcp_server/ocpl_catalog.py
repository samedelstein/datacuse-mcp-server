"""OCPL Polaris catalog: search, detail, availability, patron login.

Scraped URLs are upstream-controlled: anything fetched or posted to is
host-checked against the catalog host first (see _require_catalog_host).
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any, Optional
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .config import OCPL_CATALOG_BASE_URL, OCPL_CATALOG_SEARCH_URL, REQUEST_TIMEOUT_SECS
from .http import _extract_h1, _find_section_values, _strip_html_to_lines


def _ocpl_branch_ref(slug: str) -> str:
    return f"ocpl:branch:{slug}"


def _ocpl_event_ref(event_id: str) -> str:
    return f"ocpl:event:{event_id}"


def _ocpl_stat_ref(library_id: str, year: int) -> str:
    return f"ocpl:stat:{library_id}:{year}"


def _ocpl_catalog_ref(control_number: str) -> str:
    return f"ocpl:catalog:{control_number}"


def _parse_ocpl_ref(raw_ref: str) -> tuple[str, list[str]]:
    parts = raw_ref.split(":")
    if len(parts) < 2:
        raise ValueError("Invalid OCPL reference")
    return parts[0], parts[1:]


def _polaris_headers() -> dict[str, str]:
    return {"User-Agent": "Mozilla/5.0 DatacuseMCP"}


def _new_polaris_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(_polaris_headers())
    return session


def _absolute_polaris_url(value: str) -> str:
    """Resolve a scraped href; return '' for anything off the catalog host.

    Scraped HTML is upstream-controlled, so javascript:/data:/external
    hrefs must never become fetch targets or client-facing links.
    """
    resolved = urljoin(f"{OCPL_CATALOG_BASE_URL}/", html_lib.unescape(value or ""))
    parsed = urlparse(resolved)
    if parsed.scheme not in {"http", "https"}:
        return ""
    if parsed.hostname != urlparse(OCPL_CATALOG_BASE_URL).hostname:
        return ""
    return resolved


def _selected_option_value(select_tag: Any) -> str:
    options = select_tag.find_all("option")
    selected = next((option for option in options if option.has_attr("selected")), None)
    if selected is None and options:
        selected = options[0]
    return selected.get("value", "") if selected else ""


def _form_payload(form: Any) -> dict[str, str]:
    payload: dict[str, str] = {}
    for input_tag in form.find_all("input"):
        name = input_tag.get("name")
        if name:
            if input_tag.has_attr("disabled"):
                continue
            input_type = (input_tag.get("type") or "").lower()
            if input_type in {"checkbox", "radio"} and not input_tag.has_attr("checked"):
                continue
            payload[name] = input_tag.get("value", "")
    for select_tag in form.find_all("select"):
        name = select_tag.get("name")
        if name:
            if select_tag.has_attr("disabled"):
                continue
            payload[name] = _selected_option_value(select_tag)
    for text_area in form.find_all("textarea"):
        name = text_area.get("name")
        if name:
            if text_area.has_attr("disabled"):
                continue
            payload[name] = text_area.text or ""
    return payload


def _text_list(node: Any) -> list[str]:
    return [line for line in _strip_html_to_lines(str(node)) if line]


def _extract_labeled_value(lines: list[str], label: str, stop_labels: set[str]) -> Optional[str]:
    values = _find_section_values(lines, label, stop_labels)
    return " ".join(values).strip() if values else None


def _validate_control_number(control_number: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", control_number or ""):
        raise ValueError(f"Invalid OCPL catalog control number: {control_number!r}")
    return control_number


def _extract_polaris_item_control_number(url_or_ref: str) -> str:
    if url_or_ref.startswith("ocpl:catalog:"):
        return _validate_control_number(url_or_ref.removeprefix("ocpl:catalog:"))
    if url_or_ref.isdigit():
        return url_or_ref
    parsed = urlparse(url_or_ref)
    query = parse_qs(parsed.query)
    if "cn" in query and query["cn"]:
        return _validate_control_number(query["cn"][0])
    if "term" in query and query["term"] and query.get("by", [""])[0].upper() == "CN":
        return _validate_control_number(query["term"][0])
    raise ValueError(f"Unsupported OCPL catalog item reference: {url_or_ref}")


def _extract_js_embedded_url(value: str) -> str:
    match = re.search(r"'(https?://[^']+|/[^']+)'", value)
    if match:
        return _absolute_polaris_url(match.group(1))
    return _absolute_polaris_url(value)


def _match_pickup_branch(option_text: str, requested_branch: str) -> bool:
    # Token-subset match, not substring: "Petit" matches "Petit Branch
    # Library", but "Cent" or "a" must not silently pick a branch.
    left = set(re.sub(r"[^a-z0-9]+", " ", option_text.lower()).split())
    right = set(re.sub(r"[^a-z0-9]+", " ", requested_branch.lower()).split())
    if not right or not left:
        return False
    return right <= left or left <= right


def _submit_catalog_search(
    session: requests.Session,
    query: str,
    search_by: str = "KW",
    limit_filter: str = "TOM=*",
    page: int = 1,
) -> tuple[str, str]:
    home = session.get(OCPL_CATALOG_SEARCH_URL, timeout=REQUEST_TIMEOUT_SECS)
    home.raise_for_status()
    soup = BeautifulSoup(home.text, "html.parser")
    form = soup.find("form", id="formMain")
    if form is None:
        raise RuntimeError("Could not locate Polaris search form")
    payload = _form_payload(form)
    payload["ctl00$BodyMainContent$ctrlSearchBars$searchbarKeyword$textboxTerm"] = query
    payload["ctl00$BodyMainContent$ctrlSearchBars$searchbarKeyword$dropdownSearchBy"] = search_by
    payload["ctl00$BodyMainContent$ctrlSearchBars$searchbarKeyword$dropdownLimitFilter"] = (
        limit_filter
    )
    payload["ctl00$BodyMainContent$ctrlSearchBars$searchbarKeyword$buttonDoSearch"] = "Go"
    response = session.post(OCPL_CATALOG_SEARCH_URL, data=payload, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
    fragment = session.get(
        f"{OCPL_CATALOG_BASE_URL}/search/components/ajaxResults.aspx?page={max(1, page)}",
        timeout=REQUEST_TIMEOUT_SECS,
    )
    fragment.raise_for_status()
    return response.url, fragment.text


def _parse_catalog_result(result: Any) -> dict[str, Any]:
    lines = _text_list(result)
    stop_labels = {
        "Publisher, Date:",
        "Description:",
        "Target Audience Note:",
        "ISBN:",
        "ISSN:",
        "LCCN:",
        "Notes:",
        "Local Availability:",
        "System Availability:",
        "Availability",
        "Full Display",
        "Place Request",
        "Add to My List",
    }
    title_link = next(
        (
            link
            for link in result.find_all("a", href=True)
            if "/search/title.aspx" in link["href"].lower()
        ),
        None,
    )
    if title_link is None:
        raise RuntimeError("Could not locate Polaris title link in search result")
    detail_url = _absolute_polaris_url(title_link["href"])
    control_number = _extract_polaris_item_control_number(detail_url)
    title = " ".join(title_link.get_text(" ", strip=True).split())
    image_tag = result.find("img", class_=lambda value: value and "thumbnail" in value)
    format_image = result.find("img", class_=lambda value: value and "__img" in " ".join(value))
    availability_link = next(
        (
            link
            for link in result.find_all("a", href=True)
            if "ajaxavailability.aspx" in link["href"].lower()
        ),
        None,
    )
    request_link = next(
        (
            link
            for link in result.find_all("a", href=True)
            if "/search/request.aspx" in link["href"].lower()
        ),
        None,
    )
    return {
        "item_ref": _ocpl_catalog_ref(control_number),
        "dataset_ref": _ocpl_catalog_ref(control_number),
        "source": "ocpl_catalog",
        "domain": "libraries",
        "type": "catalog_item",
        "control_number": control_number,
        "title": title,
        "authors": [],
        "format": (format_image.get("alt") if format_image else None),
        "publication_year": next(
            (line for line in lines if re.fullmatch(r"\d{4}", line)),
            None,
        ),
        "summary": _extract_labeled_value(lines, "Description:", stop_labels),
        "target_audience": _extract_labeled_value(lines, "Target Audience Note:", stop_labels),
        "publisher_line": _extract_labeled_value(lines, "Publisher, Date:", stop_labels),
        "isbn": _extract_labeled_value(lines, "ISBN:", stop_labels),
        "detail_url": detail_url,
        "availability_url": _extract_js_embedded_url(availability_link["href"])
        if availability_link and availability_link.get("href")
        else None,
        "request_url": _absolute_polaris_url(request_link["href"]) if request_link else None,
        "image_url": image_tag.get("src") if image_tag else None,
        "local_availability": _extract_labeled_value(lines, "Local Availability:", stop_labels),
        "system_availability": _extract_labeled_value(lines, "System Availability:", stop_labels),
        "raw_text": lines,
        "provenance_notes": "Official OCPL Polaris public catalog search result.",
    }


def _search_catalog_results(
    query: str,
    field: str = "keyword",
    format_filter: Optional[str] = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    field_map = {
        "keyword": "KW",
        "title": "TI",
        "author": "AU",
        "subject": "SU",
        "isbn": "ISBN",
        "series": "SE",
    }
    by_code = field_map.get(field.lower(), "KW")
    limit_code = "TOM=*"
    if format_filter:
        needle = format_filter.strip().lower()
        if "book" in needle:
            limit_code = "TOM=bks"
        elif "dvd" in needle:
            limit_code = "TOM=dvd"
        elif "blu" in needle:
            limit_code = "TOM=blu"
        elif "audio" in needle:
            limit_code = "TOM=abk"
        elif "ebook" in needle or "download" in needle:
            limit_code = "TOM=ebk"
    session = _new_polaris_session()
    safe_limit = max(1, min(limit, 100))
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page in range(1, 11):
        _search_page_url, fragment = _submit_catalog_search(
            session,
            query=query,
            search_by=by_code,
            limit_filter=limit_code,
            page=page,
        )
        soup = BeautifulSoup(fragment, "html.parser")
        page_results = []
        for node in soup.select("div.content-module--search-result"):
            try:
                page_results.append(_parse_catalog_result(node))
            except (RuntimeError, ValueError):
                continue  # one malformed result must not kill the search
        new_results = [r for r in page_results if r["control_number"] not in seen]
        seen.update(r["control_number"] for r in new_results)
        results.extend(new_results)
        if len(results) >= safe_limit or not new_results:
            break
    return results[:safe_limit]


def _catalog_item_with_session(control_number: str) -> tuple[requests.Session, dict[str, Any]]:
    session = _new_polaris_session()
    home = session.get(OCPL_CATALOG_SEARCH_URL, timeout=REQUEST_TIMEOUT_SECS)
    home.raise_for_status()
    search_url = (
        f"{OCPL_CATALOG_BASE_URL}/Search/searchresults.aspx"
        f"?type=Keyword&by=CN&term={quote(control_number, safe='')}&page=0"
    )
    response = session.get(search_url, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True)
    response.raise_for_status()
    fragment = session.get(
        f"{OCPL_CATALOG_BASE_URL}/search/components/ajaxResults.aspx?page=1",
        timeout=REQUEST_TIMEOUT_SECS,
    )
    fragment.raise_for_status()
    soup = BeautifulSoup(fragment.text, "html.parser")
    results = []
    for node in soup.select("div.content-module--search-result"):
        try:
            results.append(_parse_catalog_result(node))
        except (RuntimeError, ValueError):
            continue
    for result in results:
        if result["control_number"] == control_number:
            return session, result
    raise ValueError(f"Could not resolve OCPL catalog item {control_number}")


def _catalog_item_from_control_number(control_number: str) -> dict[str, Any]:
    _session, result = _catalog_item_with_session(control_number)
    return result


def _parse_detail_page(html: str, item_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    lines = _text_list(soup)
    stop_labels = {
        "Title:",
        "Author:",
        "Contributor:",
        "Language Note:",
        "Series:",
        "Publication Info:",
        "Publisher, Date:",
        "Description:",
        "Physical Description:",
        "ISBN:",
        "ISSN:",
        "Subjects:",
        "Notes:",
        "Current Availability",
        "Local Availability:",
        "System Availability:",
    }
    title = _extract_labeled_value(lines, "Title:", stop_labels) or _extract_h1(html)
    author = _extract_labeled_value(lines, "Author:", stop_labels)
    format_value = _extract_labeled_value(lines, "Format:", stop_labels)
    series = _extract_labeled_value(lines, "Series:", stop_labels)
    publisher = _extract_labeled_value(
        lines, "Publication Info:", stop_labels
    ) or _extract_labeled_value(lines, "Publisher, Date:", stop_labels)
    description = _extract_labeled_value(lines, "Description:", stop_labels)
    isbn = _extract_labeled_value(lines, "ISBN:", stop_labels)
    availability_link = next(
        (
            link
            for link in soup.find_all("a", href=True)
            if "ajaxavailability.aspx" in link["href"].lower()
        ),
        None,
    )
    request_link = next(
        (
            link
            for link in soup.find_all("a", href=True)
            if "/search/request.aspx" in link["href"].lower()
        ),
        None,
    )
    control_number = _extract_polaris_item_control_number(item_url)
    return {
        "item_ref": _ocpl_catalog_ref(control_number),
        "dataset_ref": _ocpl_catalog_ref(control_number),
        "source": "ocpl_catalog",
        "domain": "libraries",
        "type": "catalog_item",
        "control_number": control_number,
        "title": title,
        "authors": [author] if author else [],
        "format": format_value,
        "publication_info": publisher,
        "series": series,
        "description": description,
        "isbn": isbn,
        "subjects": _find_section_values(lines, "Subjects:", stop_labels),
        "notes": _find_section_values(lines, "Notes:", stop_labels),
        "detail_url": item_url,
        "availability_url": _extract_js_embedded_url(availability_link["href"])
        if availability_link and availability_link.get("href")
        else None,
        "request_url": _absolute_polaris_url(request_link["href"]) if request_link else None,
        "local_availability": _extract_labeled_value(lines, "Local Availability:", stop_labels),
        "system_availability": _extract_labeled_value(lines, "System Availability:", stop_labels),
        "provenance_notes": "Official OCPL Polaris title detail page.",
    }


def _require_catalog_host(url: str, what: str = "URL") -> str:
    """Scraped URLs are upstream-controlled; only fetch the catalog host."""
    parsed = urlparse(url or "")
    if (
        parsed.scheme != "https"
        or parsed.hostname != urlparse(OCPL_CATALOG_BASE_URL).hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise ValueError(f"Refusing to fetch {what} off the OCPL catalog host: {url!r}")
    return url


def _get_catalog_item_detail(item_ref_or_url: str) -> dict[str, Any]:
    if "://" in item_ref_or_url or item_ref_or_url.lower().startswith(
        ("javascript:", "data:", "file:")
    ):
        _require_catalog_host(item_ref_or_url, "catalog item URL")
        detail_url = item_ref_or_url
    else:
        control_number = _extract_polaris_item_control_number(item_ref_or_url)
        detail_url = _catalog_item_from_control_number(control_number)["detail_url"]
    session = _new_polaris_session()
    response = session.get(detail_url, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
    final = urlparse(response.url)
    if final.scheme != "https" or final.hostname != urlparse(OCPL_CATALOG_BASE_URL).hostname:
        raise ValueError("Catalog item request redirected off the OCPL catalog host")
    return _parse_detail_page(response.text, response.url)


def _parse_availability_rows(html: str, source_url: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    tables = soup.find_all("table")
    rows: list[dict[str, Any]] = []
    for table in tables:
        header_cells = [cell.get_text(" ", strip=True) for cell in table.find_all("th")]
        if not header_cells:
            continue
        for tr in table.find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td")]
            if len(cells) >= 4:
                row = {
                    header_cells[index]
                    if index < len(header_cells)
                    else f"column_{index + 1}": value
                    for index, value in enumerate(cells)
                }
                row["source_url"] = source_url
                rows.append(row)
    lines = _strip_html_to_lines(html)
    if "Type" not in lines:
        return rows
    start = lines.index("Type") + 1
    chunk = lines[start:]
    fallback: list[dict[str, Any]] = []
    index = 0
    while index + 5 < len(chunk):
        if not re.search(r"\(\d+ of \d+ available\)", chunk[index + 1]):
            index += 1
            continue
        if index + 6 < len(chunk):
            fallback.append(
                {
                    "branch": chunk[index],
                    "availability": chunk[index + 1],
                    "collection": chunk[index + 2],
                    "call_number": chunk[index + 3],
                    "shelf_location": chunk[index + 4],
                    "status": chunk[index + 5],
                    "type": chunk[index + 6],
                    "source_url": source_url,
                }
            )
            index += 7
            continue
        fallback.append(
            {
                "branch": chunk[index],
                "availability": chunk[index + 1],
                "call_number": chunk[index + 2],
                "shelf_location": chunk[index + 3],
                "status": chunk[index + 4],
                "type": chunk[index + 5],
                "source_url": source_url,
            }
        )
        index += 6
    return fallback or rows


def _get_item_availability(item_ref_or_url: str) -> dict[str, Any]:
    if item_ref_or_url.startswith(("ocpl:catalog:",)) or item_ref_or_url.isdigit():
        session, item = _catalog_item_with_session(
            _extract_polaris_item_control_number(item_ref_or_url)
        )
        availability_url = item.get("availability_url")
        title = item["title"]
        item_ref = item["item_ref"]
    else:
        session = _new_polaris_session()
        detail = _get_catalog_item_detail(item_ref_or_url)
        availability_url = detail.get("availability_url")
        title = detail["title"]
        item_ref = detail["item_ref"]
    if not availability_url:
        return {"item_ref": item_ref, "title": title, "rows": []}
    _require_catalog_host(availability_url, "availability URL")
    response = session.get(availability_url, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
    _require_catalog_host(response.url, "availability redirect")
    return {
        "item_ref": item_ref,
        "title": title,
        "availability_url": availability_url,
        "rows": _parse_availability_rows(response.text, availability_url),
    }


def _extract_login_error(text: str) -> Optional[str]:
    for pattern in [
        r"Please enter your barcode\.[^.\n]*",
        r"Please enter your barcode and PIN[^.\n]*",
        r"Invalid[^.\n]*",
        r"Unable to log in[^.\n]*",
    ]:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return re.sub(r"\s+", " ", match.group(0)).strip()
    return None


def _login_to_polaris(
    target_url: str,
    barcode: str,
    pin: str,
    login_field_names: Optional[tuple[str, str, str]] = None,
) -> tuple[requests.Session, requests.Response]:
    session = _new_polaris_session()
    response = session.get(target_url, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.find("form")
    if form is None:
        raise RuntimeError("Could not locate Polaris login form")
    payload = _form_payload(form)
    if login_field_names is None:
        barcode_field = next(
            (name for name in payload if "barcode" in name.lower() or "username" in name.lower()),
            None,
        )
        pin_field = next(
            (name for name in payload if "password" in name.lower() or "pin" in name.lower()), None
        )
        submit_field = next(
            (
                name
                for name in payload
                if "buttonlogin" in name.lower() or "buttonsubmit" in name.lower()
            ),
            None,
        )
    else:
        barcode_field, pin_field, submit_field = login_field_names
    if not barcode_field or not pin_field:
        raise RuntimeError("Could not locate Polaris barcode/PIN fields")
    payload[barcode_field] = barcode
    payload[pin_field] = pin
    if submit_field:
        payload[submit_field] = payload.get(submit_field) or "Log In"
    action = _absolute_polaris_url(form.get("action") or response.url)
    # Never POST a barcode/PIN to a host named by scraped HTML.
    _require_catalog_host(action, "login form action")
    logged_in = session.post(
        action, data=payload, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True
    )
    logged_in.raise_for_status()
    _require_catalog_host(logged_in.url, "login redirect")
    text = " ".join(_strip_html_to_lines(logged_in.text))
    still_on_login = "logon.aspx" in logged_in.url.lower()
    if (
        "Please enter your barcode" in text
        or "Please enter your barcode and PIN" in text
        or (still_on_login and _extract_login_error(text))
    ):
        message = _extract_login_error(text) or "Polaris login failed"
        for secret in (barcode, pin):
            if secret:
                message = message.replace(secret, "[redacted]")
        raise ValueError(message)
    return session, logged_in


def _extract_account_tables(html: str, page_url: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    tables: list[dict[str, Any]] = []
    for index, table in enumerate(soup.find_all("table"), start=1):
        headers = [cell.get_text(" ", strip=True) for cell in table.find_all("th")]
        rows: list[dict[str, Any]] = []
        for tr in table.find_all("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td")]
            if not cells:
                continue
            row = {
                headers[position]
                if position < len(headers) and headers[position]
                else f"column_{position + 1}": value
                for position, value in enumerate(cells)
            }
            links = [
                {
                    "text": " ".join(link.get_text(" ", strip=True).split()),
                    "url": _absolute_polaris_url(link["href"]),
                }
                for link in tr.find_all("a", href=True)
            ]
            if links:
                row["links"] = links
            checkbox = tr.find("input", {"type": "checkbox"})
            if checkbox and checkbox.get("name"):
                row["renew_checkbox_name"] = checkbox["name"]
                row["renew_checkbox_value"] = checkbox.get("value", "on")
            rows.append(row)
        if rows:
            tables.append(
                {
                    "table_index": index,
                    "headers": headers,
                    "row_count": len(rows),
                    "rows": rows,
                    "source_url": page_url,
                }
            )
    return tables


def _choose_catalog_match(
    results: list[dict[str, Any]], query_or_item: str
) -> Optional[dict[str, Any]]:
    if not results:
        return None
    needle = query_or_item.strip().lower()
    for result in results:
        if needle == (result.get("title") or "").strip().lower():
            return result
    for result in results:
        title = (result.get("title") or "").lower()
        if needle and needle in title:
            return result
    # Never guess: placing a hold on results[0] for an unmatched query
    # would hold the wrong book.
    return None
