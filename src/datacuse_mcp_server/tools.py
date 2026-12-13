"""MCP tool definitions (38 tools). Names/signatures are a public contract;
tests/test_tool_snapshot.py pins them.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from datetime import datetime
from typing import Any, Optional
from urllib.parse import quote

from bs4 import BeautifulSoup

from .arcgis import (
    _crawl_rest_datasets,
    _dataset_detail,
    _dataset_ref_from_id,
    _default_product_topics,
    _filtered_datasets,
    _get_rest_layers_from_service,
    _hub_count,
    _hub_items,
    _hub_public_group_id,
    _list_all_services,
    _list_layers_for_ref,
    _normalize_hub_item,
    _normalize_query_target,
    _parse_dataset_ref,
    _preferred_sort_key,
    _query_rest_dataset,
    _rest_dataset_by_title,
    _site_data,
)
from .config import (
    ARCGIS_REST_BASE_URL,
    BLS_LAUS_GEOGRAPHIES,
    BLS_PUBLIC_API_URL,
    CENSUS_PROFILE_VARIABLES,
    GEOGRAPHIC_SOURCE_INVENTORY,
    HEALTH_DATA_NY_RESOURCE_BASE_URL,
    HUB_BASE_URL,
    HUB_SITE_ITEM_ID,
    OCPL_BASE_URL,
    OCPL_CATALOG_BASE_URL,
    OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS,
    PRODUCT_TEMPLATES,
    REQUEST_TIMEOUT_SECS,
    _require_credential_tool,
)
from .geo import (
    _geographic_source_detail,
    _geographic_sources,
    _health_catalog_detail,
    _health_catalog_search,
    _health_dataset_summary,
    _normalize_supported_geography,
    _query_census_acs_data,
    _safe_number,
    _socrata_match_clause,
)
from .http import _fetch_json_any, _get_cache, _post_json, _strip_html_to_lines
from .ocpl_browser import (
    _browser_account_tables,
    _browser_place_hold,
    _browser_renew_items,
    _browser_wait_for_logged_in,
    _close_ocpl_browser_runtime,
    _ensure_ocpl_profile_dir,
    _is_ocpl_browser_authenticated,
    _library_session_state,
    _ocpl_account_url,
    _ocpl_browser_context,
    _ocpl_browser_login_status,
    _ocpl_browser_page,
    _ocpl_holds_url,
    _ocpl_loans_url,
    _resolve_item_ref_for_browser,
    _verify_hold_for_item,
)
from .ocpl_catalog import (
    _absolute_polaris_url,
    _catalog_item_with_session,
    _choose_catalog_match,
    _extract_account_tables,
    _extract_login_error,
    _extract_polaris_item_control_number,
    _form_payload,
    _get_catalog_item_detail,
    _get_item_availability,
    _login_to_polaris,
    _match_pickup_branch,
    _new_polaris_session,
    _require_catalog_host,
    _search_catalog_results,
)
from .ocpl_content import (
    _ocpl_branch_urls,
    _ocpl_branches,
    _ocpl_event_urls,
    _ocpl_events,
    _ocpl_records,
    _ocpl_stats,
)

try:
    from fastmcp import FastMCP
except ModuleNotFoundError:  # pragma: no cover

    class FastMCP:  # type: ignore[override]
        def __init__(self, _name: str) -> None:
            self._tools: dict[str, Any] = {}

        def tool(self) -> Any:
            def decorator(func: Any) -> Any:
                self._tools[func.__name__] = func
                return func

            return decorator

        def run(self, *_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError(
                "fastmcp is not installed. Install project dependencies to run the MCP server."
            )


def _build_mcp() -> Any:
    """FastMCP with optional static bearer auth for HTTP mode.

    Set MCP_HTTP_AUTH_TOKEN before starting the server; clients then send
    `Authorization: Bearer <token>`. Auth is configured at construction, so
    changing the env var requires a restart.
    """
    token = os.getenv("MCP_HTTP_AUTH_TOKEN", "").strip()
    if not token:
        return FastMCP("datacuse-open-data"), False
    try:
        from fastmcp.server.auth import StaticTokenVerifier
    except Exception:
        # main() refuses HTTP startup in this state rather than silently
        # serving unauthenticated.
        return FastMCP("datacuse-open-data"), False
    verifier = StaticTokenVerifier(tokens={token: {"client_id": "datacuse", "scopes": []}})
    return FastMCP("datacuse-open-data", auth=verifier), True


mcp, _AUTH_CONFIGURED = _build_mcp()


@mcp.tool()
def list_sources() -> list[dict[str, Any]]:
    """List the Syracuse data sources and current catalog sizes."""

    def safe(fn: Any) -> Any:
        try:
            return fn()
        except Exception:
            return None

    site_data = safe(_site_data) or {}
    cached_rest_datasets = _get_cache("rest_datasets")
    return [
        {
            "source": "hub",
            "title": "City of Syracuse Open Data Portal",
            "base_url": HUB_BASE_URL,
            "site_item_id": HUB_SITE_ITEM_ID,
            "public_group_id": safe(_hub_public_group_id),
            "public_item_count": safe(lambda: _hub_count(dataset_like=False)),
            "public_dataset_like_count": safe(lambda: _hub_count(dataset_like=True)),
            "notes": "Curated public ArcGIS Hub catalog for data.syr.gov.",
            "site_capabilities": site_data.get("capabilities", []),
        },
        {
            "source": "rest",
            "title": "Syracuse ArcGIS REST Services",
            "base_url": ARCGIS_REST_BASE_URL,
            "service_count": safe(lambda: len(_list_all_services())),
            "dataset_count_cached": len(cached_rest_datasets) if cached_rest_datasets else None,
            "notes": "Raw ArcGIS REST inventory. Includes views, duplicates, historical layers, and uncataloged services.",
        },
        {
            "source": "ocpl",
            "title": "Onondaga County Public Libraries",
            "base_url": OCPL_BASE_URL,
            "branch_count": safe(lambda: len(_ocpl_branch_urls())),
            "event_count": safe(lambda: len(_ocpl_event_urls())),
            "stats_count": safe(lambda: len(_ocpl_stats())),
            "notes": "Official OCPL branch pages, LibCal event pages, and IMLS annual statistics.",
        },
        {
            "source": "ocpl_catalog",
            "title": "OCPL Polaris Catalog",
            "base_url": OCPL_CATALOG_BASE_URL,
            "notes": "Official OCPL public catalog for item search, title detail, availability, and patron account actions.",
        },
        {
            "source": "geo_inventory",
            "title": "Onondaga / State / Federal Geographic Source Inventory",
            "source_count": len(GEOGRAPHIC_SOURCE_INVENTORY),
            "source_family_counts": dict(
                Counter(record["source_family"] for record in GEOGRAPHIC_SOURCE_INVENTORY)
            ),
            "high_priority_count": sum(
                1 for record in GEOGRAPHIC_SOURCE_INVENTORY if record["mcp_priority"] == "high"
            ),
            "notes": "Curated official county, New York State, and federal sources relevant to Onondaga County and Syracuse.",
        },
    ]


@mcp.tool()
def search_datasets(
    query: str = "",
    source: Optional[str] = None,
    topic: Optional[str] = None,
    curated_only: bool = True,
    include_rest_only: bool = False,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Search Syracuse datasets across the public Hub catalog and raw ArcGIS REST services."""
    if source is not None and source not in {"hub", "rest", "ocpl", "ocpl_catalog"}:
        raise ValueError("source must be one of: hub, rest, ocpl, ocpl_catalog")
    results: list[dict[str, Any]] = []
    query_lower = query.lower() if query else ""
    should_include_catalog = source == "ocpl_catalog" or (
        source is None
        and any(
            token in query_lower
            for token in ("library catalog", "catalog", "book", "books", "author", "title")
        )
    )

    if source in (None, "hub"):
        hub_items = [
            _normalize_hub_item(item)
            for item in _hub_items(query=query, dataset_like=True, limit=min(limit * 2, 100))
        ]
        results.extend(_filtered_datasets(hub_items, query=query, topic=topic, source="hub"))

    if source in (None, "ocpl"):
        ocpl_topic = topic
        if not ocpl_topic and (
            source == "ocpl" or ("library" in query.lower() if query else False)
        ):
            ocpl_topic = "libraries"
        ocpl_items = _filtered_datasets(
            _ocpl_records(),
            query=query,
            topic=ocpl_topic,
            source="ocpl",
        )
        results.extend(ocpl_items)

    if should_include_catalog:
        catalog_query = query
        for token in ("ocpl", "catalog", "library", "books", "book", "availability"):
            catalog_query = re.sub(
                rf"\b{re.escape(token)}\b", " ", catalog_query, flags=re.IGNORECASE
            )
        catalog_query = re.sub(r"\s+", " ", catalog_query).strip() or query.strip()
        try:
            catalog_items = search_library_catalog(query=catalog_query, limit=min(limit * 2, 25))
        except Exception:
            catalog_items = []
        results.extend(catalog_items)

    if source in (None, "rest") and (include_rest_only or not curated_only or source == "rest"):
        rest_datasets = _filtered_datasets(
            _crawl_rest_datasets(), query=query, topic=topic, source="rest"
        )
        if curated_only and include_rest_only:
            hub_titles = {item["title"].lower() for item in results if item["source"] == "hub"}
            rest_datasets = [
                item for item in rest_datasets if item["title"].lower() not in hub_titles
            ]
        results.extend(rest_datasets)

    results = sorted(results, key=_preferred_sort_key)
    return results[: max(1, min(limit, 100))]


