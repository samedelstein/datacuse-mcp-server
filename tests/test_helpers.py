import pytest

from datacuse_mcp_server import server as s


def test_clean_text_collapses_whitespace():
    assert s._clean_text("  a\n  b ") == "a b"
    assert s._clean_text([" a ", "", "b"]) == "a b"
    assert s._clean_text(None) == ""


def test_parse_dataset_ref():
    assert s._parse_dataset_ref("hub:item:abc") == ("hub", "abc")
    assert s._parse_dataset_ref("rest:dataset:root/X/FeatureServer/0")[0] == "rest"
    with pytest.raises(ValueError):
        s._parse_dataset_ref("nope")


def test_rest_dataset_id_rejects_traversal():
    assert s._parse_rest_dataset_id("root/X/FeatureServer/2") == ("root", "X", "FeatureServer", 2)
    with pytest.raises(ValueError):
        s._parse_rest_dataset_id("../X/FeatureServer/0")


def test_socrata_clause_escapes_quotes():
    clause = s._socrata_match_clause("county", "O'Brien")
    assert "O''Brien" in clause


def test_pickup_branch_empty_never_matches():
    assert s._match_pickup_branch("Central Library", "") is False
    assert s._match_pickup_branch("Central Library", "central") is True


def test_catalog_url_host_validation():
    with pytest.raises(ValueError):
        s._get_catalog_item_detail("https://169.254.169.254/latest/meta-data/")


def test_health_dataset_id_validation():
    with pytest.raises(ValueError):
        s.query_health_data_ny("../../etc/passwd")


def test_normalize_metric_value():
    assert s._normalize_metric_value("42") == 42
    assert s._normalize_metric_value("4.5") == 4.5
    assert s._normalize_metric_value("N/A") == "N/A"
