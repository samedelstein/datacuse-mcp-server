import pytest
from helpers import FakeResponse, patch_everywhere

from datacuse_mcp_server import server as s


def test_fetch_json_rejects_non_dict_payload(monkeypatch):
    monkeypatch.setattr(s.requests, "request", lambda *a, **k: FakeResponse(json_data=["nope"]))
    with pytest.raises(RuntimeError):
        s._fetch_json("https://example.test/x")


def test_fetch_json_surfaces_arcgis_error(monkeypatch):
    monkeypatch.setattr(
        s.requests,
        "request",
        lambda *a, **k: FakeResponse(json_data={"error": {"code": 400, "message": "bad"}}),
    )
    with pytest.raises(RuntimeError, match="bad"):
        s._fetch_arcgis_json("https://example.test/x")


def test_hub_group_id_malformed_site_data(monkeypatch):
    patch_everywhere(
        monkeypatch, "_site_data", lambda: {"catalogV2": {"scopes": {"item": {"filters": []}}}}
    )
    monkeypatch.setattr(s, "HUB_PUBLIC_GROUP_ID", None)
    # config module may hold its own binding after the split
    patch_everywhere(monkeypatch, "HUB_PUBLIC_GROUP_ID", None)
    with pytest.raises(RuntimeError, match="public group"):
        s._hub_public_group_id()


def test_hub_items_paginates(monkeypatch):
    pages = {
        1: {"results": [{"id": "a"}], "nextStart": 2, "total": 2},
        2: {"results": [{"id": "b"}], "nextStart": -1, "total": 2},
    }
    patch_everywhere(monkeypatch, "_hub_search_query", lambda *a, **k: "q")
    patch_everywhere(monkeypatch, "_sharing_search", lambda q, num=25, start=1: pages[start])
    items = s._hub_items(limit=2)
    assert [i["id"] for i in items] == ["a", "b"]


def test_normalize_rest_layer_tolerates_nulls():
    service = {"folder": "root", "name": "Svc", "type": "FeatureServer"}
    layer = {"id": 0, "name": "L", "extent": None, "capabilities": None}
    out = s._normalize_rest_layer(
        service, layer, "layer", {"documentInfo": None, "layers": None, "tables": None}
    )
    assert out["title"] == "L"
    assert out["layer_count"] == 0


def test_crawl_skips_malformed_layers(monkeypatch):
    s._cache.clear()
    patch_everywhere(
        monkeypatch,
        "_list_all_services",
        lambda: [
            {"folder": "root", "name": "Svc", "type": "FeatureServer"},
            {"folder": "root", "name": "Bad", "type": "FeatureServer"},
        ],
    )

    def info(folder, name, service_type):
        if name == "Bad":
            return {"layers": "not-a-list", "tables": None}
        return {"layers": [{"id": 0, "name": "Ok"}, {"name": "no id"}, "junk"], "tables": []}

    patch_everywhere(monkeypatch, "_get_service_info", info)
    datasets = s._crawl_rest_datasets()
    assert [d["title"] for d in datasets] == ["Ok"]


@pytest.mark.parametrize(
    "bad",
    [
        "root/X/FeatureServer/-1",
        "root/X/FeatureServer/abc",
        "root/X/FeatureServer/1.5",
        "root//FeatureServer/0",
        "root/X/FeatureServer",
    ],
)
def test_parse_rest_dataset_id_rejects_bad_layer(bad):
    with pytest.raises(ValueError):
        s._parse_rest_dataset_id(bad)


@pytest.mark.parametrize(
    "bad", ["hub:item:", "rest:dataset:", "ocpl:", "hub:item:../secret", "hub:item:a/b"]
)
def test_parse_dataset_ref_rejects_empty_or_traversal(bad):
    with pytest.raises(ValueError):
        s._parse_dataset_ref(bad)


def test_dataset_detail_ocpl_missing_parts():
    with pytest.raises(ValueError):
        s._dataset_detail("ocpl:branch")
    with pytest.raises(ValueError):
        s._dataset_detail("ocpl:catalog")


def test_query_features_reports_clamped_limit_offset(monkeypatch):
    patch_everywhere(
        monkeypatch, "_normalize_query_target", lambda ref, layer_id: "root/X/FeatureServer/0"
    )
    patch_everywhere(
        monkeypatch,
        "_query_rest_dataset",
        lambda *a, **k: {"features": [], "exceededTransferLimit": False},
    )
    out = s.query_features("rest:dataset:root/X/FeatureServer/0", limit=99999, offset=-5)
    assert out["limit"] == 1000
    assert out["offset"] == 0


def test_search_datasets_rejects_unknown_source():
    with pytest.raises(ValueError, match="source"):
        s.search_datasets(query="x", source="bogus")


def test_arcgis_url_to_rest_target_rejects_traversal_segments():
    with pytest.raises(ValueError):
        s._arcgis_url_to_rest_target("https://example.test/arcgis/rest/services/../FeatureServer/0")
