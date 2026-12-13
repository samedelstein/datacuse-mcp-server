"""County/state/federal adapters: Census ACS, BLS helpers, Health Data NY."""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Optional

from .config import (
    CENSUS_API_BASE_URL,
    CENSUS_GEOGRAPHIES,
    GEOGRAPHIC_SOURCE_INVENTORY,
    HEALTH_DATA_NY_CATALOG_API_URL,
    HEALTH_DATA_NY_RESOURCE_BASE_URL,
)
from .http import _fetch_json_any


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


_CENSUS_SENTINEL_FLOOR = -222222222


def _safe_number(value: Any) -> Optional[float]:
    if value in (None, "", "-", "null"):
        return None
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric) or numeric <= _CENSUS_SENTINEL_FLOOR:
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
    # Column names come from upstream catalog metadata; they are interpolated
    # into SoQL, so only plain identifiers are acceptable.
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", column or ""):
        raise ValueError(f"Invalid Socrata column name: {column!r}")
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
    if not isinstance(year, int) or not (2009 <= year <= datetime.now().year):
        raise ValueError(f"ACS 5-year year must be between 2009 and {datetime.now().year}")
    for variable in variables:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", variable or ""):
            raise ValueError(f"Invalid Census variable: {variable!r}")
    if len(variables) > 49:
        raise ValueError("Census API accepts at most 50 variables per request")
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
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[0], list):
        raise RuntimeError("Unexpected Census API response shape")
    headers = payload[0]
    records = [dict(zip(headers, row)) for row in payload[1:] if isinstance(row, list)]
    if not records:
        raise RuntimeError("Census API returned no records for that geography/year")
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
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise ValueError(f"Unknown Health Data NY dataset id: {dataset_id}")
    return results[0]


def _health_domain_metadata_map(entry: dict[str, Any]) -> dict[str, list[str]]:
    values: dict[str, list[str]] = {}
    metadata = (entry.get("classification") or {}).get("domain_metadata") or []
    for item in metadata:
        key = item.get("key")
        value = item.get("value")
        if not key or value in (None, ""):
            continue
        values.setdefault(str(key), []).append(str(value))
    return values


def _health_dataset_summary(entry: dict[str, Any]) -> dict[str, Any]:
    resource = entry.get("resource") or {}
    metadata = _health_domain_metadata_map(entry)
    county_column = (metadata.get("Local-Data_County_Column") or [None])[0]
    municipality_column = (metadata.get("Local-Data_Municipality_Column") or [None])[0]
    return {
        "source": "health_data_ny",
        "dataset_id": resource.get("id"),
        "title": resource.get("name"),
        "description": resource.get("description"),
        "type": resource.get("type"),
        "domain_category": (entry.get("classification") or {}).get("domain_category"),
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
