"""Tool-list snapshot: names and signatures must survive refactors.

38 tools exist in code. (The task brief said 35; the README lists 33 and
omits the five barcode/PIN tools. Code is the source of truth.)
"""

import inspect

from datacuse_mcp_server import server as s

EXPECTED_TOOLS = {
    "list_sources": [],
    "search_datasets": ["query", "source", "topic", "curated_only", "include_rest_only", "limit"],
    "list_geographic_sources": ["source_family", "geography", "mcp_priority", "format_access"],
    "search_geographic_sources": [
        "query",
        "source_family",
        "geography",
        "mcp_priority",
        "format_access",
        "limit",
    ],
    "get_geographic_source": ["source_ref_or_id"],
    "query_census_acs": ["geography", "year", "variables"],
    "get_census_profile": ["geography", "year"],
    "get_bls_unemployment": ["geography", "start_year", "end_year"],
    "search_health_data_ny_datasets": ["query", "geography", "limit"],
    "query_health_data_ny": [
        "dataset_id",
        "county",
        "municipality",
        "select",
        "where",
        "order",
        "limit",
    ],
    "get_dataset": ["dataset_ref"],
    "list_layers": ["dataset_ref"],
    "query_features": [
        "dataset_ref",
        "layer_id",
        "where",
        "out_fields",
        "limit",
        "offset",
        "order_by",
        "bbox",
        "return_geometry",
    ],
    "sample_records": ["dataset_ref", "layer_id", "limit"],
    "search_library_catalog": ["query", "field", "format", "branch", "limit"],
    "get_library_item": ["item_ref_or_url"],
    "list_library_item_availability": ["item_ref_or_url"],
    "open_library_login_browser": ["timeout_secs"],
    "check_library_login_status": [],
    "get_library_session_state": [],
    "close_library_browser_session": [],
    "get_library_account_browser": [],
    "list_library_loans_browser": [],
    "list_library_holds_browser": [],
    "renew_library_items_browser": ["loan_ids"],
    "place_library_hold_browser": ["item_ref_or_url", "pickup_branch"],
    "manage_library_book": ["query_or_item", "action", "pickup_branch", "limit"],
    "get_library_account": ["barcode", "pin"],
    "list_library_loans": ["barcode", "pin"],
    "list_library_holds": ["barcode", "pin"],
    "renew_library_items": ["barcode", "pin", "loan_ids"],
    "place_library_hold": ["item_ref_or_url", "barcode", "pin", "pickup_branch"],
    "list_library_branches": ["branch_type"],
    "search_library_events": [
        "query",
        "branch",
        "audience",
        "category",
        "date_from",
        "date_to",
        "limit",
    ],
    "get_library_stats": ["library", "year", "metric"],
    "compare_library_sources": ["entity_ref_or_query"],
    "compare_sources": ["query_or_dataset_ref"],
    "suggest_products": ["topic", "audience", "limit"],
}


def test_exactly_38_tools_with_expected_signatures():
    assert len(EXPECTED_TOOLS) == 38
    for name, params in EXPECTED_TOOLS.items():
        func = getattr(s, name)
        assert list(inspect.signature(func).parameters) == params, name


def test_registered_tool_names_match_snapshot():
    mcp = s.mcp
    registered = getattr(mcp, "_tools", None)
    if isinstance(registered, dict):  # fastmcp-absent stub
        assert sorted(registered) == sorted(EXPECTED_TOOLS)
    else:  # real FastMCP
        import asyncio

        tools = asyncio.run(mcp.list_tools())
        assert sorted(t.name for t in tools) == sorted(EXPECTED_TOOLS)
