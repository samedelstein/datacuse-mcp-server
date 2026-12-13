"""OCPL non-account content: branches, LibCal events, IMLS annual stats."""

from __future__ import annotations

import csv
import html as html_lib
import io
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

from .config import (
    IMLS_PLS_FY2023_ZIP_URL,
    OCPL_BASE_URL,
    OCPL_LIBCAL_BASE_URL,
    OCPL_LIBCAL_HOME_URL,
    OCPL_LOCATIONS_URL,
    REQUEST_TIMEOUT_SECS,
)
from .http import (
    _extract_h1,
    _fetch_text,
    _find_section_values,
    _get_cache,
    _read_capped,
    _request_with_retry,
    _set_cache,
    _strip_html_to_lines,
)
from .ocpl_catalog import _ocpl_branch_ref, _ocpl_event_ref, _ocpl_stat_ref


def _slug_from_url(url: str) -> str:
    return url.rstrip("/").split("/")[-1]


def _ocpl_branch_urls() -> list[tuple[str, str]]:
    cached = _get_cache("ocpl_branch_urls")
    if cached is not None:
        return cached

    html = _fetch_text(OCPL_LOCATIONS_URL)
    urls = []
    seen: set[str] = set()
    for path in re.findall(r'href="([^"]*(?:city-libraries|suburban-libraries)/[^"]+)"', html):
        normalized = urljoin(OCPL_BASE_URL, html_lib.unescape(path))
        parsed = urlparse(normalized)
        if parsed.scheme != "https" or parsed.hostname != urlparse(OCPL_BASE_URL).hostname:
            continue
        slug = _slug_from_url(normalized)
        if slug in {"city-libraries", "suburban-libraries", "city-library-holiday-closings"}:
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        branch_type = "city" if "/city-libraries/" in normalized else "suburban"
        if slug == "central-library":
            branch_type = "central"
        urls.append((normalized, branch_type))
    return _set_cache("ocpl_branch_urls", urls)


