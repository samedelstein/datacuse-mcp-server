# Datacuse MCP Server

`datacuse-mcp-server` is a remote-capable MCP server for Syracuse, Onondaga County, and related public data.

It combines:
- Syracuse ArcGIS Hub discovery from `data.syr.gov`
- raw Syracuse ArcGIS REST services
- Onondaga County Public Libraries branch, event, stats, and Polaris catalog access
- curated Onondaga County, New York State, and federal data sources
- live Census, BLS, and Health Data NY adapters

## What This Is

This project is an MCP server you can connect to ChatGPT in Developer Mode or any other MCP client.

It is designed to help with:
- finding Syracuse-area public datasets
- inspecting ArcGIS layers and querying records
- exploring OCPL branches, events, and catalog records
- placing OCPL holds through a live browser-assisted session
- pulling a few high-value official state and federal indicators for Syracuse and Onondaga County

## What This Is Not

This project is not:
- a general-purpose city data warehouse
- an official City of Syracuse or OCPL product
- a background ETL pipeline
- a secure multi-user hosted service out of the box
- a complete patron-account automation platform

Important limitations:
- OCPL authenticated actions depend on a live Playwright browser session
- some sources are scraped from public pages and may drift if upstream markup changes
- this repo does not include tests yet
- this repo should not be exposed publicly without adding authentication and access controls

## Repo Layout

- [`src/datacuse_mcp_server/server.py`](/C:/Users/samie/syracuse_data/src/datacuse_mcp_server/server.py)
  Single-file MCP server implementation, including adapters, normalization, and tools.
- [`pyproject.toml`](/C:/Users/samie/syracuse_data/pyproject.toml)
  Package metadata, dependencies, and CLI entrypoint.
- [`README.md`](/C:/Users/samie/syracuse_data/README.md)
  Setup, usage, scope, and connector instructions.
- [`LICENSE`](/C:/Users/samie/syracuse_data/LICENSE)
  MIT license.
- [`data/`](/C:/Users/samie/syracuse_data/data)
  Local runtime artifacts only.
  This is ignored by git and should not be committed.

## Main Capabilities

### Syracuse open data

- search Hub and REST-backed Syracuse datasets
- inspect dataset metadata
- list ArcGIS layers and tables
- query features from public ArcGIS services
- compare Hub and REST representations
- generate product ideas from real available datasets

### OCPL library data

- search the Polaris catalog
- inspect item detail and branch-level availability
- list branches and LibCal events
- pull annual library stats
- log into OCPL through a live Playwright browser session
- place and verify holds with the browser-backed workflow

### County, state, and federal data

- list curated geographic data sources relevant to Syracuse and Onondaga County
- query Census ACS
- fetch BLS unemployment series
- search and query Health Data NY datasets

## Main Tools

### Core data tools

- `list_sources()`
- `search_datasets(...)`
- `get_dataset(...)`
- `list_layers(...)`
- `query_features(...)`
- `sample_records(...)`
- `compare_sources(...)`
- `suggest_products(...)`

### OCPL catalog and account tools

- `search_library_catalog(...)`
- `get_library_item(...)`
- `list_library_item_availability(...)`
- `open_library_login_browser(...)`
- `check_library_login_status()`
- `get_library_session_state()`
- `close_library_browser_session()`
- `get_library_account_browser()`
- `list_library_loans_browser()`
- `list_library_holds_browser()`
- `renew_library_items_browser(...)`
- `place_library_hold_browser(...)`
- `manage_library_book(...)`

### OCPL non-account tools

- `list_library_branches(...)`
- `search_library_events(...)`
- `get_library_stats(...)`
- `compare_library_sources(...)`

### Geographic source and official API tools

- `list_geographic_sources(...)`
- `search_geographic_sources(...)`
- `get_geographic_source(...)`
- `query_census_acs(...)`
- `get_census_profile(...)`
- `get_bls_unemployment(...)`
- `search_health_data_ny_datasets(...)`
- `query_health_data_ny(...)`