@mcp.tool()
def list_geographic_sources(
    source_family: Optional[str] = None,
    geography: Optional[str] = None,
    mcp_priority: Optional[str] = None,
    format_access: Optional[str] = None,
) -> list[dict[str, Any]]:
    """List curated official county, state, and federal sources relevant to Onondaga County or Syracuse."""
    return _geographic_sources(
        source_family=source_family,
        geography=geography,
        mcp_priority=mcp_priority,
        format_access=format_access,
    )


@mcp.tool()
def search_geographic_sources(
    query: str = "",
    source_family: Optional[str] = None,
    geography: Optional[str] = None,
    mcp_priority: Optional[str] = None,
    format_access: Optional[str] = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Search the curated official source inventory for Onondaga County, New York State, and federal geography-relevant data."""
    results = _geographic_sources(
        source_family=source_family,
        geography=geography,
        mcp_priority=mcp_priority,
        format_access=format_access,
        query=query,
    )
    return results[: max(1, min(limit, 100))]


@mcp.tool()
def get_geographic_source(source_ref_or_id: str) -> dict[str, Any]:
    """Return the full inventory record for a curated county, state, or federal data source."""
    return _geographic_source_detail(source_ref_or_id)


@mcp.tool()
def query_census_acs(
    geography: str = "onondaga_county",
    year: int = 2023,
    variables: str = "B01001_001E,B19013_001E",
) -> dict[str, Any]:
    """Query the official Census ACS 5-year API for Syracuse or Onondaga County."""
    parsed_variables = [value.strip() for value in variables.split(",") if value.strip()]
    if not parsed_variables:
        raise ValueError("At least one Census variable is required")
    return _query_census_acs_data(geography=geography, year=year, variables=parsed_variables)


@mcp.tool()
def get_census_profile(geography: str = "onondaga_county", year: int = 2023) -> dict[str, Any]:
    """Return a small ACS profile for Syracuse or Onondaga County from the official Census API."""
    response = _query_census_acs_data(
        geography=geography,
        year=year,
        variables=list(CENSUS_PROFILE_VARIABLES.values()),
    )
    record = response["records"][0]
    metrics = {
        metric: _safe_number(record.get(variable))
        for metric, variable in CENSUS_PROFILE_VARIABLES.items()
    }
    poverty_count = metrics.get("poverty_count")
    poverty_universe = metrics.get("poverty_universe")
    renter_units = metrics.get("renter_occupied_units")
    occupied_units = metrics.get("occupied_housing_units")
    metrics["poverty_rate"] = (
        round((float(poverty_count) / float(poverty_universe)) * 100, 2)
        if poverty_count is not None and poverty_universe not in (None, 0)
        else None
    )
    metrics["renter_share"] = (
        round((float(renter_units) / float(occupied_units)) * 100, 2)
        if renter_units is not None and occupied_units not in (None, 0)
        else None
    )
    return {
        "source": "census",
        "dataset": "acs5_profile",
        "year": year,
        "geography": response["geography"],
        "geography_label": response["geography_label"],
        "dataset_ref": "geo:source:census-acs-5yr-api",
        "source_url": response["url"],
        "variables": CENSUS_PROFILE_VARIABLES,
        "metrics": metrics,
        "raw_record": record,
    }


@mcp.tool()
def get_bls_unemployment(
    geography: str = "onondaga_county",
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
) -> dict[str, Any]:
    """Return official BLS LAUS unemployment-rate history for supported local geographies."""
    current_year = datetime.now().year
    start = start_year or max(current_year - 1, 1990)
    end = end_year or current_year
    if not (1990 <= start <= end <= current_year) or end - start > 25:
        raise ValueError(
            f"BLS years must satisfy 1990 <= start_year <= end_year <= {current_year}, span <= 25"
        )
    geography_key = _normalize_supported_geography(geography)
    if geography_key not in BLS_LAUS_GEOGRAPHIES:
        supported = ", ".join(sorted(BLS_LAUS_GEOGRAPHIES))
        raise ValueError(
            f"BLS LAUS support is currently limited to: {supported}. Census tools support Syracuse city as well."
        )
    series_info = BLS_LAUS_GEOGRAPHIES[geography_key]
    payload = _post_json(
        BLS_PUBLIC_API_URL,
        {
            "seriesid": [series_info["series_id"]],
            "startyear": str(start),
            "endyear": str(end),
        },
    )
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected BLS API response shape")
    series_list = (payload.get("Results") or {}).get("series") or [{}]
    series = series_list[0] if isinstance(series_list, list) and series_list else {}
    rows = []
    for item in series.get("data") or []:
        if not isinstance(item, dict):
            continue
        footnotes = [
            note.get("text")
            for note in (item.get("footnotes") or [])
            if isinstance(note, dict) and note.get("text")
        ]
        rows.append(
            {
                "year": item.get("year"),
                "period": item.get("period"),
                "period_name": item.get("periodName"),
                "value": _safe_number(item.get("value")),
                "latest": item.get("latest") == "true",
                "footnotes": footnotes,
            }
        )
    return {
        "source": "bls",
        "program": "LAUS",
        "geography": geography_key,
        "geography_label": series_info["label"],
        "series_id": series_info["series_id"],
        "series_title": series_info["series_title"],
        "dataset_ref": "geo:source:bls-laus",
        "source_url": BLS_PUBLIC_API_URL,
        "start_year": start,
        "end_year": end,
        "records": rows,
        "api_status": payload.get("status"),
        "messages": payload.get("message", []),
    }


@mcp.tool()
def search_health_data_ny_datasets(
    query: str = "",
    geography: str = "Onondaga County",
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Search the official Health Data NY catalog for datasets relevant to a local geography."""
    terms = " ".join(part for part in [query.strip(), geography.strip()] if part).strip()
    payload = _health_catalog_search(terms, limit=limit)
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        return []
    return [_health_dataset_summary(entry) for entry in results if isinstance(entry, dict)]


@mcp.tool()
def query_health_data_ny(
    dataset_id: str,
    county: Optional[str] = None,
    municipality: Optional[str] = None,
    select: Optional[str] = None,
    where: Optional[str] = None,
    order: Optional[str] = None,
    limit: int = 25,
) -> dict[str, Any]:
    """Query a Health Data NY dataset through its official SODA endpoint, with optional county or municipality filters."""
    if not re.fullmatch(r"[a-z0-9]{4}-[a-z0-9]{4}", dataset_id):
        raise ValueError("Invalid Health Data NY dataset ID")
    detail = _health_catalog_detail(dataset_id)
    summary = _health_dataset_summary(detail)
    clauses: list[str] = []
    if county:
        county_column = summary.get("county_filter_column")
        if not county_column:
            raise ValueError(f"Dataset {dataset_id} does not advertise a county filter column")
        clauses.append(_socrata_match_clause(county_column, county, include_county_suffix=True))
    if municipality:
        municipality_column = summary.get("municipality_filter_column")
        if not municipality_column:
            raise ValueError(
                f"Dataset {dataset_id} does not advertise a municipality filter column"
            )
        clauses.append(_socrata_match_clause(municipality_column, municipality))
    if where:
        clauses.append(f"({where})")

    params: dict[str, Any] = {"$limit": max(1, min(limit, 100))}
    if select:
        params["$select"] = select
    if order:
        params["$order"] = order
    if clauses:
        params["$where"] = " AND ".join(clauses)

    url = f"{HEALTH_DATA_NY_RESOURCE_BASE_URL}/{dataset_id}.json"
    records = _fetch_json_any(url, params=params)
    if not isinstance(records, list):
        raise RuntimeError(f"Unexpected Health Data NY response shape for {dataset_id}")
    return {
        "source": "health_data_ny",
        "dataset_ref": "geo:source:health-data-ny",
        "dataset_id": dataset_id,
        "dataset_title": summary["title"],
        "source_url": url,
        "query_params": params,
        "record_count": len(records),
        "records": records,
        "dataset_summary": summary,
    }


@mcp.tool()
def get_dataset(dataset_ref: str) -> dict[str, Any]:
    """Get normalized metadata for a Hub item or REST dataset."""
    return _dataset_detail(dataset_ref)


@mcp.tool()
def list_layers(dataset_ref: str) -> list[dict[str, Any]]:
    """List layers or tables associated with a Hub item or REST dataset."""
    return _list_layers_for_ref(dataset_ref)


@mcp.tool()
def query_features(
    dataset_ref: str,
    layer_id: Optional[int] = None,
    where: str = "1=1",
    out_fields: str = "*",
    limit: int = 100,
    offset: int = 0,
    order_by: Optional[str] = None,
    bbox: Optional[str] = None,
    return_geometry: bool = False,
) -> dict[str, Any]:
    """Run a read-only ArcGIS query against a Syracuse dataset.

    `where`/`order_by` pass through to ArcGIS by design (read-only public
    data); `bbox` and `out_fields` are shape-validated.
    """
    if bbox is not None and not re.fullmatch(r"-?\d+(\.\d+)?(,-?\d+(\.\d+)?){3}", bbox.strip()):
        raise ValueError("bbox must be 'xmin,ymin,xmax,ymax' numeric coordinates")
    if out_fields.strip() != "*" and not re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*(\s*,\s*[A-Za-z_][A-Za-z0-9_]*)*", out_fields.strip()
    ):
        raise ValueError("out_fields must be '*' or a comma-separated field list")
    target_dataset_id = _normalize_query_target(dataset_ref, layer_id)
    response = _query_rest_dataset(
        target_dataset_id,
        where=where,
        out_fields=out_fields,
        limit=limit,
        offset=offset,
        order_by=order_by,
        bbox=bbox,
        return_geometry=return_geometry,
    )
    return {
        "dataset_ref": dataset_ref,
        "query_dataset_ref": _dataset_ref_from_id(target_dataset_id),
        "where": where,
        "out_fields": out_fields,
        "limit": max(1, min(limit, 1000)),
        "offset": max(0, offset),
        "returned_feature_count": len(response.get("features", [])),
        "exceeded_transfer_limit": response.get("exceededTransferLimit", False),
        "data": response,
    }


