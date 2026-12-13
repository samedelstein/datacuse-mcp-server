"""Syracuse ArcGIS Hub + REST adapters and dataset normalization."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Optional
from urllib.parse import quote, urlparse

from .config import (
    ARCGIS_REST_BASE_URL,
    CURRENT_YEAR,
    HUB_BASE_URL,
    HUB_PUBLIC_GROUP_ID,
    HUB_SHARING_BASE_URL,
    HUB_SITE_ITEM_ID,
    PRODUCT_TEMPLATES,
    PUBLIC_DATASET_TYPES,
    TOPIC_RULES,
)
from .http import _clean_text, _fetch_arcgis_json, _fetch_json, _get_cache, _set_cache
from .ocpl_catalog import _get_catalog_item_detail, _ocpl_catalog_ref, _parse_ocpl_ref
from .ocpl_content import _ocpl_branches, _ocpl_events, _ocpl_records, _ocpl_stats


def _sharing_search(query: str, num: int = 25, start: int = 1) -> dict[str, Any]:
    return _fetch_json(
        f"{HUB_SHARING_BASE_URL}/search",
        {"q": query, "num": num, "start": start, "sortField": "title", "sortOrder": "asc"},
    )


def _site_data() -> dict[str, Any]:
    cached = _get_cache("site_data")
    if cached is not None:
        return cached
    data = _fetch_json(
        f"{HUB_SHARING_BASE_URL}/content/items/{quote(HUB_SITE_ITEM_ID, safe='')}/data"
    )
    return _set_cache("site_data", data)


def _hub_public_group_id() -> str:
    if HUB_PUBLIC_GROUP_ID:
        return HUB_PUBLIC_GROUP_ID

    site_data = _site_data()
    node: Any = site_data
    for key in ("catalogV2", "scopes", "item", "filters", 0, "predicates", 0, "group", "any"):
        if isinstance(key, int):
            node = node[key] if isinstance(node, list) and len(node) > key else None
        else:
            node = node.get(key) if isinstance(node, dict) else None
        if node is None:
            break
    group_ids = node if isinstance(node, list) else []
    if not group_ids:
        raise RuntimeError("Could not determine Syracuse Hub public group ID")
    return str(group_ids[0])


def _service_id(folder: str, name: str, service_type: str) -> str:
    return f"{folder}/{name}/{service_type}"


def _dataset_id(folder: str, name: str, service_type: str, layer_id: int) -> str:
    return f"{folder}/{name}/{service_type}/{layer_id}"


def _service_url(folder: str, name: str, service_type: str) -> str:
    if folder == "root":
        return f"{ARCGIS_REST_BASE_URL}/{quote(name, safe='')}/{quote(service_type, safe='')}"
    return (
        f"{ARCGIS_REST_BASE_URL}/{quote(folder, safe='')}"
        f"/{quote(name, safe='')}/{quote(service_type, safe='')}"
    )


def _parse_rest_dataset_id(dataset_id: str) -> tuple[str, str, str, int]:
    parts = dataset_id.split("/")
    if len(parts) != 4:
        raise ValueError("REST dataset IDs must be folder/service/type/layer_id")
    folder, name, service_type, layer_id_raw = parts
    for segment in (folder, name, service_type):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", segment) or segment in {".", ".."}:
            raise ValueError("Invalid REST dataset ID segment")
    if not layer_id_raw.isdigit():
        raise ValueError("REST dataset layer_id must be a non-negative integer")
    return folder, name, service_type, int(layer_id_raw)


def _dataset_ref_from_id(dataset_id: str) -> str:
    return f"rest:dataset:{dataset_id}"


def _hub_ref(item_id: str) -> str:
    return f"hub:item:{item_id}"


def _parse_dataset_ref(dataset_ref: str) -> tuple[str, str]:
    if dataset_ref.startswith("hub:item:"):
        item_id = dataset_ref.removeprefix("hub:item:")
        # ArcGIS item IDs are opaque tokens; never let one become a URL path.
        if not re.fullmatch(r"[A-Za-z0-9_-]+", item_id):
            raise ValueError("Invalid Hub item ID in dataset_ref")
        return "hub", item_id
    if dataset_ref.startswith("rest:dataset:"):
        dataset_id = dataset_ref.removeprefix("rest:dataset:")
        _parse_rest_dataset_id(dataset_id)  # validates segments + layer
        return "rest", dataset_id
    if dataset_ref.startswith("ocpl:"):
        raw = dataset_ref.removeprefix("ocpl:")
        if not raw or ".." in raw.split(":"):
            raise ValueError("Invalid OCPL dataset_ref")
        return "ocpl", raw
    raise ValueError("dataset_ref must start with hub:item:, rest:dataset:, or ocpl:")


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


def _rest_services_root() -> dict[str, Any]:
    cached = _get_cache("rest_root")
    if cached is not None:
        return cached
    data = _fetch_arcgis_json(ARCGIS_REST_BASE_URL)
    return _set_cache("rest_root", data)


def _list_services_for_folder(folder: Optional[str]) -> list[dict[str, Any]]:
    url = (
        ARCGIS_REST_BASE_URL
        if folder is None
        else f"{ARCGIS_REST_BASE_URL}/{quote(folder, safe='')}"
    )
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
        "owner": (service_info.get("documentInfo") or {}).get("Author"),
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
        "layer_count": len(service_info.get("layers") or [])
        + len(service_info.get("tables") or []),
        "spatial_reference": (layer.get("extent") or {}).get("spatialReference"),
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
        for kind, entries in (
            ("layer", service_info.get("layers")),
            ("table", service_info.get("tables")),
        ):
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict) or entry.get("id") is None:
                    continue
                try:
                    datasets.append(_normalize_rest_layer(service, entry, kind, service_info))
                except (KeyError, TypeError, ValueError):
                    continue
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
    search_query = _hub_search_query(query, dataset_like, source_type)
    results: list[dict[str, Any]] = []
    start = 1
    while len(results) < safe_limit:
        data = _sharing_search(search_query, num=safe_limit - len(results), start=start)
        page = data.get("results") or []
        if not isinstance(page, list) or not page:
            break
        results.extend(item for item in page if isinstance(item, dict))
        next_start = data.get("nextStart")
        if not isinstance(next_start, int) or next_start <= start:
            break
        start = next_start
    return results[:safe_limit]


def _hub_count(query: str = "", dataset_like: bool = True) -> int:
    data = _sharing_search(_hub_search_query(query, dataset_like), num=1)
    try:
        return int(data.get("total", 0))
    except (TypeError, ValueError):
        return 0


def _get_hub_item(item_id: str) -> dict[str, Any]:
    cache_key = f"hub_item:{item_id}"
    cached = _get_cache(cache_key)
    if cached is not None:
        return cached
    item = _fetch_json(f"{HUB_SHARING_BASE_URL}/content/items/{quote(item_id, safe='')}")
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

    for segment in (folder, service_name, service_type):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", segment) or segment in {".", ".."}:
            raise ValueError("Invalid ArcGIS REST URL segment")
    return {
        "folder": folder,
        "name": service_name,
        "type": service_type,
        "service_id": _service_id(folder, service_name, service_type),
        "layer_id": layer_id,
    }


def _normalize_hub_item(item: dict[str, Any]) -> dict[str, Any]:
    item_id = item.get("id")
    if not item_id:
        raise ValueError("Hub item is missing its id")
    title = item.get("title") or item_id
    url = item.get("url") or ""
    hub_url = (
        f"{HUB_BASE_URL}/datasets/{item_id}" if item.get("type") in PUBLIC_DATASET_TYPES else ""
    )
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


def _get_rest_layers_from_service(
    folder: str, name: str, service_type: str
) -> list[dict[str, Any]]:
    info = _get_service_info(folder, name, service_type)
    service = {"folder": folder, "name": name, "type": service_type}
    layers = []
    for kind, entries in (("layer", info.get("layers")), ("table", info.get("tables"))):
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("id") is None:
                continue
            try:
                layers.append(_normalize_rest_layer(service, entry, kind, info))
            except (KeyError, TypeError, ValueError):
                continue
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
        if kind in {"branch", "event", "stat", "catalog"} and not parts:
            raise ValueError(f"OCPL reference is missing its identifier: {dataset_ref}")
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
    return _fetch_arcgis_json(
        f"{_service_url(folder, name, service_type)}/{layer_id}/query", params
    )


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
    counts = Counter(
        dataset["topic_guess"] for dataset in (_crawl_rest_datasets() + _ocpl_records())
    )
    ordered = [topic for topic, _ in counts.most_common() if topic in PRODUCT_TEMPLATES]
    return ordered or list(PRODUCT_TEMPLATES)