## Install

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -e .
python -m playwright install chromium
```

## Run Locally

### StdIO mode

```powershell
datacuse-mcp
```

### HTTP mode

```powershell
$env:MCP_TRANSPORT = "http"
$env:MCP_HTTP_HOST = "127.0.0.1"
$env:MCP_HTTP_PORT = "2091"
$env:MCP_HTTP_PATH = "/mcp"

datacuse-mcp
```

Your local MCP endpoint will be:

```text
http://127.0.0.1:2091/mcp
```

## Connect to ChatGPT

ChatGPT Developer Mode expects a remote MCP server using SSE or streaming HTTP, so for local development you usually need a tunnel.

Typical local flow:

1. Start the MCP server in HTTP mode.
2. Start a tunnel such as:

```powershell
ngrok http 2091
```

3. In ChatGPT:
   - enable Developer Mode
   - create an app for your remote MCP endpoint
   - use the public URL with `/mcp`, for example:

```text
https://your-subdomain.ngrok-free.app/mcp
```

If you change tools or descriptions, refresh or reconnect the app in ChatGPT so it reloads the tool manifest.

## OCPL Browser Login

Authenticated OCPL actions use a live Playwright browser session kept open inside the MCP server.

Use this sequence:

1. `open_library_login_browser()`
2. complete the OCPL login in the opened browser window
3. keep that server-side browser session open while using browser-backed account tools
4. use:
   - `get_library_session_state()`
   - `place_library_hold_browser(...)`
   - `list_library_holds_browser()`
   - `list_library_loans_browser()`
   - `renew_library_items_browser(...)`
5. call `close_library_browser_session()` when you are done

The Playwright profile is stored under `OCPL_PLAYWRIGHT_PROFILE_DIR`, but authenticated library actions rely on the live in-memory browser session, not just the on-disk profile.

## Plain-English Prompting

For the best ChatGPT results, be explicit about the app and the intent.

Good examples:

```text
Use the Syracuse Data connector to find 5 recent baseball books in the OCPL catalog and show their availability.
```

```text
Use the Syracuse Data connector to place a hold on "Scholastic year in sports 2024" for pickup at Petit Branch Library. If login is required, tell me to open the OCPL browser login first, then verify the hold appears.
```

```text
Use Syracuse Data to search Syracuse housing datasets and compare the Hub and REST versions.
```

For simpler library workflows, prefer `manage_library_book(...)`.

## Configuration

### Syracuse and OCPL

- `SYRACUSE_ARCGIS_BASE_URL`
- `SYRACUSE_HUB_BASE_URL`
- `SYRACUSE_HUB_SHARING_BASE_URL`
- `SYRACUSE_HUB_SITE_ITEM_ID`
- `SYRACUSE_HUB_PUBLIC_GROUP_ID`
- `OCPL_BASE_URL`
- `OCPL_LOCATIONS_URL`
- `OCPL_LIBCAL_BASE_URL`
- `OCPL_LIBCAL_HOME_URL`
- `OCPL_CATALOG_BASE_URL`
- `OCPL_CATALOG_SEARCH_URL`
- `OCPL_PLAYWRIGHT_PROFILE_DIR`
- `OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS`

### External official APIs

- `IMLS_PLS_FY2023_ZIP_URL`
- `CENSUS_API_BASE_URL`
- `BLS_PUBLIC_API_URL`
- `HEALTH_DATA_NY_CATALOG_API_URL`
- `HEALTH_DATA_NY_RESOURCE_BASE_URL`

### MCP transport

- `DATASET_CACHE_TTL_SECS`
- `MCP_TRANSPORT`
- `MCP_HTTP_HOST`
- `MCP_HTTP_PORT`
- `MCP_HTTP_PATH`

## Security Notes

- Do not commit `.venv/` or `data/`
- Do not commit the Playwright OCPL browser profile
- Do not expose this server publicly without authentication if you keep browser-backed library tools enabled
- If library credentials were ever pasted into chat, rotate the PIN
- If you want to clear local OCPL session state, delete the local Playwright profile and reopen the browser login flow

## GitHub Prep

Before pushing this repo:

1. Verify `data/` is ignored
2. Verify `.venv/` is ignored
3. Verify no local secrets or session artifacts are staged
4. Initialize a fresh git repo in this folder if you want this project independent from any parent repo

## License

MIT
