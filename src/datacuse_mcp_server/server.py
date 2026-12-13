from __future__ import annotations

import csv
from concurrent.futures import ThreadPoolExecutor
import html as html_lib
import io
import json
import os
import re
import threading
import time
import zipfile
from collections import Counter
from datetime import datetime
from typing import Any, Optional
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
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

ARCGIS_REST_BASE_URL = os.getenv(
    "SYRACUSE_ARCGIS_BASE_URL",
    "https://services6.arcgis.com/bdPqSfflsdgFRVVM/ArcGIS/rest/services",
)
HUB_BASE_URL = os.getenv("SYRACUSE_HUB_BASE_URL", "https://data.syr.gov")
HUB_SHARING_BASE_URL = os.getenv(
    "SYRACUSE_HUB_SHARING_BASE_URL", "https://www.arcgis.com/sharing/rest"
)
HUB_SITE_ITEM_ID = os.getenv(
    "SYRACUSE_HUB_SITE_ITEM_ID", "86710986bc1842389faaa1c17fe654cf"
)
HUB_PUBLIC_GROUP_ID = os.getenv("SYRACUSE_HUB_PUBLIC_GROUP_ID")
OCPL_BASE_URL = os.getenv("OCPL_BASE_URL", "https://www.onlib.org")
OCPL_LOCATIONS_URL = os.getenv("OCPL_LOCATIONS_URL", f"{OCPL_BASE_URL}/locations")
OCPL_LIBCAL_BASE_URL = os.getenv("OCPL_LIBCAL_BASE_URL", "https://onlib-central.libcal.com")
OCPL_LIBCAL_HOME_URL = os.getenv("OCPL_LIBCAL_HOME_URL", f"{OCPL_LIBCAL_BASE_URL}/")
OCPL_CATALOG_BASE_URL = os.getenv("OCPL_CATALOG_BASE_URL", "https://catalog.onlib.org/polaris")
OCPL_CATALOG_SEARCH_URL = os.getenv(
    "OCPL_CATALOG_SEARCH_URL", f"{OCPL_CATALOG_BASE_URL}/search/"
)
OCPL_PLAYWRIGHT_PROFILE_DIR = os.getenv(
    "OCPL_PLAYWRIGHT_PROFILE_DIR",
    os.path.join(os.getcwd(), "data", "ocpl_playwright_profile"),
)
OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS = int(
    os.getenv("OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS", "180")
)
IMLS_PLS_FY2023_ZIP_URL = os.getenv(
    "IMLS_PLS_FY2023_ZIP_URL",
    "https://www.imls.gov/sites/default/files/2025-08/pls_fy2023_csv.zip",
)
CENSUS_API_BASE_URL = os.getenv("CENSUS_API_BASE_URL", "https://api.census.gov/data")
BLS_PUBLIC_API_URL = os.getenv(
    "BLS_PUBLIC_API_URL", "https://api.bls.gov/publicAPI/v2/timeseries/data/"
)
HEALTH_DATA_NY_CATALOG_API_URL = os.getenv(
    "HEALTH_DATA_NY_CATALOG_API_URL", "https://api.us.socrata.com/api/catalog/v1"
)
HEALTH_DATA_NY_RESOURCE_BASE_URL = os.getenv(
    "HEALTH_DATA_NY_RESOURCE_BASE_URL", "https://health.data.ny.gov/resource"
)

REQUEST_TIMEOUT_SECS = 30
DATASET_CACHE_TTL_SECS = int(os.getenv("DATASET_CACHE_TTL_SECS", "3600"))

DEFAULT_HTTP_HOST = os.getenv("MCP_HTTP_HOST", "127.0.0.1")
DEFAULT_HTTP_PORT = int(os.getenv("MCP_HTTP_PORT", "2091"))
DEFAULT_HTTP_PATH = os.getenv("MCP_HTTP_PATH", "/mcp")

CURRENT_YEAR = datetime.now().year

CENSUS_GEOGRAPHIES: dict[str, dict[str, str]] = {
    "onondaga_county": {
        "label": "Onondaga County, New York",
        "for": "county:067",
        "in": "state:36",
    },
    "syracuse_city": {
        "label": "Syracuse city, New York",
        "for": "place:73000",
        "in": "state:36",
    },
}

CENSUS_PROFILE_VARIABLES: dict[str, str] = {
    "population": "B01001_001E",
    "median_household_income": "B19013_001E",
    "median_gross_rent": "B25064_001E",
    "median_home_value": "B25077_001E",
    "housing_units": "B25001_001E",
    "occupied_housing_units": "B25003_001E",
    "owner_occupied_units": "B25003_002E",
    "renter_occupied_units": "B25003_003E",
    "poverty_universe": "B17001_001E",
    "poverty_count": "B17001_002E",
}

BLS_LAUS_GEOGRAPHIES: dict[str, dict[str, str]] = {
    "onondaga_county": {
        "label": "Onondaga County, New York",
        "series_id": "LAUCN360670000000003",
        "series_title": "Unemployment Rate",
    }
}

TOPIC_RULES: dict[str, tuple[str, ...]] = {
    "housing/property": (
        "housing",
        "rental",
        "registry",
        "vacant",
        "unfit",
        "parcel",
        "assessment",
        "landlord",
        "property",
        "certificate of compliance",
        "cityowned",
        "city owned",
    ),
    "public safety/crime": (
        "crime",
        "offense",
        "offences",
        "police",
        "complaint",
        "personnel complaints",
        "parking violations",
        "ticket",
        "public safety",
        "fire incidents",
    ),
    "infrastructure/transportation": (
        "road",
        "street",
        "pavement",
        "sidewalk",
        "bike",
        "transport",
        "fatality",
        "resurfacing",
        "reconstruction",
        "bus",
        "centro",
    ),
    "sanitation/winter operations": (
        "snow",
        "trash",
        "sanitation",
        "pickup",
        "winter",
        "plow",
        "cityline",
        "service requests",
        "calls for service",
        "seeclickfix",
    ),
    "water/environment/public health": (
        "water",
        "hydrant",
        "lead",
        "fire",
        "temperature",
        "risk",
        "distribution",
        "valve",
        "algae",
        "air",
    ),
    "recreation/parks/art": (
        "park",
        "pool",
        "recreation",
        "community center",
        "athletic",
        "field",
        "court",
        "tree",
        "art",
        "trail",
    ),
    "neighborhood/demographics/education": (
        "census",
        "neighborhood",
        "zip",
        "quadrant",
        "ward",
        "tract",
        "block",
        "ela",
        "kindergarten",
        "school",
        "readiness",
        "historic",
    ),
    "budget/finance": (
        "budget",
        "revenue",
        "fiscal",
        "fy24",
        "open budget",
    ),
    "libraries": (
        "library",
        "libraries",
        "storytime",
        "libcal",
        "book",
        "reading",
        "literacy",
        "branch",
        "catalog",
        "ocpl",
    ),
}

PUBLIC_DATASET_TYPES = (
    "Feature Service",
    "Map Service",
    "CSV",
    "Microsoft Excel",
    "Shapefile",
    "GeoJson",
    "KML",
    "Service Definition",
)

