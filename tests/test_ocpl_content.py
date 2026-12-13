import io
import zipfile

import pytest
from helpers import FakeResponse, patch_everywhere

from datacuse_mcp_server import server as s


def test_branches_partial_failure(monkeypatch):
    s._cache.clear()
    patch_everywhere(
        monkeypatch,
        "_ocpl_branch_urls",
        lambda: [
            ("https://www.onlib.org/locations/city-libraries/central-library", "central"),
            ("https://www.onlib.org/locations/city-libraries/broken", "city"),
        ],
    )

    def record(url, branch_type):
        if "broken" in url:
            raise RuntimeError("upstream 500")
        return {"id": "central-library", "branch_type": branch_type}

    patch_everywhere(monkeypatch, "_branch_record_from_page", record)
    branches = s._ocpl_branches()
    assert [b["id"] for b in branches] == ["central-library"]


def test_events_partial_failure_and_date_filter_excludes_undated(monkeypatch):
    s._cache.clear()
    patch_everywhere(
        monkeypatch,
        "_ocpl_event_urls",
        lambda: [
            "https://onlib-central.libcal.com/event/1",
            "https://onlib-central.libcal.com/event/2",
        ],
    )
    events = [
        {
            "id": "1",
            "title": "Storytime",
            "description": "",
            "library": "Central",
            "audience": [],
            "categories": [],
            "date_iso": "2026-12-20",
        },
        {
            "id": "2",
            "title": "Undated",
            "description": "",
            "library": "Central",
            "audience": [],
            "categories": [],
            "date_iso": None,
        },
    ]
    patch_everywhere(monkeypatch, "_event_record_from_page", lambda url: events[int(url[-1]) - 1])
    out = s.search_library_events(date_from="2026-12-01", date_to="2026-12-31")
    assert [e["id"] for e in out] == ["1"]


def test_search_events_bad_date():
    with pytest.raises(ValueError):
        s.search_library_events(date_from="12/01/2026")
    with pytest.raises(ValueError):
        s.search_library_events(date_from="2026-12-31", date_to="2026-12-01")


def test_event_record_bad_url():
    with pytest.raises(ValueError):
        s._event_record_from_page("https://onlib-central.libcal.com/nope")


def test_list_branches_rejects_unknown_type(monkeypatch):
    patch_everywhere(monkeypatch, "_ocpl_branches", lambda: [])
    with pytest.raises(ValueError):
        s.list_library_branches(branch_type="bogus")


def _zip_bytes(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_stats_missing_member_is_clean_error(monkeypatch):
    s._cache.clear()
    monkeypatch.setattr(
        s.requests, "request", lambda *a, **k: FakeResponse(content=_zip_bytes({"other.csv": "x"}))
    )
    with pytest.raises(RuntimeError, match="IMLS"):
        s._ocpl_stats()


def test_stats_not_a_zip_is_clean_error(monkeypatch):
    s._cache.clear()
    monkeypatch.setattr(s.requests, "request", lambda *a, **k: FakeResponse(content=b"not a zip"))
    with pytest.raises(RuntimeError, match="IMLS"):
        s._ocpl_stats()


def test_normalize_metric_value_edges():
    assert s._normalize_metric_value(None) is None
    assert s._normalize_metric_value("1,234") == 1234
    assert s._normalize_metric_value("-3") == -3
    assert s._normalize_metric_value("M") == "M"
