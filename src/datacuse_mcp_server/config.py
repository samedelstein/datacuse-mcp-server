"""Configuration: environment, constants, and curated inventories.

All operator-tunable values live here. Credential-tool gating also lives
here so every module can enforce it without circular imports.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Optional

ARCGIS_REST_BASE_URL = os.getenv(
    "SYRACUSE_ARCGIS_BASE_URL",
    "https://services6.arcgis.com/bdPqSfflsdgFRVVM/ArcGIS/rest/services",
)


HUB_BASE_URL = os.getenv("SYRACUSE_HUB_BASE_URL", "https://data.syr.gov")


HUB_SHARING_BASE_URL = os.getenv(
    "SYRACUSE_HUB_SHARING_BASE_URL", "https://www.arcgis.com/sharing/rest"
)


HUB_SITE_ITEM_ID = os.getenv("SYRACUSE_HUB_SITE_ITEM_ID", "86710986bc1842389faaa1c17fe654cf")


HUB_PUBLIC_GROUP_ID = os.getenv("SYRACUSE_HUB_PUBLIC_GROUP_ID")


OCPL_BASE_URL = os.getenv("OCPL_BASE_URL", "https://www.onlib.org")


OCPL_LOCATIONS_URL = os.getenv("OCPL_LOCATIONS_URL", f"{OCPL_BASE_URL}/locations")


OCPL_LIBCAL_BASE_URL = os.getenv("OCPL_LIBCAL_BASE_URL", "https://onlib-central.libcal.com")


OCPL_LIBCAL_HOME_URL = os.getenv("OCPL_LIBCAL_HOME_URL", f"{OCPL_LIBCAL_BASE_URL}/")


OCPL_CATALOG_BASE_URL = os.getenv("OCPL_CATALOG_BASE_URL", "https://catalog.onlib.org/polaris")


OCPL_CATALOG_SEARCH_URL = os.getenv("OCPL_CATALOG_SEARCH_URL", f"{OCPL_CATALOG_BASE_URL}/search/")


OCPL_PLAYWRIGHT_PROFILE_DIR = os.getenv(
    "OCPL_PLAYWRIGHT_PROFILE_DIR",
    os.path.join(os.getcwd(), "data", "ocpl_playwright_profile"),
)


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    return max(minimum, min(value, maximum))


OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS = _env_int("OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS", 180, 30, 600)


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


REQUEST_TIMEOUT_SECS = _env_int("DATACUSE_REQUEST_TIMEOUT_SECS", 30, 1, 120)


DATASET_CACHE_TTL_SECS = _env_int("DATASET_CACHE_TTL_SECS", 3600, 0, 86400)


MAX_RESPONSE_BYTES = _env_int(
    "DATACUSE_MAX_RESPONSE_BYTES", 25 * 1024 * 1024, 1024, 200 * 1024 * 1024
)


MAX_CACHE_ENTRIES = 512


DEFAULT_HTTP_HOST = os.getenv("MCP_HTTP_HOST", "127.0.0.1")


DEFAULT_HTTP_PORT = _env_int("MCP_HTTP_PORT", 2091, 1, 65535)


DEFAULT_HTTP_PATH = os.getenv("MCP_HTTP_PATH", "/mcp")


_RUNTIME_TRANSPORT: Optional[str] = None


def _transport_mode() -> str:
    if _RUNTIME_TRANSPORT:
        return _RUNTIME_TRANSPORT
    return os.getenv("MCP_TRANSPORT", "stdio").strip().lower()


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes"}


def _require_credential_tool(tool_name: str) -> None:
    """Barcode/PIN and authenticated-browser tools are stdio-only by default.

    Over HTTP anyone who can reach the endpoint could otherwise spend the
    patron's credentials/session. Opt in explicitly (behind real auth) with
    DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP=1.
    """
    if _transport_mode() == "http" and not _env_flag("DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP"):
        raise PermissionError(
            f"{tool_name} is stdio-only by default and is disabled over HTTP. "
            "Run the server over stdio, or set DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP=1 "
            "behind authentication you control."
        )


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