PRODUCT_TEMPLATES: dict[str, list[dict[str, str]]] = {
    "housing/property": [
        {
            "product_name": "RentCheck Syracuse",
            "user_problem": "Renters lack a single place to assess landlord risk, code issues, and rental registration status before signing a lease.",
            "mvp_features": "Property search, rental-registry check, code-violation history, vacant/unfit flags, neighborhood context.",
            "monetization_or_funding": "Consumer freemium plus legal-aid, housing-nonprofit, or newsroom sponsorship.",
            "implementation_risk": "Entity matching across parcel, rental, and violation datasets may be messy.",
            "recommended_next_step": "Validate parcel-to-address joins on 50 sample properties across different neighborhoods.",
        },
        {
            "product_name": "Landlord Portfolio Watch",
            "user_problem": "Residents and watchdog groups struggle to see repeat patterns across owners with many distressed properties.",
            "mvp_features": "Owner rollups, property cluster maps, violation trends, vacancy/unfit alerts.",
            "monetization_or_funding": "B2B subscriptions for journalists, advocates, and researchers.",
            "implementation_risk": "Owner-name normalization may produce false merges without a strong canonical key.",
            "recommended_next_step": "Prototype owner clustering with exact and fuzzy matching, then review precision manually.",
        },
    ],
    "public safety/crime": [
        {
            "product_name": "Block Safety Brief",
            "user_problem": "Residents can find crime maps, but not a simple block-level briefing that combines recent incidents with neighborhood context.",
            "mvp_features": "Address lookup, recent incidents summary, incident mix, trend lines, nearby complaints.",
            "monetization_or_funding": "Neighborhood association licensing or local media partnership.",
            "implementation_risk": "Geocoded incident precision and refresh cadence may affect trust.",
            "recommended_next_step": "Check how recent crime layers and complaint layers align spatially and temporally.",
        }
    ],
    "infrastructure/transportation": [
        {
            "product_name": "Street Health Syracuse",
            "user_problem": "Residents and businesses cannot easily understand resurfacing plans, pavement condition, and bike/sidewalk infrastructure in one place.",
            "mvp_features": "Street scorecards, resurfacing timeline, bike/sidewalk overlays, neighborhood comparisons.",
            "monetization_or_funding": "Grant-funded civic tech or contractor sponsorship.",
            "implementation_risk": "Multiple yearly pavement layers may need careful historical handling.",
            "recommended_next_step": "Benchmark which road and pavement datasets are current versus archival and define preferred defaults.",
        }
    ],
    "sanitation/winter operations": [
        {
            "product_name": "Snow and Trash Navigator",
            "user_problem": "Residents need one workflow for snow routes, trash day, winter rules, and service-request status.",
            "mvp_features": "Address lookup, pickup schedule, emergency snow route status, relevant recent complaints, reminders.",
            "monetization_or_funding": "Resident utility with sponsorship from local institutions.",
            "implementation_risk": "Some winter and sanitation layers may be views with overlapping coverage.",
            "recommended_next_step": "Compare current-view snow and trash layers with older service variants to define the safest endpoint set.",
        }
    ],
    "water/environment/public health": [
        {
            "product_name": "Water Risk Radar",
            "user_problem": "Residents need a simpler way to understand lead, hydrant, and water-main risk near their address.",
            "mvp_features": "Address-based risk panel, nearby water-main breaks, hydrant and lead-related overlays, explainer content.",
            "monetization_or_funding": "Public-health grant or utility education partnership.",
            "implementation_risk": "Health-adjacent products need careful explanation of what the data does and does not prove.",
            "recommended_next_step": "Map which water datasets are suitable for public-facing interpretation versus internal operations only.",
        }
    ],
    "recreation/parks/art": [
        {
            "product_name": "Syracuse Outside",
            "user_problem": "Residents do not have a unified discovery layer for parks, courts, fields, pools, trails, and public art.",
            "mvp_features": "Nearby recreation finder, amenity filters, seasonal info, walking routes, art overlays.",
            "monetization_or_funding": "Tourism, cultural grants, or event sponsorship.",
            "implementation_risk": "Amenity completeness may vary across parks and recreation layers.",
            "recommended_next_step": "Audit attribute completeness for parks, fields, courts, pools, trails, and art records.",
        }
    ],
    "neighborhood/demographics/education": [
        {
            "product_name": "My Block Context",
            "user_problem": "Residents and community groups want a neighborhood dashboard that combines demographics, education, housing stress, and city activity.",
            "mvp_features": "Neighborhood profile pages, tract/block summaries, readiness/ELA overlays, issue snapshots.",
            "monetization_or_funding": "Community planning, nonprofit, or philanthropy funding.",
            "implementation_risk": "Different geography levels complicate clean comparisons.",
            "recommended_next_step": "Define the geographic hierarchy and default rollup behavior before any UI work.",
        }
    ],
    "libraries": [
        {
            "product_name": "OCPL Branch Finder",
            "user_problem": "Residents need a simple way to compare library branches by hours, services, and contact details.",
            "mvp_features": "Branch directory, branch comparison, service filters, hours summary, direct contact links.",
            "monetization_or_funding": "Civic utility funded through public-sector, foundation, or library partnership support.",
            "implementation_risk": "Branch page content may drift because the source is HTML rather than a formal API.",
            "recommended_next_step": "Validate the branch parser across every city and suburban library page and capture the fields that fail most often.",
        },
        {
            "product_name": "Storytime and Programs Explorer",
            "user_problem": "Families and regular patrons need better discovery for upcoming library events than a generic calendar view.",
            "mvp_features": "Upcoming events search, branch filters, audience filters, category filters, calendar export links.",
            "monetization_or_funding": "Consumer-facing public service supported by grants, sponsors, or OCPL partnership.",
            "implementation_risk": "LibCal homepage coverage may not expose every future event without pagination or search-specific scraping.",
            "recommended_next_step": "Measure how many upcoming events appear on the official LibCal homepage and decide whether a deeper event crawl is needed.",
        },
        {
            "product_name": "Library System Transparency Dashboard",
            "user_problem": "Residents, advocates, and trustees do not have a lightweight way to inspect library funding and staffing across Onondaga libraries.",
            "mvp_features": "Annual stats explorer, funding comparisons, staffing trends, per-library profile pages.",
            "monetization_or_funding": "Public-interest dashboard for civic media, advocacy groups, or public-library stakeholders.",
            "implementation_risk": "The first stats feed is annual and lagged, so freshness expectations need to be explicit.",
            "recommended_next_step": "Map the FY2023 IMLS fields you want to expose publicly and document which metrics are system-level versus library-level.",
        },
    ],
}

GEOGRAPHIC_SOURCE_INVENTORY: list[dict[str, Any]] = [
    {
        "source_id": "onondaga-imagemate",
        "title": "Onondaga County Image Mate Online",
        "source_family": "onondaga_county",
        "geography": ["Onondaga County", "Syracuse"],
        "format_access": "portal",
        "mcp_priority": "medium",
        "official_url": "https://ocfintax.ongov.net/Imate/index.aspx",
        "county_filterable": True,
        "syracuse_filterable": True,
        "description": "Official county real-property portal with parcel, tax map, and property information.",
        "why_relevant": "High-value parcel and property data for countywide and Syracuse analysis.",
        "next_access_step": "Validate public-access query mechanics and reuse constraints before adding live MCP scraping.",
    },
    {
        "source_id": "onondaga-plan-onondaga-storymap",
        "title": "Plan Onondaga StoryMap",
        "source_family": "onondaga_county",
        "geography": ["Onondaga County", "Syracuse"],
        "format_access": "dashboard",
        "mcp_priority": "low",
        "official_url": "https://plan.ongov.net/plan-onondaga-storymap-launch/",
        "county_filterable": True,
        "syracuse_filterable": True,
        "description": "Official county planning story map covering housing, mobility, greenways, and other countywide themes.",
        "why_relevant": "Useful contextual planning source, but likely not a clean machine-readable feed.",
        "next_access_step": "Inspect the underlying StoryMap and linked assets for downloadable tables or ArcGIS-backed layers.",
    },
    {
        "source_id": "onondaga-health-cha-chip",
        "title": "Onondaga County Community Health Assessment and Improvement Plan",
        "source_family": "onondaga_county",
        "geography": ["Onondaga County"],
        "format_access": "report",
        "mcp_priority": "low",
        "official_url": "https://healthnews.ongov.net/chachip2025-27/",
        "county_filterable": True,
        "syracuse_filterable": False,
        "description": "Official county health assessment and improvement plan publications with local health indicators and priorities.",
        "why_relevant": "Good county-specific health context and source leads, but not a stable API.",
        "next_access_step": "Follow the linked county publications pages and promote any downloadable tables to first-class MCP sources.",
    },
    {
        "source_id": "ny-open-data-portal",
        "title": "New York State Open Data Portal",
        "source_family": "nys_statewide",
        "geography": ["Onondaga County", "Syracuse", "New York State"],
        "format_access": "api",
        "mcp_priority": "high",
        "official_url": "https://data.ny.gov",
        "developer_url": "https://data.ny.gov/developers",
        "county_filterable": True,
        "syracuse_filterable": True,
        "description": "Official statewide Socrata portal with API-backed datasets that can often be filtered by county or municipality.",
        "why_relevant": "Best general-purpose state ingestion target for structured MCP access.",
        "next_access_step": "Curate a first batch of county/city-relevant dataset IDs and add Socrata query support.",
    },
    {
        "source_id": "ny-county-emergency-management-map",
        "title": "County Emergency Management Offices Map",
        "source_family": "nys_statewide",
        "geography": ["Onondaga County", "New York State"],
        "format_access": "api",
        "mcp_priority": "medium",
        "official_url": "https://data.ny.gov/Public-Safety/County-Emergency-Management-Offices-Map/jiy9-tbtk/about",
        "county_filterable": True,
        "syracuse_filterable": False,
        "description": "Official NY State public-safety dataset listing county emergency management office information.",
        "why_relevant": "Concrete API-backed example of an Onondaga-relevant state dataset.",
        "next_access_step": "Use its SODA endpoint as a test dataset for a future Socrata adapter.",
    },
    {
        "source_id": "health-data-ny",
        "title": "Health Data NY",
        "source_family": "nys_statewide",
        "geography": ["Onondaga County", "Syracuse", "New York State"],
        "format_access": "api",
        "mcp_priority": "high",
        "official_url": "https://health.data.ny.gov",
        "county_filterable": True,
        "syracuse_filterable": "sometimes",
        "description": "Official state health portal with API-backed datasets for county-level health indicators and outcomes.",
        "why_relevant": "Strong source for county-filterable health and public-health indicators.",
        "next_access_step": "Curate specific county-filterable health datasets and add them as MCP-ready state sources.",
    },
    {
        "source_id": "nys-library-public-resources",
        "title": "NYS Library Public Library Resources",
        "source_family": "nys_statewide",
        "geography": ["Onondaga County", "New York State"],
        "format_access": "portal",
        "mcp_priority": "medium",
        "official_url": "https://www.nysl.nysed.gov/libdev/pls/publibresources",
        "county_filterable": True,
        "syracuse_filterable": False,
        "description": "Official NYS Library source for public-library reporting, aid, and historical data access.",
        "why_relevant": "Useful state reference layer that complements the OCPL stats already in the MCP.",
        "next_access_step": "Promote any stable downloadable aid or annual-report tables to dedicated MCP inventory records.",
    },
    {
        "source_id": "census-acs-5yr-api",
        "title": "U.S. Census ACS 5-Year API",
        "source_family": "federal_geo",
        "geography": ["Onondaga County", "Syracuse", "United States"],
        "format_access": "api",
        "mcp_priority": "high",
        "official_url": "https://www.census.gov/data/developers/data-sets/acs-5year.html",
        "county_filterable": True,
        "syracuse_filterable": True,
        "description": "Official Census API documentation for county and place-level demographic, housing, and economic tables.",
        "why_relevant": "Best federal source for Syracuse and Onondaga demographic and housing enrichment.",
        "next_access_step": "Implement a thin Census API adapter keyed by geography and table/variable selection.",
    },
    {
        "source_id": "cdc-places",
        "title": "CDC PLACES Data Portal",
        "source_family": "federal_geo",
        "geography": ["Onondaga County", "Syracuse", "United States"],
        "format_access": "api",
        "mcp_priority": "high",
        "official_url": "https://www.cdc.gov/places/tools/data-portal.html",
        "county_filterable": True,
        "syracuse_filterable": True,
        "description": "Official CDC local health portal with county and place-level health measures and API-capable open data access.",
        "why_relevant": "High-value federal health source for both county and Syracuse place geography.",
        "next_access_step": "Identify the current county and place dataset endpoints and add filtered MCP retrieval.",
    },
    {
        "source_id": "bls-public-api",
        "title": "BLS Public Data API",
        "source_family": "federal_geo",
        "geography": ["Onondaga County", "Syracuse", "United States"],
        "format_access": "api",
        "mcp_priority": "high",
        "official_url": "https://www.bls.gov/developers/",
        "county_filterable": True,
        "syracuse_filterable": True,
        "description": "Official BLS developer API for labor-related time series across multiple programs.",
        "why_relevant": "Primary federal machine interface for labor and unemployment integration.",
        "next_access_step": "Select target series families for county and city labor indicators and map their series IDs.",
    },
    {
        "source_id": "bls-qcew-data-guide",
        "title": "BLS QCEW Downloadable Data Files",
        "source_family": "federal_geo",
        "geography": ["Onondaga County", "United States"],
        "format_access": "download",
        "mcp_priority": "high",
        "official_url": "https://www.bls.gov/cew/about-data/data-files-guide.htm",
        "county_filterable": True,
        "syracuse_filterable": False,
        "description": "Official county employment and wages downloadable data guide for the QCEW program.",
        "why_relevant": "Best federal county-level wages and employment source for Onondaga County.",
        "next_access_step": "Add a file-backed QCEW lookup for Onondaga County using county area code metadata.",
    },
    {
        "source_id": "bls-laus",
        "title": "BLS Local Area Unemployment Statistics",
        "source_family": "federal_geo",
        "geography": ["Onondaga County", "Syracuse", "United States"],
        "format_access": "api",
        "mcp_priority": "high",
        "official_url": "https://www.bls.gov/lau/",
        "county_filterable": True,
        "syracuse_filterable": True,
        "description": "Official BLS program for monthly and annual employment, unemployment, and labor force data for counties and cities.",
        "why_relevant": "Best federal unemployment trend source for county and city slices.",
        "next_access_step": "Map LAUS series IDs for Onondaga County and Syracuse and expose a simple time-series MCP query.",
    },
]

