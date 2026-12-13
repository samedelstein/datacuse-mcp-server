import pytest
from helpers import patch_everywhere

from datacuse_mcp_server import server as s

# --- Census ---


def test_census_rejects_bad_variable_and_year():
    with pytest.raises(ValueError):
        s.query_census_acs(variables="B01001_001E;DROP")
    with pytest.raises(ValueError):
        s.query_census_acs(year=1800)
    with pytest.raises(ValueError):
        s.query_census_acs(year=2999)


def test_census_malformed_payload(monkeypatch):
    patch_everywhere(monkeypatch, "_fetch_json_any", lambda *a, **k: {"error": "nope"})
    with pytest.raises(RuntimeError):
        s._query_census_acs_data("onondaga_county", 2023, ["B01001_001E"])


def test_census_profile_sentinel_values_become_none(monkeypatch):
    payload = {
        "source": "census",
        "year": 2023,
        "geography": "onondaga_county",
        "geography_label": "Onondaga County, New York",
        "url": "https://example.test",
        "records": [{v: "-666666666" for v in s.CENSUS_PROFILE_VARIABLES.values()}],
    }
    patch_everywhere(monkeypatch, "_query_census_acs_data", lambda **k: payload)
    out = s.get_census_profile()
    assert out["metrics"]["population"] is None
    assert out["metrics"]["poverty_rate"] is None


def test_safe_number_rejects_nan_inf():
    assert s._safe_number("NaN") is None
    assert s._safe_number("inf") is None
    assert s._safe_number("4.5") == 4.5


# --- BLS ---


def test_bls_rejects_bad_year_range():
    with pytest.raises(ValueError):
        s.get_bls_unemployment(start_year=2024, end_year=2020)
    with pytest.raises(ValueError):
        s.get_bls_unemployment(start_year=1800, end_year=1801)


def test_bls_malformed_payload(monkeypatch):
    patch_everywhere(
        monkeypatch,
        "_post_json",
        lambda *a, **k: {"Results": {"series": [{"data": None}]}, "status": "x"},
    )
    out = s.get_bls_unemployment(start_year=2023, end_year=2024)
    assert out["records"] == []

    patch_everywhere(monkeypatch, "_post_json", lambda *a, **k: ["not", "a", "dict"])
    with pytest.raises(RuntimeError):
        s.get_bls_unemployment(start_year=2023, end_year=2024)


def test_bls_footnotes_null(monkeypatch):
    payload = {
        "Results": {
            "series": [
                {
                    "data": [
                        {
                            "year": "2024",
                            "period": "M01",
                            "periodName": "January",
                            "value": "4.1",
                            "latest": "true",
                            "footnotes": None,
                        },
                    ]
                }
            ]
        },
        "status": "REQUEST_SUCCEEDED",
        "message": [],
    }
    patch_everywhere(monkeypatch, "_post_json", lambda *a, **k: payload)
    out = s.get_bls_unemployment(start_year=2024, end_year=2024)
    assert out["records"][0]["value"] == 4.1
    assert out["records"][0]["footnotes"] == []


# --- Health Data NY ---


def test_health_summary_tolerates_nulls():
    out = s._health_dataset_summary({"resource": None, "classification": None})
    assert out["dataset_id"] is None
    assert out["county_filter_column"] is None


def test_socrata_clause_rejects_bad_column():
    with pytest.raises(ValueError):
        s._socrata_match_clause("county; DROP TABLE x", "Onondaga")
    with pytest.raises(ValueError):
        s._socrata_match_clause("county) OR (1=1", "Onondaga")


def test_health_query_non_list_records(monkeypatch):
    detail = {
        "resource": {"id": "abcd-1234", "name": "T"},
        "classification": {"domain_metadata": []},
    }
    patch_everywhere(monkeypatch, "_health_catalog_detail", lambda dataset_id: detail)
    patch_everywhere(
        monkeypatch, "_fetch_json_any", lambda *a, **k: {"error": True, "message": "bad soql"}
    )
    with pytest.raises(RuntimeError):
        s.query_health_data_ny("abcd-1234")


def test_health_search_malformed_payload(monkeypatch):
    patch_everywhere(monkeypatch, "_health_catalog_search", lambda q, limit: {"results": None})
    assert s.search_health_data_ny_datasets(query="x") == []