def _branch_record_from_page(url: str, branch_type: str) -> dict[str, Any]:
    html = _fetch_text(url)
    lines = _strip_html_to_lines(html)
    slug = _slug_from_url(url)
    title = _extract_h1(html) or slug.replace("-", " ").title()
    stop_labels = {
        "Phone:",
        "Fax:",
        "Website:",
        "Accessibility:",
        "Holiday Closings",
        "Events",
        "FINES & FEES",
        "HOURS & SERVICE",
        "ABOUT OUR LIBRARY",
    }
    address_lines = _find_section_values(lines, "Address:", stop_labels)
    hours: list[str] = []
    try:
        info_index = lines.index("Library Information")
        window = lines[max(0, info_index - 12) : info_index]
        hours = [
            line
            for line in window
            if re.search(r"\b(?:Sun|Mon|Tue|Wed|Thu|Fri|Sat)\b", line) or "Closed" in line
        ]
    except ValueError:
        hours = []

    phone = " ".join(_find_section_values(lines, "Phone:", stop_labels)[:1]) or None
    fax = " ".join(_find_section_values(lines, "Fax:", stop_labels)[:1]) or None
    accessibility = " ".join(_find_section_values(lines, "Accessibility:", stop_labels)[:1]) or None
    branch_site = None
    calendar_url = None
    website_anchor = re.search(
        r"Website:\s*(.{0,500}?)Accessibility:",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if website_anchor:
        website_href = re.search(r'href="([^"]+)"', website_anchor.group(1), re.IGNORECASE)
        if website_href:
            branch_site = urljoin(url, website_href.group(1))
    events_anchor = re.search(
        r"### Events(.{0,800}?)####",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if events_anchor:
        calendar_href = re.search(r'href="([^"]+)"', events_anchor.group(1), re.IGNORECASE)
        if calendar_href:
            calendar_url = urljoin(url, calendar_href.group(1))

    return {
        "dataset_ref": _ocpl_branch_ref(slug),
        "source": "ocpl",
        "domain": "libraries",
        "id": slug,
        "title": title,
        "service_name": title,
        "type": "branch",
        "url": url,
        "owner": "Onondaga County Public Libraries",
        "description": f"Official OCPL branch page for {title}.",
        "tags": ["library", "branch", branch_type],
        "keywords": [],
        "categories": [branch_type],
        "topic_guess": "libraries",
        "is_public": True,
        "is_queryable": False,
        "is_downloadable": False,
        "is_view": False,
        "is_historical": False,
        "is_duplicate_candidate": False,
        "layer_count": None,
        "spatial_reference": None,
        "extent": None,
        "last_modified": None,
        "curated": True,
        "provenance_notes": "Official OCPL branch page scraped from onlib.org.",
        "branch_type": branch_type,
        "address": ", ".join(address_lines) if address_lines else None,
        "phone": phone,
        "fax": fax,
        "branch_website": branch_site,
        "calendar_url": calendar_url,
        "hours": hours,
        "accessibility": accessibility,
    }


def _ocpl_branches() -> list[dict[str, Any]]:
    cached = _get_cache("ocpl_branches")
    if cached is not None:
        return cached
    branch_urls = _ocpl_branch_urls()
    branches = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(_branch_record_from_page, url, bt) for url, bt in branch_urls]
        for future in futures:
            try:
                branches.append(future.result())
            except Exception:
                continue  # one bad branch page must not kill the directory
    return _set_cache("ocpl_branches", branches)


def _parse_event_date(value: str) -> Optional[datetime]:
    cleaned = re.sub(r"\s+", " ", value).strip()
    for fmt in ("%A, %B %d, %Y", "%B %d, %Y", "%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _ocpl_event_urls() -> list[str]:
    cached = _get_cache("ocpl_event_urls")
    if cached is not None:
        return cached
    html = _fetch_text(OCPL_LIBCAL_HOME_URL)
    urls = []
    seen: set[str] = set()
    for path in re.findall(r'href="([^"]*/event/\d+[^"]*)"', html):
        full = urljoin(OCPL_LIBCAL_BASE_URL, html_lib.unescape(path))
        parsed = urlparse(full)
        if parsed.scheme != "https" or parsed.hostname != urlparse(OCPL_LIBCAL_BASE_URL).hostname:
            continue
        if full in seen:
            continue
        seen.add(full)
        urls.append(full)
    return _set_cache("ocpl_event_urls", urls)


def _event_record_from_page(url: str) -> dict[str, Any]:
    match = re.search(r"/event/(\d+)", url)
    if not match:
        raise ValueError(f"Not a LibCal event URL: {url}")
    event_id = match.group(1)
    html = _fetch_text(url)
    lines = _strip_html_to_lines(html)
    title_match = re.search(
        r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"',
        html,
        re.IGNORECASE,
    )
    title = (
        html_lib.unescape(title_match.group(1)).strip()
        if title_match
        else (_extract_h1(html) or f"OCPL Event {event_id}")
    )
    labels = {
        "Date:",
        "Time:",
        "Location:",
        "Library:",
        "Audience:",
        "Categories:",
        "Registration has closed.",
        "Registration is closed.",
    }
    date_value = " ".join(_find_section_values(lines, "Date:", labels)[:1]) or None
    time_value = " ".join(_find_section_values(lines, "Time:", labels)[:1]) or None
    location_value = " ".join(_find_section_values(lines, "Location:", labels)[:1]) or None
    library_value = " ".join(_find_section_values(lines, "Library:", labels)[:1]) or None
    audience_values = _find_section_values(lines, "Audience:", labels)
    category_values = _find_section_values(lines, "Categories:", labels)
    description_match = re.search(
        r'<meta[^>]+(?:name|property)="(?:description|og:description)"[^>]+content="([^"]+)"',
        html,
        re.IGNORECASE,
    )
    ical_match = re.search(r'href="([^"]*/event/ical\?id=\d+[^"]*)"', html, re.IGNORECASE)
    google_match = re.search(r'href="([^"]*google\.com/calendar/event[^"]*)"', html, re.IGNORECASE)
    parsed_date = _parse_event_date(date_value or "")

    return {
        "dataset_ref": _ocpl_event_ref(event_id),
        "source": "ocpl",
        "domain": "libraries",
        "id": event_id,
        "title": title,
        "service_name": title,
        "type": "event",
        "url": url,
        "owner": "Onondaga County Public Libraries",
        "description": html_lib.unescape(description_match.group(1)).strip()
        if description_match
        else "",
        "tags": ["library", "event"],
        "keywords": [],
        "categories": category_values,
        "topic_guess": "libraries",
        "is_public": True,
        "is_queryable": False,
        "is_downloadable": True,
        "is_view": False,
        "is_historical": False,
        "is_duplicate_candidate": False,
        "layer_count": None,
        "spatial_reference": None,
        "extent": None,
        "last_modified": None,
        "curated": True,
        "provenance_notes": "Official OCPL LibCal event page.",
        "date": date_value,
        "date_iso": parsed_date.date().isoformat() if parsed_date else None,
        "time": time_value,
        "location": location_value,
        "library": library_value,
        "audience": audience_values,
        "ical_url": urljoin(OCPL_LIBCAL_BASE_URL, ical_match.group(1)) if ical_match else None,
        "google_calendar_url": html_lib.unescape(google_match.group(1)) if google_match else None,
    }


def _ocpl_events() -> list[dict[str, Any]]:
    cached = _get_cache("ocpl_events")
    if cached is not None:
        return cached
    event_urls = _ocpl_event_urls()
    events = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(_event_record_from_page, url) for url in event_urls]
        for future in futures:
            try:
                events.append(future.result())
            except Exception:
                continue
    return _set_cache("ocpl_events", events)


def _normalize_metric_value(value: Any) -> Any:
    if value is None:
        return None
    value = str(value).strip()
    if value in {"", "M", "N", "Z", "N/A"}:
        return value
    cleaned = value.replace(",", "")
    if re.fullmatch(r"-?\d+", cleaned):
        return int(cleaned)
    if re.fullmatch(r"-?\d+\.\d+", cleaned):
        return float(cleaned)
    return value


def _ocpl_stats() -> list[dict[str, Any]]:
    cached = _get_cache("ocpl_stats")
    if cached is not None:
        return cached

    response = _request_with_retry(
        "GET",
        IMLS_PLS_FY2023_ZIP_URL,
        timeout=max(REQUEST_TIMEOUT_SECS, 60),
        headers={"User-Agent": "Mozilla/5.0 DatacuseMCP"},
    )
    response.raise_for_status()
    payload = _read_capped(response, IMLS_PLS_FY2023_ZIP_URL, max_bytes=100 * 1024 * 1024)
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
        info = archive.getinfo("CSV/PLS_FY23_AE_pud23i.csv")
        if info.file_size > 200 * 1024 * 1024:
            raise RuntimeError("IMLS PLS FY2023 CSV member is implausibly large")
        raw_member = archive.open(info)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise RuntimeError("IMLS PLS FY2023 download was not the expected zip archive") from exc
    with raw_member as raw_file:
        reader = csv.DictReader(io.TextIOWrapper(raw_file, encoding="latin-1", newline=""))
        stats: list[dict[str, Any]] = []
        for row in reader:
            if row.get("STABR") != "NY" or row.get("CNTY") != "ONONDAGA":
                continue
            library_id = row.get("LIBID") or row.get("FSCSKEY") or row.get("LIBNAME", "unknown")
            metrics = {
                key: _normalize_metric_value(row[key])
                for key in [
                    "POPU_LSA",
                    "POPU_UND",
                    "TOTSTAFF",
                    "MASTER",
                    "TOTINCM",
                    "TOTEXP",
                    "BKVOL",
                    "EBOOK",
                    "AUDIO_PH",
                    "VISITS",
                    "CIRCDATA",
                    "KIDATTEN",
                    "YAATTEN",
                    "TOTPRO",
                ]
                if key in row and row.get(key) not in {None, ""}
            }
            stats.append(
                {
                    "dataset_ref": _ocpl_stat_ref(library_id, 2023),
                    "source": "ocpl",
                    "domain": "libraries",
                    "id": library_id,
                    "title": f"{row.get('LIBNAME', library_id)} FY2023 Statistics",
                    "service_name": row.get("LIBNAME", library_id),
                    "type": "annual_stats",
                    "url": IMLS_PLS_FY2023_ZIP_URL,
                    "owner": "Institute of Museum and Library Services",
                    "description": "Official FY2023 IMLS Public Libraries Survey record for an Onondaga County library.",
                    "tags": ["library", "statistics", "imls", "2023"],
                    "keywords": [],
                    "categories": ["annual-stats"],
                    "topic_guess": "libraries",
                    "is_public": True,
                    "is_queryable": False,
                    "is_downloadable": True,
                    "is_view": False,
                    "is_historical": False,
                    "is_duplicate_candidate": False,
                    "layer_count": None,
                    "spatial_reference": None,
                    "extent": None,
                    "last_modified": None,
                    "curated": True,
                    "provenance_notes": "Official IMLS Public Libraries Survey FY2023 CSV record.",
                    "year": 2023,
                    "library_id": library_id,
                    "fscskey": row.get("FSCSKEY"),
                    "library_name": row.get("LIBNAME"),
                    "city": row.get("CITY"),
                    "county": row.get("CNTY"),
                    "address": row.get("ADDRESS"),
                    "metrics": metrics,
                }
            )
    return _set_cache("ocpl_stats", stats)


def _ocpl_records() -> list[dict[str, Any]]:
    return _ocpl_branches() + _ocpl_events() + _ocpl_stats()