_cache: dict[str, dict[str, Any]] = {}
OCPL_BROWSER_RUNTIME_LOCK = threading.RLock()
OCPL_BROWSER_RUNTIME: dict[str, Any] = {
    "playwright": None,
    "context": None,
    "headless": None,
}

mcp = FastMCP("datacuse-open-data")


def _now() -> float:
    return time.monotonic()


def _get_cache(key: str) -> Any:
    entry = _cache.get(key)
    if not entry:
        return None
    if _now() - entry["ts"] >= DATASET_CACHE_TTL_SECS:
        return None
    return entry["data"]


def _set_cache(key: str, data: Any) -> Any:
    _cache[key] = {"ts": _now(), "data": data}
    return data


def _fetch_json(url: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    merged = {"f": "json"}
    if params:
        merged.update(params)
    response = requests.get(url, params=merged, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
    data = response.json()
    if "error" in data:
        raise RuntimeError(json.dumps(data["error"]))
    return data


def _fetch_arcgis_json(url: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    merged = {"f": "pjson"}
    if params:
        merged.update(params)
    response = requests.get(url, params=merged, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
    data = response.json()
    if "error" in data:
        raise RuntimeError(json.dumps(data["error"]))
    return data


def _sharing_search(query: str, num: int = 25, start: int = 1) -> dict[str, Any]:
    return _fetch_json(
        f"{HUB_SHARING_BASE_URL}/search",
        {"q": query, "num": num, "start": start, "sortField": "title", "sortOrder": "asc"},
    )


def _site_data() -> dict[str, Any]:
    cached = _get_cache("site_data")
    if cached is not None:
        return cached
    data = _fetch_json(f"{HUB_SHARING_BASE_URL}/content/items/{HUB_SITE_ITEM_ID}/data")
    return _set_cache("site_data", data)


def _hub_public_group_id() -> str:
    if HUB_PUBLIC_GROUP_ID:
        return HUB_PUBLIC_GROUP_ID

    site_data = _site_data()
    group_ids = (
        site_data.get("catalogV2", {})
        .get("scopes", {})
        .get("item", {})
        .get("filters", [{}])[0]
        .get("predicates", [{}])[0]
        .get("group", {})
        .get("any", [])
    )
    if not group_ids:
        raise RuntimeError("Could not determine Syracuse Hub public group ID")
    return str(group_ids[0])


def _service_id(folder: str, name: str, service_type: str) -> str:
    return f"{folder}/{name}/{service_type}"


def _dataset_id(folder: str, name: str, service_type: str, layer_id: int) -> str:
    return f"{folder}/{name}/{service_type}/{layer_id}"


def _service_url(folder: str, name: str, service_type: str) -> str:
    if folder == "root":
        return f"{ARCGIS_REST_BASE_URL}/{name}/{service_type}"
    return f"{ARCGIS_REST_BASE_URL}/{folder}/{name}/{service_type}"


def _parse_rest_dataset_id(dataset_id: str) -> tuple[str, str, str, int]:
    parts = dataset_id.split("/")
    if len(parts) != 4:
        raise ValueError("REST dataset IDs must be folder/service/type/layer_id")
    folder, name, service_type, layer_id_raw = parts
    for segment in (folder, name, service_type):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", segment) or segment in {".", ".."}:
            raise ValueError("Invalid REST dataset ID segment")
    return folder, name, service_type, int(layer_id_raw)


def _dataset_ref_from_id(dataset_id: str) -> str:
    return f"rest:dataset:{dataset_id}"


def _hub_ref(item_id: str) -> str:
    return f"hub:item:{item_id}"


def _parse_dataset_ref(dataset_ref: str) -> tuple[str, str]:
    if dataset_ref.startswith("hub:item:"):
        return "hub", dataset_ref.removeprefix("hub:item:")
    if dataset_ref.startswith("rest:dataset:"):
        return "rest", dataset_ref.removeprefix("rest:dataset:")
    if dataset_ref.startswith("ocpl:"):
        return "ocpl", dataset_ref.removeprefix("ocpl:")
    raise ValueError("dataset_ref must start with hub:item: or rest:dataset:")


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(part for part in (_clean_text(v) for v in value) if part)
    return re.sub(r"\s+", " ", str(value)).strip()


def _topic_guess(*values: Any) -> str:
    haystack = " ".join(_clean_text(v).lower() for v in values)
    for topic, keywords in TOPIC_RULES.items():
        if any(keyword in haystack for keyword in keywords):
            return topic
    return "uncategorized"


def _is_view_like(name: str) -> bool:
    lower = name.lower()
    return "view" in lower or "_vw" in lower or lower.endswith("_v2")


def _is_duplicate_candidate(name: str) -> bool:
    lower = name.lower()
    if "copy" in lower or "test" in lower or "draft" in lower:
        return True
    return bool(re.search(r"\bv[2-9]\b", lower))


def _is_historical(name: str) -> bool:
    lower = name.lower()
    if "present" in lower or "current" in lower:
        return False
    years = re.findall(r"(20\d{2})", name)
    return any(int(year) < CURRENT_YEAR for year in years)


def _extract_extent(value: Any) -> Any:
    if isinstance(value, list) and len(value) == 2:
        return value
    if isinstance(value, dict):
        keys = ("xmin", "ymin", "xmax", "ymax")
        if all(k in value for k in keys):
            return {k: value[k] for k in keys}
    return value


def _queryable_from_capabilities(info: dict[str, Any]) -> bool:
    capabilities = _clean_text(info.get("capabilities")).lower()
    if "query" in capabilities:
        return True
    advanced = info.get("advancedQueryCapabilities") or {}
    return bool(advanced) or bool(info.get("supportsStatistics"))


def _downloadable_from_type(item_type: str) -> bool:
    return item_type in {
        "Feature Service",
        "Map Service",
        "CSV",
        "Microsoft Excel",
        "Shapefile",
        "GeoJson",
        "KML",
    }


def _fetch_text(url: str) -> str:
    response = requests.get(
        url,
        timeout=REQUEST_TIMEOUT_SECS,
        headers={"User-Agent": "Mozilla/5.0 DatacuseMCP"},
    )
    response.raise_for_status()
    return response.text


def _fetch_json_any(
    url: str,
    params: Optional[dict[str, Any]] = None,
    headers: Optional[dict[str, str]] = None,
) -> Any:
    response = requests.get(
        url,
        params=params,
        timeout=REQUEST_TIMEOUT_SECS,
        headers=headers,
    )
    response.raise_for_status()
    return response.json()


def _post_json(url: str, payload: dict[str, Any]) -> Any:
    response = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
    return response.json()


def _strip_html_to_lines(html: str) -> list[str]:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|li|tr|td|section|article|main|h1|h2|h3|h4|h5)>", "\n", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return [line for line in lines if line]


def _extract_h1(html: str) -> str:
    match = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", html)
    if not match:
        return ""
    value = re.sub(r"(?s)<[^>]+>", " ", match.group(1))
    return re.sub(r"\s+", " ", html_lib.unescape(value)).strip()


def _find_section_values(lines: list[str], label: str, stop_labels: set[str]) -> list[str]:
    try:
        start = lines.index(label)
    except ValueError:
        return []
    values: list[str] = []
    for line in lines[start + 1 :]:
        if line in stop_labels:
            break
        values.append(line)
    return values


def _slug_from_url(url: str) -> str:
    return url.rstrip("/").split("/")[-1]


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
    return urljoin(f"{OCPL_CATALOG_BASE_URL}/", html_lib.unescape(value))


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


def _extract_polaris_item_control_number(url_or_ref: str) -> str:
    if url_or_ref.startswith("ocpl:catalog:"):
        return url_or_ref.removeprefix("ocpl:catalog:")
    if url_or_ref.isdigit():
        return url_or_ref
    parsed = urlparse(url_or_ref)
    query = parse_qs(parsed.query)
    if "cn" in query and query["cn"]:
        return query["cn"][0]
    if "term" in query and query["term"] and query.get("by", [""])[0].upper() == "CN":
        return query["term"][0]
    raise ValueError(f"Unsupported OCPL catalog item reference: {url_or_ref}")


def _extract_js_embedded_url(value: str) -> str:
    match = re.search(r"'(https?://[^']+|/[^']+)'", value)
    if match:
        return _absolute_polaris_url(match.group(1))
    return _absolute_polaris_url(value)


def _match_pickup_branch(option_text: str, requested_branch: str) -> bool:
    left = re.sub(r"[^a-z0-9]+", " ", option_text.lower()).strip()
    right = re.sub(r"[^a-z0-9]+", " ", requested_branch.lower()).strip()
    if not right or not left:
        return False
    return right in left or left in right


def _submit_catalog_search(
    session: requests.Session,
    query: str,
    search_by: str = "KW",
    limit_filter: str = "TOM=*",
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
        f"{OCPL_CATALOG_BASE_URL}/search/components/ajaxResults.aspx?page=1",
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
    _search_page_url, fragment = _submit_catalog_search(
        session,
        query=query,
        search_by=by_code,
        limit_filter=limit_code,
    )
    soup = BeautifulSoup(fragment, "html.parser")
    results = [
        _parse_catalog_result(node)
        for node in soup.select("div.content-module--search-result")
    ]
    return results[: max(1, min(limit, 100))]


def _catalog_item_with_session(control_number: str) -> tuple[requests.Session, dict[str, Any]]:
    session = _new_polaris_session()
    home = session.get(OCPL_CATALOG_SEARCH_URL, timeout=REQUEST_TIMEOUT_SECS)
    home.raise_for_status()
    search_url = (
        f"{OCPL_CATALOG_BASE_URL}/Search/searchresults.aspx"
        f"?type=Keyword&by=CN&term={quote(control_number)}&page=0"
    )
    response = session.get(search_url, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True)
    response.raise_for_status()
    fragment = session.get(
        f"{OCPL_CATALOG_BASE_URL}/search/components/ajaxResults.aspx?page=1",
        timeout=REQUEST_TIMEOUT_SECS,
    )
    fragment.raise_for_status()
    soup = BeautifulSoup(fragment.text, "html.parser")
    results = [
        _parse_catalog_result(node)
        for node in soup.select("div.content-module--search-result")
    ]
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
    publisher = _extract_labeled_value(lines, "Publication Info:", stop_labels) or _extract_labeled_value(
        lines, "Publisher, Date:", stop_labels
    )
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


def _get_catalog_item_detail(item_ref_or_url: str) -> dict[str, Any]:
    if item_ref_or_url.startswith("http"):
        parsed = urlparse(item_ref_or_url)
        allowed_host = urlparse(OCPL_CATALOG_BASE_URL).hostname
        if parsed.scheme != "https" or parsed.hostname != allowed_host:
            raise ValueError("Catalog item URLs must be on the OCPL catalog host")
        detail_url = item_ref_or_url
    else:
        control_number = _extract_polaris_item_control_number(item_ref_or_url)
        detail_url = _catalog_item_from_control_number(control_number)["detail_url"]
    session = _new_polaris_session()
    response = session.get(detail_url, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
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
                row = {header_cells[index] if index < len(header_cells) else f"column_{index+1}": value for index, value in enumerate(cells)}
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
        session, item = _catalog_item_with_session(_extract_polaris_item_control_number(item_ref_or_url))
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
    response = session.get(availability_url, timeout=REQUEST_TIMEOUT_SECS)
    response.raise_for_status()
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
        pin_field = next((name for name in payload if "password" in name.lower() or "pin" in name.lower()), None)
        submit_field = next(
            (name for name in payload if "buttonlogin" in name.lower() or "buttonsubmit" in name.lower()),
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
    logged_in = session.post(action, data=payload, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True)
    logged_in.raise_for_status()
    text = " ".join(_strip_html_to_lines(logged_in.text))
    if "Please enter your barcode" in text or "Please enter your barcode and PIN" in text:
        raise ValueError(_extract_login_error(text) or "Polaris login failed")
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
                headers[position] if position < len(headers) and headers[position] else f"column_{position+1}": value
                for position, value in enumerate(cells)
            }
            links = [
                {"text": " ".join(link.get_text(" ", strip=True).split()), "url": _absolute_polaris_url(link["href"])}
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
        f"?ctx=1.1033.0.0.6&type=Keyword&term={quote(query)}&by=KW&sort=RELEVANCE&limit=TOM=*&query=&page=0"
    )


def _browser_catalog_cn_search_url(control_number: str) -> str:
    return (
        f"{OCPL_CATALOG_BASE_URL}/Search/searchresults.aspx"
        f"?type=Keyword&by=CN&term={quote(control_number)}&page=0"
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
    if page.locator("input[name*='buttonRequest'], input[value*='Submit Request'], button:has-text('Submit Request')").count() > 0:
        return True
    return False


def _browser_open_request_page(page: Any, item: dict[str, Any]) -> None:
    detail_url = item.get("detail_url")
    request_url = item.get("request_url")
    candidate_urls = [url for url in [request_url, detail_url] if url]
    if not candidate_urls:
        raise RuntimeError(f"Could not resolve an OCPL detail or request URL for {item['item_ref']}")
    for candidate_url in candidate_urls:
        page.goto(candidate_url, wait_until="networkidle", timeout=60000)
        if _browser_is_request_page(page):
            return
        request_link = page.locator(
            "a[href*='/search/request.aspx'], a:has-text('Place Request'), a:has-text('Request It')"
        ).first
        if request_link.count() > 0:
            request_link.click()
            page.wait_for_load_state("networkidle")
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
        page.wait_for_load_state("networkidle")
    else:
        current = select.input_value()
        if not current and pickup_options:
            raise ValueError(
                f"pickup_branch is required for this request. Options: {[option['label'] for option in pickup_options]}"
            )
    return pickup_options


def _browser_hold_submit_result(page: Any, item_ref: str, title: str, pickup_options: list[dict[str, str]]) -> dict[str, Any]:
    text = page.inner_text("body")
    lines = _strip_html_to_lines(text)
    lowered = text.lower()
    success = (
        "hold request" in lowered
        or "go to your list of hold requests" in lowered
        or "your request has been placed" in lowered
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
            if any(word in line.lower() for word in ["request", "hold", "pickup", "available", "ready"])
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
    renew_button = page.locator(
        "input[name*='renew'], input[value*='Renew'], button:has-text('Renew')"
    ).first
    if renew_button.count() == 0:
        raise RuntimeError("Could not locate a renewal action on the OCPL items-out page")
    renew_button.click()
    page.wait_for_load_state("networkidle")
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


def _browser_place_hold(item_ref_or_url: str, pickup_branch: Optional[str] = None) -> dict[str, Any]:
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
    page.wait_for_load_state("networkidle")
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


def _choose_catalog_match(results: list[dict[str, Any]], query_or_item: str) -> Optional[dict[str, Any]]:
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
    return results[0]


def _verify_hold_for_item(item_ref: str) -> dict[str, Any]:
    holds = list_library_holds_browser()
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


def _ocpl_branch_urls() -> list[tuple[str, str]]:
    cached = _get_cache("ocpl_branch_urls")
    if cached is not None:
        return cached

    html = _fetch_text(OCPL_LOCATIONS_URL)
    urls = []
    seen: set[str] = set()
    for path in re.findall(r'href="([^"]*(?:city-libraries|suburban-libraries)/[^"]+)"', html):
        normalized = urljoin(OCPL_BASE_URL, path)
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
            if re.search(r"\b(?:Sun|Mon|Tue|Wed|Thu|Fri|Sat)\b", line)
            or "Closed" in line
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
    with ThreadPoolExecutor(max_workers=8) as executor:
        branches = list(
            executor.map(lambda item: _branch_record_from_page(item[0], item[1]), branch_urls)
        )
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
        if full in seen:
            continue
        seen.add(full)
        urls.append(full)
    return _set_cache("ocpl_event_urls", urls)


def _event_record_from_page(url: str) -> dict[str, Any]:
    html = _fetch_text(url)
    lines = _strip_html_to_lines(html)
    event_id = re.search(r"/event/(\d+)", url).group(1)  # type: ignore[union-attr]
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
        "description": html_lib.unescape(description_match.group(1)).strip() if description_match else "",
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
    with ThreadPoolExecutor(max_workers=8) as executor:
        events = list(executor.map(_event_record_from_page, event_urls))
    return _set_cache("ocpl_events", events)


def _normalize_metric_value(value: str) -> Any:
    if value in {"", "M", "N", "Z", "N/A"}:
        return value
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    return value


def _ocpl_stats() -> list[dict[str, Any]]:
    cached = _get_cache("ocpl_stats")
    if cached is not None:
        return cached

    response = requests.get(
        IMLS_PLS_FY2023_ZIP_URL,
        timeout=max(REQUEST_TIMEOUT_SECS, 60),
        headers={"User-Agent": "Mozilla/5.0 DatacuseMCP"},
    )
    response.raise_for_status()
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    with archive.open("CSV/PLS_FY23_AE_pud23i.csv") as raw_file:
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


def _rest_services_root() -> dict[str, Any]:
    cached = _get_cache("rest_root")
    if cached is not None:
        return cached
    data = _fetch_arcgis_json(ARCGIS_REST_BASE_URL)
    return _set_cache("rest_root", data)


def _list_services_for_folder(folder: Optional[str]) -> list[dict[str, Any]]:
    url = ARCGIS_REST_BASE_URL if folder is None else f"{ARCGIS_REST_BASE_URL}/{folder}"
    data = _fetch_arcgis_json(url)
    services = []
    for service in data.get("services", []):
        name = service.get("name")
        service_type = service.get("type")
        if not name or not service_type:
            continue
        services.append(
            {
                "folder": folder or "root",
                "name": name,
                "type": service_type,
                "url": service.get("url") or _service_url(folder or "root", name, service_type),
            }
        )
    return services


def _list_all_services() -> list[dict[str, Any]]:
    cached = _get_cache("all_services")
    if cached is not None:
        return cached

    root = _rest_services_root()
    folders = root.get("folders", [])
    services = _list_services_for_folder(None)
    for folder in folders:
        services.extend(_list_services_for_folder(folder))
    return _set_cache("all_services", services)


def _get_service_info(folder: str, name: str, service_type: str) -> dict[str, Any]:
    cache_key = f"service_info:{folder}:{name}:{service_type}"
    cached = _get_cache(cache_key)
    if cached is not None:
        return cached
    info = _fetch_arcgis_json(_service_url(folder, name, service_type))
    return _set_cache(cache_key, info)


def _normalize_rest_layer(
    service: dict[str, Any],
    layer: dict[str, Any],
    item_kind: str,
    service_info: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    folder = service["folder"]
    name = service["name"]
    service_type = service["type"]
    layer_id = int(layer["id"])
    dataset_id = _dataset_id(folder, name, service_type, layer_id)
    title = layer.get("name") or name
    service_info = service_info or {}
    dataset_url = f"{_service_url(folder, name, service_type)}/{layer_id}"
    return {
        "dataset_ref": _dataset_ref_from_id(dataset_id),
        "source": "rest",
        "id": dataset_id,
        "title": title,
        "service_name": name,
        "type": item_kind,
        "url": dataset_url,
        "owner": service_info.get("documentInfo", {}).get("Author"),
        "description": layer.get("description") or service_info.get("description") or "",
        "tags": [],
        "keywords": [],
        "categories": [],
        "topic_guess": _topic_guess(title, name),
        "is_public": True,
        "is_queryable": _queryable_from_capabilities(layer),
        "is_downloadable": False,
        "is_view": _is_view_like(title) or _is_view_like(name),
        "is_historical": _is_historical(title) or _is_historical(name),
        "is_duplicate_candidate": _is_duplicate_candidate(title) or _is_duplicate_candidate(name),
        "layer_count": len(service_info.get("layers", [])) + len(service_info.get("tables", [])),
        "spatial_reference": layer.get("extent", {}).get("spatialReference"),
        "extent": _extract_extent(layer.get("extent")),
        "last_modified": None,
        "curated": False,
        "provenance_notes": "Raw ArcGIS REST dataset. It may be a draft, view, historical layer, or uncataloged public service.",
        "service": {
            "service_id": _service_id(folder, name, service_type),
            "folder": folder,
            "name": name,
            "type": service_type,
            "url": _service_url(folder, name, service_type),
        },
        "layer_id": layer_id,
        "item_kind": item_kind,
    }


def _crawl_rest_datasets() -> list[dict[str, Any]]:
    cached = _get_cache("rest_datasets")
    if cached is not None:
        return cached

    datasets: list[dict[str, Any]] = []
    for service in _list_all_services():
        try:
            service_info = _get_service_info(service["folder"], service["name"], service["type"])
        except Exception:
            continue
        for layer in service_info.get("layers", []):
            if layer.get("id") is None:
                continue
            datasets.append(_normalize_rest_layer(service, layer, "layer", service_info))
        for table in service_info.get("tables", []):
            if table.get("id") is None:
                continue
            datasets.append(_normalize_rest_layer(service, table, "table", service_info))
    return _set_cache("rest_datasets", datasets)


def _hub_search_query(
    query: str = "",
    dataset_like: bool = True,
    source_type: Optional[str] = None,
) -> str:
    clauses = [f"group:{_hub_public_group_id()}"]
    if dataset_like:
        quoted = " OR ".join(f'"{item_type}"' for item_type in PUBLIC_DATASET_TYPES)
        clauses.append(f"type:({quoted})")
    if source_type:
        clauses.append(f'type:"{source_type}"')
    if query.strip():
        clauses.append(query.strip())
    return " AND ".join(clauses)


def _hub_items(
    query: str = "",
    dataset_like: bool = True,
    limit: int = 25,
    source_type: Optional[str] = None,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 100))
    data = _sharing_search(_hub_search_query(query, dataset_like, source_type), num=safe_limit)
    return data.get("results", [])


def _hub_count(query: str = "", dataset_like: bool = True) -> int:
    data = _sharing_search(_hub_search_query(query, dataset_like), num=1)
    return int(data.get("total", 0))


def _get_hub_item(item_id: str) -> dict[str, Any]:
    cache_key = f"hub_item:{item_id}"
    cached = _get_cache(cache_key)
    if cached is not None:
        return cached
    item = _fetch_json(f"{HUB_SHARING_BASE_URL}/content/items/{item_id}")
    return _set_cache(cache_key, item)


def _hub_item_page_url(item_id: str) -> str:
    return f"https://www.arcgis.com/home/item.html?id={item_id}"


def _arcgis_url_to_rest_target(url: str) -> dict[str, Any]:
    parsed = urlparse(url)
    lower = parsed.path.lower()
    marker = "/arcgis/rest/services/"
    if marker not in lower:
        raise ValueError("URL does not point to ArcGIS REST services")

    path = parsed.path[lower.index(marker) + len(marker) :].strip("/")
    parts = path.split("/")
    if len(parts) < 2:
        raise ValueError("ArcGIS REST URL is missing service information")

    folder = "root"
    service_name = parts[0]
    service_type = parts[1]
    layer_id: Optional[int] = None

    if service_type.lower() not in {"featureserver", "mapserver", "imageserver"}:
        folder = parts[0]
        if len(parts) < 3:
            raise ValueError("ArcGIS REST URL is missing service type")
        service_name = parts[1]
        service_type = parts[2]
        if len(parts) >= 4 and parts[3].isdigit():
            layer_id = int(parts[3])
    elif len(parts) >= 3 and parts[2].isdigit():
        layer_id = int(parts[2])

    return {
        "folder": folder,
        "name": service_name,
        "type": service_type,
        "service_id": _service_id(folder, service_name, service_type),
        "layer_id": layer_id,
    }


def _normalize_hub_item(item: dict[str, Any]) -> dict[str, Any]:
    item_id = item["id"]
    title = item.get("title") or item_id
    url = item.get("url") or ""
    hub_url = f"{HUB_BASE_URL}/datasets/{item_id}" if item.get("type") in PUBLIC_DATASET_TYPES else ""
    description = item.get("snippet") or item.get("description") or ""
    extent = item.get("extent")
    return {
        "dataset_ref": _hub_ref(item_id),
        "source": "hub",
        "id": item_id,
        "title": title,
        "service_name": item.get("name") or title,
        "type": item.get("type"),
        "url": hub_url or url or _hub_item_page_url(item_id),
        "owner": item.get("owner"),
        "description": description,
        "tags": item.get("tags", []),
        "keywords": item.get("typeKeywords", []),
        "categories": item.get("categories", []),
        "topic_guess": _topic_guess(title, description, item.get("tags", [])),
        "is_public": item.get("access") == "public",
        "is_queryable": item.get("type") in {"Feature Service", "Map Service"} and bool(url),
        "is_downloadable": _downloadable_from_type(item.get("type", "")),
        "is_view": _is_view_like(title),
        "is_historical": _is_historical(title),
        "is_duplicate_candidate": _is_duplicate_candidate(title),
        "layer_count": None,
        "spatial_reference": None,
        "extent": _extract_extent(extent),
        "last_modified": item.get("modified"),
        "curated": True,
        "provenance_notes": "Curated public ArcGIS Hub item from data.syr.gov.",
        "service": {
            "url": url,
        },
    }


def _filtered_datasets(
    datasets: list[dict[str, Any]],
    query: str = "",
    topic: Optional[str] = None,
    source: Optional[str] = None,
) -> list[dict[str, Any]]:
    query_lower = query.strip().lower()
    results = []
    for dataset in datasets:
        if source and dataset["source"] != source:
            continue
        if topic and dataset.get("topic_guess") != topic:
            continue
        if query_lower:
            haystack = " ".join(
                [
                    _clean_text(dataset.get("title")),
                    _clean_text(dataset.get("service_name")),
                    _clean_text(dataset.get("description")),
                    _clean_text(dataset.get("tags")),
                ]
            ).lower()
            if query_lower not in haystack:
                continue
        results.append(dataset)
    return results


def _preferred_sort_key(dataset: dict[str, Any]) -> tuple[Any, ...]:
    return (
        0 if dataset["source"] == "hub" else 1,
        0 if dataset.get("curated") else 1,
        0 if not dataset.get("is_view") else 1,
        0 if not dataset.get("is_duplicate_candidate") else 1,
        0 if not dataset.get("is_historical") else 1,
        dataset.get("title", ""),
    )


def _rest_dataset_lookup(dataset_id: str) -> dict[str, Any]:
    for dataset in _crawl_rest_datasets():
        if dataset["id"] == dataset_id:
            return dataset
    raise ValueError(f"Unknown REST dataset ID: {dataset_id}")


def _rest_dataset_by_title(title: str, limit: int = 5) -> list[dict[str, Any]]:
    needle = title.strip().lower()
    matches = [
        dataset
        for dataset in _crawl_rest_datasets()
        if needle in dataset["title"].lower() or needle in dataset["service_name"].lower()
    ]
    return sorted(matches, key=_preferred_sort_key)[:limit]


def _resolve_hub_item_to_rest(item: dict[str, Any]) -> dict[str, Any]:
    url = item.get("url") or ""
    if not url:
        return {}
    try:
        return _arcgis_url_to_rest_target(url)
    except Exception:
        return {}


def _get_rest_layers_from_service(folder: str, name: str, service_type: str) -> list[dict[str, Any]]:
    info = _get_service_info(folder, name, service_type)
    service = {"folder": folder, "name": name, "type": service_type}
    layers = []
    for layer in info.get("layers", []):
        if layer.get("id") is None:
            continue
        layers.append(_normalize_rest_layer(service, layer, "layer", info))
    for table in info.get("tables", []):
        if table.get("id") is None:
            continue
        layers.append(_normalize_rest_layer(service, table, "table", info))
    return layers


def _dataset_detail(dataset_ref: str) -> dict[str, Any]:
    source, raw_id = _parse_dataset_ref(dataset_ref)
    if source == "rest":
        dataset = dict(_rest_dataset_lookup(raw_id))
        folder, name, service_type, layer_id = _parse_rest_dataset_id(raw_id)
        layer_info = _fetch_arcgis_json(f"{_service_url(folder, name, service_type)}/{layer_id}")
        dataset.update(
            {
                "fields": layer_info.get("fields", []),
                "object_id_field": layer_info.get("objectIdField"),
                "geometry_type": layer_info.get("geometryType"),
                "drawing_info": layer_info.get("drawingInfo"),
                "advanced_query_capabilities": layer_info.get("advancedQueryCapabilities"),
            }
        )
        return dataset
    if source == "ocpl":
        kind, parts = _parse_ocpl_ref(raw_id)
        if kind == "branch":
            slug = parts[0]
            for branch in _ocpl_branches():
                if branch["id"] == slug:
                    return branch
        if kind == "event":
            event_id = parts[0]
            for event in _ocpl_events():
                if event["id"] == event_id:
                    return event
        if kind == "stat":
            library_id = parts[0]
            year = int(parts[1]) if len(parts) > 1 else 2023
            for stat in _ocpl_stats():
                if stat["library_id"] == library_id and stat["year"] == year:
                    return stat
        if kind == "catalog":
            return _get_catalog_item_detail(_ocpl_catalog_ref(parts[0]))
        raise ValueError(f"Unknown OCPL dataset reference: {dataset_ref}")

    item = _get_hub_item(raw_id)
    normalized = _normalize_hub_item(item)
    resolved = _resolve_hub_item_to_rest(item)
    if resolved:
        normalized["linked_rest_service"] = resolved
        try:
            layers = _get_rest_layers_from_service(
                resolved["folder"], resolved["name"], resolved["type"]
            )
            normalized["layer_count"] = len(layers)
            normalized["linked_rest_layers"] = [
                {
                    "dataset_ref": layer["dataset_ref"],
                    "title": layer["title"],
                    "layer_id": layer["layer_id"],
                    "type": layer["type"],
                }
                for layer in layers
            ]
        except Exception:
            pass
    normalized["item_page_url"] = _hub_item_page_url(raw_id)
    return normalized


def _list_layers_for_ref(dataset_ref: str) -> list[dict[str, Any]]:
    source, raw_id = _parse_dataset_ref(dataset_ref)
    if source == "rest":
        folder, name, service_type, layer_id = _parse_rest_dataset_id(raw_id)
        layers = _get_rest_layers_from_service(folder, name, service_type)
        for layer in layers:
            layer["is_default_dataset_layer"] = layer["layer_id"] == layer_id
        return layers
    if source == "ocpl":
        return []

    item = _get_hub_item(raw_id)
    resolved = _resolve_hub_item_to_rest(item)
    if not resolved:
        return []
    layers = _get_rest_layers_from_service(resolved["folder"], resolved["name"], resolved["type"])
    for layer in layers:
        layer["linked_from_hub_item"] = raw_id
    return layers


def _query_rest_dataset(
    dataset_id: str,
    where: str = "1=1",
    out_fields: str = "*",
    limit: int = 100,
    offset: int = 0,
    order_by: Optional[str] = None,
    bbox: Optional[str] = None,
    return_geometry: bool = True,
) -> dict[str, Any]:
    folder, name, service_type, layer_id = _parse_rest_dataset_id(dataset_id)
    params: dict[str, Any] = {
        "where": where,
        "outFields": out_fields,
        "resultRecordCount": max(1, min(limit, 1000)),
        "resultOffset": max(0, offset),
        "returnGeometry": str(bool(return_geometry)).lower(),
    }
    if order_by:
        params["orderByFields"] = order_by
    if bbox:
        params["geometry"] = bbox
        params["geometryType"] = "esriGeometryEnvelope"
        params["inSR"] = 4326
    return _fetch_arcgis_json(f"{_service_url(folder, name, service_type)}/{layer_id}/query", params)


def _normalize_query_target(dataset_ref: str, layer_id: Optional[int]) -> str:
    source, raw_id = _parse_dataset_ref(dataset_ref)
    if source == "rest":
        if layer_id is None:
            return raw_id
        folder, name, service_type, _ = _parse_rest_dataset_id(raw_id)
        return _dataset_id(folder, name, service_type, layer_id)
    if source == "ocpl":
        raise ValueError("OCPL records do not support ArcGIS feature queries")

    item = _get_hub_item(raw_id)
    resolved = _resolve_hub_item_to_rest(item)
    if not resolved:
        raise ValueError("Hub item is not queryable through ArcGIS REST")

    if layer_id is not None:
        return _dataset_id(resolved["folder"], resolved["name"], resolved["type"], layer_id)
    if resolved["layer_id"] is not None:
        return _dataset_id(
            resolved["folder"], resolved["name"], resolved["type"], int(resolved["layer_id"])
        )

    layers = _get_rest_layers_from_service(resolved["folder"], resolved["name"], resolved["type"])
    if not layers:
        raise ValueError("Hub item has no accessible layers")
    first_layer = layers[0]
    return _dataset_id(
        first_layer["service"]["folder"],
        first_layer["service"]["name"],
        first_layer["service"]["type"],
        int(first_layer["layer_id"]),
    )


def _default_product_topics() -> list[str]:
    counts = Counter(dataset["topic_guess"] for dataset in (_crawl_rest_datasets() + _ocpl_records()))
    ordered = [topic for topic, _ in counts.most_common() if topic in PRODUCT_TEMPLATES]
    return ordered or list(PRODUCT_TEMPLATES)


def _normalize_geo_inventory_record(record: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(record)
    normalized["dataset_ref"] = f"geo:source:{record['source_id']}"
    normalized["source"] = "geo_inventory"
    normalized["domain"] = "geography"
    return normalized


def _geographic_sources(
    source_family: Optional[str] = None,
    geography: Optional[str] = None,
    mcp_priority: Optional[str] = None,
    format_access: Optional[str] = None,
    query: str = "",
) -> list[dict[str, Any]]:
    query_lower = query.strip().lower()
    geography_lower = geography.strip().lower() if geography else None
    results: list[dict[str, Any]] = []
    for record in GEOGRAPHIC_SOURCE_INVENTORY:
        if source_family and record.get("source_family") != source_family:
            continue
        if mcp_priority and record.get("mcp_priority") != mcp_priority:
            continue
        if format_access and record.get("format_access") != format_access:
            continue
        if geography_lower and not any(
            geography_lower in value.lower() for value in record.get("geography", [])
        ):
            continue
        haystack = " ".join(
            [
                record.get("title", ""),
                record.get("description", ""),
                record.get("why_relevant", ""),
                record.get("next_access_step", ""),
                record.get("source_family", ""),
                " ".join(record.get("geography", [])),
            ]
        ).lower()
        if query_lower and query_lower not in haystack:
            continue
        results.append(_normalize_geo_inventory_record(record))
    return results


def _geographic_source_detail(source_ref_or_id: str) -> dict[str, Any]:
    source_id = source_ref_or_id.removeprefix("geo:source:")
    for record in GEOGRAPHIC_SOURCE_INVENTORY:
        if record["source_id"] == source_id:
            return _normalize_geo_inventory_record(record)
    raise ValueError(f"Unknown geographic source: {source_ref_or_id}")


def _normalize_supported_geography(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    aliases = {
        "onondaga": "onondaga_county",
        "onondaga_county": "onondaga_county",
        "county": "onondaga_county",
        "syracuse": "syracuse_city",
        "syracuse_city": "syracuse_city",
        "city": "syracuse_city",
    }
    canonical = aliases.get(normalized)
    if not canonical:
        supported = ", ".join(sorted(CENSUS_GEOGRAPHIES))
        raise ValueError(f"Unsupported geography '{value}'. Supported values: {supported}")
    return canonical


def _safe_number(value: Any) -> Optional[float]:
    if value in (None, "", "-", "null"):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return int(numeric) if numeric.is_integer() else numeric


def _socrata_variants(value: str, include_county_suffix: bool = False) -> list[str]:
    base = value.strip()
    if not base:
        return []
    variants = {base, base.upper(), base.title()}
    if include_county_suffix:
        suffixless = re.sub(r"\s+county$", "", base, flags=re.IGNORECASE).strip()
        if suffixless:
            variants.update(
                {
                    suffixless,
                    suffixless.upper(),
                    suffixless.title(),
                    f"{suffixless} County",
                    f"{suffixless.upper()} COUNTY",
                    f"{suffixless.title()} County",
                }
            )
    return sorted(variants)


def _socrata_match_clause(column: str, value: str, include_county_suffix: bool = False) -> str:
    variants = _socrata_variants(value, include_county_suffix=include_county_suffix)
    if not variants:
        raise ValueError("A non-empty filter value is required")
    quoted = []
    for variant in variants:
        safe_variant = variant.replace("'", "''")
        quoted.append(f"{column} = '{safe_variant}'")
    return f"({' OR '.join(quoted)})"


def _query_census_acs_data(
    geography: str,
    year: int,
    variables: list[str],
) -> dict[str, Any]:
    geography_key = _normalize_supported_geography(geography)
    geo = CENSUS_GEOGRAPHIES[geography_key]
    requested = ["NAME"] + [variable for variable in variables if variable != "NAME"]
    url = f"{CENSUS_API_BASE_URL}/{year}/acs/acs5"
    payload = _fetch_json_any(
        url,
        params={
            "get": ",".join(requested),
            "for": geo["for"],
            "in": geo["in"],
        },
    )
    if not isinstance(payload, list) or len(payload) < 2:
        raise RuntimeError("Unexpected Census API response shape")
    headers = payload[0]
    records = [dict(zip(headers, row)) for row in payload[1:]]
    return {
        "source": "census",
        "dataset": "acs5",
        "year": year,
        "geography": geography_key,
        "geography_label": geo["label"],
        "url": url,
        "requested_variables": requested,
        "records": records,
    }


def _health_catalog_search(query: str, limit: int) -> dict[str, Any]:
    return _fetch_json_any(
        HEALTH_DATA_NY_CATALOG_API_URL,
        params={
            "search_context": "health.data.ny.gov",
            "q": query,
            "limit": max(1, min(limit, 100)),
        },
    )


def _health_catalog_detail(dataset_id: str) -> dict[str, Any]:
    payload = _fetch_json_any(
        HEALTH_DATA_NY_CATALOG_API_URL,
        params={"ids": dataset_id},
    )
    results = payload.get("results", [])
    if not results:
        raise ValueError(f"Unknown Health Data NY dataset id: {dataset_id}")
    return results[0]


def _health_domain_metadata_map(entry: dict[str, Any]) -> dict[str, list[str]]:
    values: dict[str, list[str]] = {}
    metadata = entry.get("classification", {}).get("domain_metadata", [])
    for item in metadata:
        key = item.get("key")
        value = item.get("value")
        if not key or value in (None, ""):
            continue
        values.setdefault(str(key), []).append(str(value))
    return values


def _health_dataset_summary(entry: dict[str, Any]) -> dict[str, Any]:
    resource = entry.get("resource", {})
    metadata = _health_domain_metadata_map(entry)
    county_column = (metadata.get("Local-Data_County_Column") or [None])[0]
    municipality_column = (metadata.get("Local-Data_Municipality_Column") or [None])[0]
    return {
        "source": "health_data_ny",
        "dataset_id": resource.get("id"),
        "title": resource.get("name"),
        "description": resource.get("description"),
        "type": resource.get("type"),
        "domain_category": entry.get("classification", {}).get("domain_category"),
        "permalink": entry.get("permalink") or entry.get("link"),
        "api_url": f"{HEALTH_DATA_NY_RESOURCE_BASE_URL}/{resource.get('id')}.json",
        "data_updated_at": resource.get("data_updated_at"),
        "metadata_updated_at": resource.get("metadata_updated_at"),
        "columns_field_name": resource.get("columns_field_name", []),
        "columns_name": resource.get("columns_name", []),
        "county_filter_column": county_column,
        "municipality_filter_column": municipality_column,
        "domain_metadata": metadata,
    }


@mcp.tool()
def list_sources() -> list[dict[str, Any]]:
    """List the Syracuse data sources and current catalog sizes."""
    site_data = _site_data()
    cached_rest_datasets = _get_cache("rest_datasets")
    return [
        {
            "source": "hub",
            "title": "City of Syracuse Open Data Portal",
            "base_url": HUB_BASE_URL,
            "site_item_id": HUB_SITE_ITEM_ID,
            "public_group_id": _hub_public_group_id(),
            "public_item_count": _hub_count(dataset_like=False),
            "public_dataset_like_count": _hub_count(dataset_like=True),
            "notes": "Curated public ArcGIS Hub catalog for data.syr.gov.",
            "site_capabilities": site_data.get("capabilities", []),
        },
        {
            "source": "rest",
            "title": "Syracuse ArcGIS REST Services",
            "base_url": ARCGIS_REST_BASE_URL,
            "service_count": len(_list_all_services()),
            "dataset_count_cached": len(cached_rest_datasets) if cached_rest_datasets else None,
            "notes": "Raw ArcGIS REST inventory. Includes views, duplicates, historical layers, and uncataloged services.",
        },
        {
            "source": "ocpl",
            "title": "Onondaga County Public Libraries",
            "base_url": OCPL_BASE_URL,
            "branch_count": len(_ocpl_branch_urls()),
            "event_count": len(_ocpl_event_urls()),
            "stats_count": len(_ocpl_stats()),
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
        if not ocpl_topic and (source == "ocpl" or ("library" in query.lower() if query else False)):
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
            catalog_query = re.sub(rf"\b{re.escape(token)}\b", " ", catalog_query, flags=re.IGNORECASE)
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
        "dataset_ref": f"geo:source:census-acs-5yr-api",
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
    geography_key = _normalize_supported_geography(geography)
    if geography_key not in BLS_LAUS_GEOGRAPHIES:
        supported = ", ".join(sorted(BLS_LAUS_GEOGRAPHIES))
        raise ValueError(
            f"BLS LAUS support is currently limited to: {supported}. Census tools support Syracuse city as well."
        )
    series_info = BLS_LAUS_GEOGRAPHIES[geography_key]
    start = start_year or max(CURRENT_YEAR - 1, 1990)
    end = end_year or CURRENT_YEAR
    payload = _post_json(
        BLS_PUBLIC_API_URL,
        {
            "seriesid": [series_info["series_id"]],
            "startyear": str(start),
            "endyear": str(end),
        },
    )
    series = ((payload.get("Results") or {}).get("series") or [{}])[0]
    rows = []
    for item in series.get("data", []):
        footnotes = [note.get("text") for note in item.get("footnotes", []) if note.get("text")]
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
    return [_health_dataset_summary(entry) for entry in payload.get("results", [])]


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
            raise ValueError(f"Dataset {dataset_id} does not advertise a municipality filter column")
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
    return {
        "source": "health_data_ny",
        "dataset_ref": f"geo:source:health-data-ny",
        "dataset_id": dataset_id,
        "dataset_title": summary["title"],
        "source_url": url,
        "query_params": params,
        "record_count": len(records) if isinstance(records, list) else None,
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
    """Run a read-only ArcGIS query against a Syracuse dataset."""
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
        "limit": limit,
        "offset": offset,
        "returned_feature_count": len(response.get("features", [])),
        "exceeded_transfer_limit": response.get("exceededTransferLimit", False),
        "data": response,
    }


@mcp.tool()
def sample_records(dataset_ref: str, layer_id: Optional[int] = None, limit: int = 5) -> dict[str, Any]:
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
def open_library_login_browser(timeout_secs: int = OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS) -> dict[str, Any]:
    """Open a persistent OCPL Playwright browser session and wait for manual login."""
    context = _ocpl_browser_context(headless=False)
    page = _ocpl_browser_page(context)
    page.goto(_ocpl_account_url(), wait_until="networkidle", timeout=60000)
    authenticated = _is_ocpl_browser_authenticated(page, page.inner_text("body"))
    if not authenticated:
        authenticated = _browser_wait_for_logged_in(page, max(30, timeout_secs))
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
    return _ocpl_browser_login_status()


@mcp.tool()
def get_library_session_state() -> dict[str, Any]:
    """Return the current OCPL browser-session state for plain-English workflow tools."""
    return _library_session_state()


@mcp.tool()
def close_library_browser_session() -> dict[str, Any]:
    """Close the live OCPL Playwright browser session held by the MCP server."""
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
    return _browser_account_tables(_ocpl_account_url())


@mcp.tool()
def list_library_loans_browser() -> dict[str, Any]:
    """Return the OCPL items-out page using the persistent Playwright browser session."""
    return _browser_account_tables(_ocpl_loans_url())


@mcp.tool()
def list_library_holds_browser() -> dict[str, Any]:
    """Return the OCPL holds page using the persistent Playwright browser session."""
    return _browser_account_tables(_ocpl_holds_url())


@mcp.tool()
def renew_library_items_browser(loan_ids: Optional[str] = None) -> dict[str, Any]:
    """Attempt to renew OCPL items using the persistent Playwright browser session."""
    return _browser_renew_items(loan_ids=loan_ids)


@mcp.tool()
def place_library_hold_browser(
    item_ref_or_url: str,
    pickup_branch: Optional[str] = None,
) -> dict[str, Any]:
    """Attempt to place an OCPL hold using the persistent Playwright browser session."""
    return _browser_place_hold(item_ref_or_url=item_ref_or_url, pickup_branch=pickup_branch)


@mcp.tool()
def manage_library_book(
    query_or_item: str,
    action: str = "search",
    pickup_branch: Optional[str] = None,
    limit: int = 5,
) -> dict[str, Any]:
    """High-level OCPL workflow tool for searching books, checking availability, placing holds, and verifying holds."""
    normalized_action = action.strip().lower().replace("-", "_")
    if normalized_action not in {"search", "availability", "place_hold", "verify_hold"}:
        raise ValueError("action must be one of: search, availability, place_hold, verify_hold")

    if query_or_item.startswith("ocpl:catalog:") or query_or_item.isdigit() or query_or_item.startswith("http"):
        item_ref = _resolve_item_ref_for_browser(query_or_item)[1]
        selected_item = _get_catalog_item_detail(item_ref)
        search_results = [selected_item]
    else:
        search_results = search_library_catalog(query=query_or_item, limit=max(1, min(limit, 10)))
        selected_result = _choose_catalog_match(search_results, query_or_item)
        selected_item = _get_catalog_item_detail(selected_result["item_ref"]) if selected_result else None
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
    target = f"{OCPL_CATALOG_BASE_URL}/patronaccount/default.aspx?ctx=1.1033.0.0.6"
    session, response = _login_to_polaris(target, barcode, pin)
    tables = _extract_account_tables(response.text, response.url)
    lines = _strip_html_to_lines(response.text)
    return {
        "authenticated": True,
        "source": "ocpl_catalog",
        "page_url": response.url,
        "tables": tables,
        "messages": [line for line in lines if "message" in line.lower()][:10],
        "logout_url": f"{OCPL_CATALOG_BASE_URL}/logon.aspx?logoff=1&src=default.aspx&ctx=1.1033.0.0.6",
        "session_cookie_names": sorted(session.cookies.keys()),
    }


@mcp.tool()
def list_library_loans(barcode: str, pin: str) -> dict[str, Any]:
    """Log in to OCPL and return the current items-out page as structured tables."""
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
    target = f"{OCPL_CATALOG_BASE_URL}/patronaccount/itemsout.aspx?ctx=1.1033.0.0.6"
    session, response = _login_to_polaris(target, barcode, pin)
    soup = BeautifulSoup(response.text, "html.parser")
    form = soup.find("form")
    if form is None:
        raise RuntimeError("Could not locate the OCPL renewal form")
    payload = _form_payload(form)
    checkbox_names = []
    requested_ids = {
        value.strip()
        for value in (loan_ids or "").split(",")
        if value.strip()
    }
    for checkbox in form.find_all("input", {"type": "checkbox"}):
        name = checkbox.get("name")
        if not name:
            continue
        if requested_ids and name not in requested_ids and checkbox.get("value") not in requested_ids:
            continue
        payload[name] = checkbox.get("value", "on")
        checkbox_names.append(name)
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
    submit_url = _absolute_polaris_url(form.get("action") or response.url)
    renewed = session.post(submit_url, data=payload, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True)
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
    if item_ref_or_url.startswith("ocpl:catalog:") or item_ref_or_url.isdigit():
        session, item = _catalog_item_with_session(_extract_polaris_item_control_number(item_ref_or_url))
    else:
        session = _new_polaris_session()
        item = _get_catalog_item_detail(item_ref_or_url)
    request_url = item.get("request_url")
    if not request_url:
        raise ValueError("This OCPL catalog item does not expose a request URL")
    first_page = session.get(request_url, timeout=REQUEST_TIMEOUT_SECS, allow_redirects=True)
    first_page.raise_for_status()
    first_text = " ".join(_strip_html_to_lines(first_page.text))
    if "Your session has timed out." in first_text:
        raise ValueError(
            "The OCPL request URL is session-specific and expired. Use an ocpl:catalog item reference instead of a raw request URL."
        )
    if "Please enter your barcode" in first_text:
        login_url = f"{OCPL_CATALOG_BASE_URL}/logon.aspx?src={quote(request_url, safe='')}&ctx=1.1033.0.0.6"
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
        _absolute_polaris_url(submit_form.get("action") or login_response.url),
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
        "success": any("hold request" in line.lower() for line in final_lines)
        or any("go to your list of hold requests" in line.lower() for line in final_lines),
        "messages": [
            line
            for line in final_lines
            if any(word in line.lower() for word in ["request", "hold", "pickup", "available"])
        ][:20],
    }


@mcp.tool()
def list_library_branches(branch_type: Optional[str] = None) -> list[dict[str, Any]]:
    """List official OCPL branches and their basic metadata."""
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
    events = _ocpl_events()
    query_lower = query.strip().lower()
    branch_lower = branch.strip().lower() if branch else None
    audience_lower = audience.strip().lower() if audience else None
    category_lower = category.strip().lower() if category else None
    parsed_from = datetime.strptime(date_from, "%Y-%m-%d").date() if date_from else None
    parsed_to = datetime.strptime(date_to, "%Y-%m-%d").date() if date_to else None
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
        if audience_lower and not any(audience_lower in value.lower() for value in event.get("audience", [])):
            continue
        if category_lower and not any(category_lower in value.lower() for value in event.get("categories", [])):
            continue
        event_date = (
            datetime.strptime(event["date_iso"], "%Y-%m-%d").date()
            if event.get("date_iso")
            else None
        )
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
            "branch_matches": search_datasets(query=title, source="ocpl", topic="libraries", limit=10),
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


def main() -> None:
    transport = os.getenv("MCP_TRANSPORT", "stdio").strip().lower()
    if transport == "http":
        mcp.run(
            transport="http",
            host=DEFAULT_HTTP_HOST,
            port=DEFAULT_HTTP_PORT,
            path=DEFAULT_HTTP_PATH,
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