@mcp.tool()
def sample_records(
    dataset_ref: str, layer_id: Optional[int] = None, limit: int = 5
) -> dict[str, Any]:
    """Return a small sample of records from a Syracuse dataset."""
    return query_features(
        dataset_ref=dataset_ref,
        layer_id=layer_id,
        where="1=1",
        out_fields="*",
        limit=max(1, min(limit, 25)),
        offset=0,
        return_geometry=False,
    )


@mcp.tool()
def search_library_catalog(
    query: str,
    field: str = "keyword",
    format: Optional[str] = None,
    branch: Optional[str] = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Search the official OCPL Polaris catalog."""
    if not query.strip():
        raise ValueError("query must not be empty")
    if field.lower() not in {"keyword", "title", "author", "subject", "isbn", "series"}:
        raise ValueError("field must be one of: keyword, title, author, subject, isbn, series")
    results = _search_catalog_results(query=query, field=field, format_filter=format, limit=limit)
    if branch:
        needle = branch.strip().lower()
        results = [
            result
            for result in results
            if needle in (result.get("local_availability") or "").lower()
            or needle in (result.get("system_availability") or "").lower()
        ]
    return results[: max(1, min(limit, 100))]


@mcp.tool()
def get_library_item(item_ref_or_url: str) -> dict[str, Any]:
    """Get detail for an OCPL catalog item."""
    return _get_catalog_item_detail(item_ref_or_url)


@mcp.tool()
def list_library_item_availability(item_ref_or_url: str) -> dict[str, Any]:
    """List branch-level availability rows for an OCPL catalog item."""
    return _get_item_availability(item_ref_or_url)


@mcp.tool()
def open_library_login_browser(
    timeout_secs: int = OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS,
) -> dict[str, Any]:
    """Open a persistent OCPL Playwright browser session and wait for manual login."""
    _require_credential_tool("open_library_login_browser")
    context = _ocpl_browser_context(headless=False)
    page = _ocpl_browser_page(context)
    page.goto(_ocpl_account_url(), wait_until="networkidle", timeout=60000)
    authenticated = _is_ocpl_browser_authenticated(page, page.inner_text("body"))
    if not authenticated:
        authenticated = _browser_wait_for_logged_in(page, max(30, min(timeout_secs, 600)))
    return {
        "authenticated": authenticated,
        "source": "ocpl_catalog",
        "page_url": page.url,
        "profile_dir": _ensure_ocpl_profile_dir(),
        "messages": (
            ["Browser login captured in the live OCPL Playwright session."]
            if authenticated
            else [
                "Browser login was not completed before the timeout expired. Re-run open_library_login_browser() and finish login in the opened window."
            ]
        ),
    }


@mcp.tool()
def check_library_login_status() -> dict[str, Any]:
    """Check whether the persistent OCPL Playwright browser session is already logged in."""
    _require_credential_tool("check_library_login_status")
    return _ocpl_browser_login_status()


@mcp.tool()
def get_library_session_state() -> dict[str, Any]:
    """Return the current OCPL browser-session state for plain-English workflow tools."""
    _require_credential_tool("get_library_session_state")
    return _library_session_state()


@mcp.tool()
def close_library_browser_session() -> dict[str, Any]:
    """Close the live OCPL Playwright browser session held by the MCP server."""
    _require_credential_tool("close_library_browser_session")
    _close_ocpl_browser_runtime()
    return {
        "closed": True,
        "source": "ocpl_catalog",
        "profile_dir": _ensure_ocpl_profile_dir(),
        "messages": ["Closed the live OCPL Playwright browser session."],
    }


@mcp.tool()
def get_library_account_browser() -> dict[str, Any]:
    """Return the OCPL account overview using the persistent Playwright browser session."""
    _require_credential_tool("get_library_account_browser")
    return _browser_account_tables(_ocpl_account_url())


@mcp.tool()
def list_library_loans_browser() -> dict[str, Any]:
    """Return the OCPL items-out page using the persistent Playwright browser session."""
    _require_credential_tool("list_library_loans_browser")
    return _browser_account_tables(_ocpl_loans_url())


@mcp.tool()
def list_library_holds_browser() -> dict[str, Any]:
    """Return the OCPL holds page using the persistent Playwright browser session."""
    _require_credential_tool("list_library_holds_browser")
    return _browser_account_tables(_ocpl_holds_url())


@mcp.tool()
def renew_library_items_browser(loan_ids: Optional[str] = None) -> dict[str, Any]:
    """Attempt to renew OCPL items using the persistent Playwright browser session."""
    _require_credential_tool("renew_library_items_browser")
    return _browser_renew_items(loan_ids=loan_ids)


@mcp.tool()
def place_library_hold_browser(
    item_ref_or_url: str,
    pickup_branch: Optional[str] = None,
) -> dict[str, Any]:
    """Attempt to place an OCPL hold using the persistent Playwright browser session."""
    _require_credential_tool("place_library_hold_browser")
    return _browser_place_hold(item_ref_or_url=item_ref_or_url, pickup_branch=pickup_branch)


@mcp.tool()
def manage_library_book(
    query_or_item: str,
    action: str = "search",
    pickup_branch: Optional[str] = None,
    limit: int = 5,
) -> dict[str, Any]:
    """High-level OCPL workflow tool for searching books, checking availability, placing holds, and verifying holds."""
    if not query_or_item.strip():
        raise ValueError("query_or_item must not be empty")
    normalized_action = action.strip().lower().replace("-", "_")
    if normalized_action in {"place_hold", "verify_hold"}:
        _require_credential_tool("manage_library_book")
    if normalized_action not in {"search", "availability", "place_hold", "verify_hold"}:
        raise ValueError("action must be one of: search, availability, place_hold, verify_hold")

    if (
        query_or_item.startswith("ocpl:catalog:")
        or query_or_item.isdigit()
        or query_or_item.startswith("http")
    ):
        item_ref = _resolve_item_ref_for_browser(query_or_item)[1]
        selected_item = _get_catalog_item_detail(item_ref)
        search_results = [selected_item]
    else:
        search_results = search_library_catalog(query=query_or_item, limit=max(1, min(limit, 10)))
        selected_result = _choose_catalog_match(search_results, query_or_item)
        selected_item = (
            _get_catalog_item_detail(selected_result["item_ref"]) if selected_result else None
        )
        item_ref = selected_item["item_ref"] if selected_item else None

    if normalized_action == "search":
        return {
            "action": normalized_action,
            "query": query_or_item,
            "result_count": len(search_results),
            "selected_item": selected_item,
            "results": search_results[: max(1, min(limit, 10))],
        }

    if not selected_item or not item_ref:
        return {
            "action": normalized_action,
            "query": query_or_item,
            "result_count": len(search_results),
            "results": search_results[: max(1, min(limit, 10))],
            "messages": ["No OCPL catalog match was found for that query."],
        }

    if normalized_action == "availability":
        availability = list_library_item_availability(item_ref)
        return {
            "action": normalized_action,
            "query": query_or_item,
            "selected_item": selected_item,
            "availability": availability,
        }

    if normalized_action == "place_hold":
        session_state = _library_session_state()
        if not session_state.get("authenticated"):
            return {
                "action": normalized_action,
                "query": query_or_item,
                "selected_item": selected_item,
                "session_state": session_state,
                "messages": [
                    "OCPL login is required before placing a hold. Run open_library_login_browser() and sign in, then retry."
                ],
            }
        hold_result = place_library_hold_browser(item_ref, pickup_branch=pickup_branch)
        verification = _verify_hold_for_item(item_ref)
        return {
            "action": normalized_action,
            "query": query_or_item,
            "selected_item": selected_item,
            "hold_result": hold_result,
            "verification": verification,
        }

    verification = _verify_hold_for_item(item_ref)
    return {
        "action": normalized_action,
        "query": query_or_item,
        "selected_item": selected_item,
        "verification": verification,
    }


@mcp.tool()
def get_library_account(barcode: str, pin: str) -> dict[str, Any]:
    """Log in to the OCPL Polaris patron account and return the account overview."""
    _require_credential_tool("get_library_account")
    target = f"{OCPL_CATALOG_BASE_URL}/patronaccount/default.aspx?ctx=1.1033.0.0.6"
    _session, response = _login_to_polaris(target, barcode, pin)
    tables = _extract_account_tables(response.text, response.url)
    lines = _strip_html_to_lines(response.text)
    return {
        "authenticated": True,
        "source": "ocpl_catalog",
        "page_url": response.url,
        "tables": tables,
        "messages": [line for line in lines if "message" in line.lower()][:10],
        "logout_url": f"{OCPL_CATALOG_BASE_URL}/logon.aspx?logoff=1&src=default.aspx&ctx=1.1033.0.0.6",
    }


@mcp.tool()
def list_library_loans(barcode: str, pin: str) -> dict[str, Any]:
    """Log in to OCPL and return the current items-out page as structured tables."""
    _require_credential_tool("list_library_loans")
    target = f"{OCPL_CATALOG_BASE_URL}/patronaccount/itemsout.aspx?ctx=1.1033.0.0.6"
    _session, response = _login_to_polaris(target, barcode, pin)
    return {
        "authenticated": True,
        "source": "ocpl_catalog",
        "page_url": response.url,
        "tables": _extract_account_tables(response.text, response.url),
    }


@mcp.tool()
def list_library_holds(barcode: str, pin: str) -> dict[str, Any]:
    """Log in to OCPL and return the patron hold/request page as structured tables."""
    _require_credential_tool("list_library_holds")
    target = f"{OCPL_CATALOG_BASE_URL}/patronaccount/requests.aspx?ctx=1.1033.0.0.6"
    _session, response = _login_to_polaris(target, barcode, pin)
    return {
        "authenticated": True,
        "source": "ocpl_catalog",
        "page_url": response.url,
        "tables": _extract_account_tables(response.text, response.url),
    }


@mcp.tool()
def renew_library_items(
    barcode: str,
    pin: str,
    loan_ids: Optional[str] = None,
) -> dict[str, Any]:
    """Attempt to renew OCPL items out using the authenticated Polaris items-out page."""
    _require_credential_tool("renew_library_items")
    target = f"{OCPL_CATALOG_BASE_URL}/patronaccount/itemsout.aspx?ctx=1.1033.0.0.6"
    session, response = _login_to_polaris(target, barcode, pin)
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.find("form")
    if form is None:
        raise RuntimeError("Could not locate the OCPL renewal form")
    payload = _form_payload(form)
    checkbox_names = []
    requested_ids = {value.strip() for value in (loan_ids or "").split(",") if value.strip()}
    for checkbox in form.find_all("input", {"type": "checkbox"}):
        name = checkbox.get("name")
        if not name:
            continue
        if (
            requested_ids
            and name not in requested_ids
            and checkbox.get("value") not in requested_ids
        ):
            continue
        payload[name] = checkbox.get("value", "on")
        checkbox_names.append(name)
    if requested_ids and not checkbox_names:
        raise ValueError(f"No loan checkbox matched loan_ids: {sorted(requested_ids)}")
    if not checkbox_names:
        raise ValueError("No renewable loan checkboxes found on the OCPL items-out page")
    renew_field = next(
        (
            name
            for name, value in payload.items()
            if ("renew" in name.lower()) or ("renew" in str(value).lower())
        ),
        None,
    )
    if renew_field is None:
        raise RuntimeError("Could not locate a renewal action on the OCPL items-out page")
    payload[renew_field] = payload.get(renew_field) or "Renew"
    submit_url = _require_catalog_host(
        _absolute_polaris_url(form.get("action") or response.url), "renewal form action"
    )
    renewed = session.post(
        submit_url, data=payload, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True
    )
    renewed.raise_for_status()
    return {
        "authenticated": True,
        "page_url": renewed.url,
        "selected_loan_fields": checkbox_names,
        "tables": _extract_account_tables(renewed.text, renewed.url),
        "messages": [
            line
            for line in _strip_html_to_lines(renewed.text)
            if "renew" in line.lower() or "due" in line.lower()
        ][:20],
    }


@mcp.tool()
def place_library_hold(
    item_ref_or_url: str,
    barcode: str,
    pin: str,
    pickup_branch: Optional[str] = None,
) -> dict[str, Any]:
    """Attempt to place a hold/request for an OCPL catalog item using the public Polaris request flow."""
    _require_credential_tool("place_library_hold")
    if item_ref_or_url.startswith("ocpl:catalog:") or item_ref_or_url.isdigit():
        session, item = _catalog_item_with_session(
            _extract_polaris_item_control_number(item_ref_or_url)
        )
    else:
        session = _new_polaris_session()
        item = _get_catalog_item_detail(item_ref_or_url)
    request_url = item.get("request_url")
    if not request_url:
        raise ValueError("This OCPL catalog item does not expose a request URL")
    _require_catalog_host(request_url, "request URL")
    first_page = session.get(request_url, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True)
    first_page.raise_for_status()
    first_text = " ".join(_strip_html_to_lines(first_page.text))
    if "Your session has timed out." in first_text:
        raise ValueError(
            "The OCPL request URL is session-specific and expired. Use an ocpl:catalog item reference instead of a raw request URL."
        )
    if "Please enter your barcode" in first_text:
        login_url = (
            f"{OCPL_CATALOG_BASE_URL}/logon.aspx?src={quote(request_url, safe='')}&ctx=1.1033.0.0.6"
        )
        _session, login_response = _login_to_polaris(
            login_url,
            barcode,
            pin,
        )
        session = _session
    else:
        login_response = first_page

    logged_in_soup = BeautifulSoup(login_response.text, "html.parser")
    submit_form = logged_in_soup.find("form")
    if submit_form is None:
        raise RuntimeError("Could not locate the post-login OCPL request form")
    submit_payload = _form_payload(submit_form)
    pickup_select = next(
        (
            select
            for select in submit_form.find_all("select")
            if "pickup" in (select.get("name") or "").lower()
        ),
        None,
    )
    pickup_options: list[dict[str, str]] = []
    if pickup_select and pickup_select.get("name"):
        for option in pickup_select.find_all("option"):
            value = option.get("value", "")
            label = " ".join(option.get_text(" ", strip=True).split())
            if value:
                pickup_options.append({"value": value, "label": label})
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
            submit_payload[pickup_select["name"]] = match["value"]
        else:
            current = submit_payload.get(pickup_select["name"], "")
            if not current and pickup_options:
                raise ValueError(
                    f"pickup_branch is required for this request. Options: {[option['label'] for option in pickup_options]}"
                )
    activation_input = next(
        (
            input_tag
            for input_tag in submit_form.find_all("input")
            if input_tag.get("name") and "activation" in input_tag["name"].lower()
        ),
        None,
    )
    if activation_input and activation_input.get("name"):
        today = datetime.now()
        submit_payload[activation_input["name"]] = activation_input.get("value") or (
            f"{today.month}/{today.day}/{today.year}"
        )
    submit_field = next(
        (
            name
            for name, value in submit_payload.items()
            if "submit request" in str(value).lower()
            or "buttonsubmit" in name.lower()
            or "buttonrequest" in name.lower()
        ),
        None,
    )
    if submit_field is None:
        raise ValueError(
            _extract_login_error(" ".join(_strip_html_to_lines(login_response.text)))
            or "Could not locate the OCPL submit-request action"
        )
    submit_payload[submit_field] = submit_payload.get(submit_field) or "Submit Request"
    final_response = session.post(
        _require_catalog_host(
            _absolute_polaris_url(submit_form.get("action") or login_response.url),
            "hold form action",
        ),
        data=submit_payload,
        timeout=REQUEST_TIMEOUT_SECS,
        allow_redirects=True,
    )
    final_response.raise_for_status()
    final_lines = _strip_html_to_lines(final_response.text)
    return {
        "authenticated": True,
        "item_ref": item["item_ref"],
        "title": item["title"],
        "request_url": request_url,
        "pickup_options": pickup_options,
        "page_url": final_response.url,
        "success": any(
            phrase in line.lower()
            for line in final_lines
            for phrase in (
                "your request has been placed",
                "go to your list of hold requests",
                "your hold has been placed",
                "request placed successfully",
            )
        ),
        "messages": [
            line
            for line in final_lines
            if any(word in line.lower() for word in ["request", "hold", "pickup", "available"])
        ][:20],
    }


@mcp.tool()
def list_library_branches(branch_type: Optional[str] = None) -> list[dict[str, Any]]:
    """List official OCPL branches and their basic metadata."""
    if branch_type is not None and branch_type not in {"city", "suburban", "central"}:
        raise ValueError("branch_type must be one of: city, suburban, central")
    branches = _ocpl_branches()
    if branch_type:
        branches = [branch for branch in branches if branch.get("branch_type") == branch_type]
    return branches


@mcp.tool()
def search_library_events(
    query: str = "",
    branch: Optional[str] = None,
    audience: Optional[str] = None,
    category: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Search upcoming OCPL LibCal events discovered from the official LibCal homepage."""
    query_lower = query.strip().lower()
    branch_lower = branch.strip().lower() if branch else None
    audience_lower = audience.strip().lower() if audience else None
    category_lower = category.strip().lower() if category else None
    try:
        parsed_from = datetime.strptime(date_from, "%Y-%m-%d").date() if date_from else None
        parsed_to = datetime.strptime(date_to, "%Y-%m-%d").date() if date_to else None
    except ValueError as exc:
        raise ValueError("date_from/date_to must be YYYY-MM-DD") from exc
    if parsed_from and parsed_to and parsed_from > parsed_to:
        raise ValueError("date_from must not be after date_to")
    events = _ocpl_events()
    matches = []
    for event in events:
        haystack = " ".join(
            [
                event.get("title", ""),
                event.get("description", ""),
                event.get("library", ""),
                " ".join(event.get("audience", [])),
                " ".join(event.get("categories", [])),
            ]
        ).lower()
        if query_lower and query_lower not in haystack:
            continue
        if branch_lower and branch_lower not in (event.get("library", "").lower()):
            continue
        if audience_lower and not any(
            audience_lower in value.lower() for value in event.get("audience", [])
        ):
            continue
        if category_lower and not any(
            category_lower in value.lower() for value in event.get("categories", [])
        ):
            continue
        event_date = (
            datetime.strptime(event["date_iso"], "%Y-%m-%d").date()
            if event.get("date_iso")
            else None
        )
        if (parsed_from or parsed_to) and event_date is None:
            continue
        if parsed_from and event_date and event_date < parsed_from:
            continue
        if parsed_to and event_date and event_date > parsed_to:
            continue
        matches.append(event)
    return matches[: max(1, min(limit, 100))]


@mcp.tool()
def get_library_stats(
    library: Optional[str] = None,
    year: Optional[int] = None,
    metric: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Return annual OCPL-adjacent library statistics from the official IMLS PLS dataset."""
    stats = _ocpl_stats()
    if library:
        needle = library.strip().lower()
        stats = [
            stat
            for stat in stats
            if needle in (stat.get("library_name", "").lower())
            or needle in str(stat.get("library_id", "")).lower()
        ]
    if year is not None:
        stats = [stat for stat in stats if stat.get("year") == year]
    if metric:
        metric_key = metric.strip().upper()
        known = {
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
        }
        if metric_key not in known:
            raise ValueError(f"metric must be one of: {', '.join(sorted(known))}")
        return [
            {
                "dataset_ref": stat["dataset_ref"],
                "library_name": stat["library_name"],
                "library_id": stat["library_id"],
                "year": stat["year"],
                "metric": metric_key,
                "value": stat.get("metrics", {}).get(metric_key),
                "source_url": stat["url"],
            }
            for stat in stats
        ]
    return stats


@mcp.tool()
def compare_library_sources(entity_ref_or_query: str) -> dict[str, Any]:
    """Compare branch, event, and annual-stat matches for an OCPL query or OCPL reference."""
    if entity_ref_or_query.startswith("ocpl:"):
        detail = _dataset_detail(entity_ref_or_query)
        title = detail.get("title", "")
        return {
            "query": entity_ref_or_query,
            "detail": detail,
            "branch_matches": search_datasets(
                query=title, source="ocpl", topic="libraries", limit=10
            ),
            "event_matches": search_library_events(query=title, limit=10),
            "stat_matches": get_library_stats(library=title),
        }
    needle = entity_ref_or_query.strip().lower()
    return {
        "query": entity_ref_or_query,
        "branch_matches": [
            branch
            for branch in list_library_branches()
            if needle in branch.get("title", "").lower()
            or needle in (branch.get("address") or "").lower()
        ],
        "event_matches": search_library_events(query=entity_ref_or_query, limit=10),
        "stat_matches": get_library_stats(library=entity_ref_or_query),
    }


@mcp.tool()
def compare_sources(query_or_dataset_ref: str) -> dict[str, Any]:
    """Compare how a dataset or search term appears in the curated Hub catalog vs raw REST services."""
    if not query_or_dataset_ref.strip():
        raise ValueError("query_or_dataset_ref must not be empty")
    if query_or_dataset_ref.startswith(("hub:item:", "rest:dataset:")):
        source, _raw_id = _parse_dataset_ref(query_or_dataset_ref)
        if source == "hub":
            hub_detail = _dataset_detail(query_or_dataset_ref)
            rest_matches = []
            linked = hub_detail.get("linked_rest_service")
            if linked:
                rest_matches = _get_rest_layers_from_service(
                    linked["folder"], linked["name"], linked["type"]
                )
            else:
                rest_matches = _rest_dataset_by_title(hub_detail["title"], limit=5)
            return {
                "query": query_or_dataset_ref,
                "preferred_source": "hub",
                "hub": hub_detail,
                "rest_matches": rest_matches,
                "notes": "Prefer the Hub item when it exists publicly and resolves cleanly to a REST endpoint.",
            }

        rest_detail = _dataset_detail(query_or_dataset_ref)
        hub_matches = search_datasets(
            query=rest_detail["title"],
            source="hub",
            curated_only=True,
            include_rest_only=False,
            limit=5,
        )
        return {
            "query": query_or_dataset_ref,
            "preferred_source": "hub" if hub_matches else "rest",
            "rest": rest_detail,
            "hub_matches": hub_matches,
            "notes": "REST-only datasets are useful for completeness, but Hub matches are better public defaults.",
        }
    if query_or_dataset_ref.startswith("ocpl:"):
        detail = _dataset_detail(query_or_dataset_ref)
        return {
            "query": query_or_dataset_ref,
            "preferred_source": "ocpl",
            "ocpl": detail,
            "related_ocpl_matches": search_datasets(
                query=detail["title"],
                source="ocpl",
                curated_only=True,
                include_rest_only=False,
                limit=5,
            ),
            "notes": "OCPL records come from official library pages, LibCal event pages, and IMLS annual statistics.",
        }

    hub_matches = search_datasets(
        query=query_or_dataset_ref,
        source="hub",
        curated_only=True,
        include_rest_only=False,
        limit=10,
    )
    rest_matches = search_datasets(
        query=query_or_dataset_ref,
        source="rest",
        curated_only=False,
        include_rest_only=True,
        limit=10,
    )
    ocpl_matches = search_datasets(
        query=query_or_dataset_ref,
        source="ocpl",
        curated_only=True,
        include_rest_only=False,
        limit=10,
    )
    return {
        "query": query_or_dataset_ref,
        "preferred_source": "hub" if hub_matches else ("ocpl" if ocpl_matches else "rest"),
        "hub_matches": hub_matches,
        "rest_matches": rest_matches,
        "ocpl_matches": ocpl_matches,
    }


@mcp.tool()
def suggest_products(
    topic: Optional[str] = None, audience: str = "citizen", limit: int = 5
) -> list[dict[str, Any]]:
    """Suggest product ideas grounded in Syracuse open data availability."""
    if topic is not None and topic not in PRODUCT_TEMPLATES:
        raise ValueError(f"topic must be one of: {', '.join(sorted(PRODUCT_TEMPLATES))}")
    chosen_topics = [topic] if topic else _default_product_topics()
    ideas: list[dict[str, Any]] = []

    for selected_topic in chosen_topics:
        if selected_topic not in PRODUCT_TEMPLATES:
            continue
        curated_matches = search_datasets(
            topic=selected_topic,
            source="hub",
            curated_only=True,
            include_rest_only=False,
            limit=6,
        )
        rest_matches = search_datasets(
            topic=selected_topic,
            source="rest",
            curated_only=False,
            include_rest_only=True,
            limit=6,
        )
        ocpl_matches = search_datasets(
            topic=selected_topic,
            source="ocpl",
            curated_only=True,
            include_rest_only=False,
            limit=6,
        )
        supporting = (curated_matches + rest_matches + ocpl_matches)[:6]
        if not supporting:
            continue

        for template in PRODUCT_TEMPLATES[selected_topic]:
            ideas.append(
                {
                    "product_name": template["product_name"],
                    "audience": audience,
                    "topic": selected_topic,
                    "user_problem": template["user_problem"],
                    "primary_datasets": [
                        {
                            "dataset_ref": dataset["dataset_ref"],
                            "title": dataset["title"],
                            "source": dataset["source"],
                            "url": dataset["url"],
                        }
                        for dataset in supporting[:4]
                    ],
                    "why_the_data_is_sufficient_or_insufficient": (
                        "Sufficient for an MVP because Syracuse exposes multiple relevant layers in this topic area, "
                        "but production quality will depend on address/entity matching and refresh consistency."
                    ),
                    "mvp_features": template["mvp_features"],
                    "monetization_or_funding": template["monetization_or_funding"],
                    "implementation_risk": template["implementation_risk"],
                    "freshness_dependency": "Moderate to high. The product should surface source timestamps and note whether a layer is historical or current.",
                    "recommended_next_step": template["recommended_next_step"],
                }
            )
            if len(ideas) >= max(1, min(limit, 20)):
                return ideas

    return ideas[: max(1, min(limit, 20))]
