# Datacuse MCP Server

`datacuse-mcp-server` is an MCP server for Syracuse, Onondaga County, and related public data. It exposes 38 tools to any MCP client (ChatGPT Developer Mode, Claude, or others):

- Syracuse ArcGIS Hub discovery from `data.syr.gov` plus raw ArcGIS REST services
- Onondaga County Public Libraries (OCPL) branches, LibCal events, IMLS annual stats, and Polaris catalog search/detail/availability
- OCPL patron-account actions (holds, renewals, loans) via a live Playwright browser session or barcode/PIN login
- curated Onondaga County, New York State, and federal data sources
- live Census ACS, BLS LAUS, and Health Data NY adapters

## What This Is Not

- not a general-purpose city data warehouse or background ETL pipeline
- not an official City of Syracuse or OCPL product
- not a secure multi-user hosted service out of the box (see Security)
- not a complete patron-account automation platform

Limitations:

- OCPL authenticated actions depend on a live Playwright browser session or a barcode/PIN login against Polaris HTML; both can drift if upstream markup changes
- some sources are scraped from public pages (branches, events, catalog) rather than formal APIs
- tests mock all upstream HTTP and the browser; live adapters are smoke-tested manually, not in CI
- the in-process cache is per-server-process, which is fine for stdio and single-instance HTTP

## Install

Requires Python 3.11+.

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python -m playwright install chromium   # only needed for browser-backed library tools
```

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -e .
python -m playwright install chromium
```

## Run

### Stdio (default)

```bash
datacuse-mcp
```

Stdio is the recommended mode for local MCP clients, and the only mode where the credential/browser account tools work by default.

### HTTP (localhost by default)

```bash
MCP_TRANSPORT=http MCP_HTTP_HOST=127.0.0.1 MCP_HTTP_PORT=2091 MCP_HTTP_PATH=/mcp datacuse-mcp
# endpoint: http://127.0.0.1:2091/mcp
```

HTTP mode security defaults:

- binds `127.0.0.1` unless you set `MCP_HTTP_HOST`; binding a non-loopback host is refused unless `MCP_HTTP_AUTH_TOKEN` is set or you explicitly set `DATACUSE_ALLOW_UNAUTHENTICATED_HTTP=1` (for example behind a reverse proxy that provides auth)
- set `MCP_HTTP_AUTH_TOKEN=<secret>` before starting to require `Authorization: Bearer <secret>` from clients
- barcode/PIN tools and authenticated-browser tools are **disabled over HTTP by default**, even on localhost — a tunnel (ngrok etc.) makes a localhost server public. Set `DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP=1` to opt in, only behind authentication you control

### Connect to ChatGPT

ChatGPT Developer Mode expects a remote MCP server over streaming HTTP, so local development usually needs a tunnel:

1. Start the server in HTTP mode, ideally with `MCP_HTTP_AUTH_TOKEN` set.
2. Start a tunnel such as `ngrok http 2091`.
3. In ChatGPT, enable Developer Mode and create an app for `https://your-subdomain.ngrok-free.app/mcp`.

If you change tools or descriptions, refresh/reconnect the app so it reloads the tool manifest. Note the credential-tool gating above: holds over a tunnel require the explicit opt-in.

## Tools (38)

### Syracuse open data

- `list_sources()`
- `search_datasets(...)`
- `get_dataset(...)`
- `list_layers(...)`
- `query_features(...)` — `where`/`order_by` pass through to ArcGIS by design (read-only public data); `bbox`/`out_fields` are shape-validated
- `sample_records(...)`
- `compare_sources(...)`
- `suggest_products(...)`

### OCPL catalog and browser account tools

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
- `manage_library_book(...)` — high-level search/availability/hold/verify workflow; prefer this for plain-English requests

### OCPL barcode/PIN account tools (stdio-only by default)

- `get_library_account(barcode, pin)`
- `list_library_loans(barcode, pin)`
- `list_library_holds(barcode, pin)`
- `renew_library_items(barcode, pin, ...)`
- `place_library_hold(item, barcode, pin, ...)`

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
- `query_health_data_ny(...)` — `select`/`where`/`order` pass through to Socrata (SoQL) by design (read-only public data); county/municipality filters are escaped and column names validated

## OCPL Browser Login

Authenticated browser actions use a live Playwright session kept open inside the MCP server:

1. `open_library_login_browser()`
2. complete the OCPL login in the opened browser window
3. use `get_library_session_state()`, `place_library_hold_browser(...)`, `list_library_holds_browser()`, `list_library_loans_browser()`, `renew_library_items_browser(...)`
4. `close_library_browser_session()` when done

The Playwright profile is stored under `OCPL_PLAYWRIGHT_PROFILE_DIR` (default `data/ocpl_playwright_profile` relative to the working directory), but authenticated actions rely on the live in-memory session, not just the on-disk profile. Treat that profile directory as a credential: it is git-ignored and must not be committed or shared.

## Plain-English Prompting

Be explicit about the app and the intent:

```text
Use the Syracuse Data connector to find 5 recent baseball books in the OCPL catalog and show their availability.
```

```text
Use the Syracuse Data connector to place a hold on "Scholastic year in sports 2024" for pickup at Petit Branch Library. If login is required, tell me to open the OCPL browser login first, then verify the hold appears.
```

## Configuration

All configuration is via environment variables, read at startup.

### Transport and security

- `MCP_TRANSPORT` — `stdio` (default) or `http`
- `MCP_HTTP_HOST` (default `127.0.0.1`), `MCP_HTTP_PORT` (default `2091`), `MCP_HTTP_PATH` (default `/mcp`)
- `MCP_HTTP_AUTH_TOKEN` — optional bearer token required from HTTP clients
- `DATACUSE_ALLOW_CREDENTIAL_TOOLS_HTTP=1` — opt in to credential/browser tools over HTTP
- `DATACUSE_ALLOW_UNAUTHENTICATED_HTTP=1` — allow non-loopback HTTP bind without a token
- `DATACUSE_REQUEST_TIMEOUT_SECS` (default 30), `DATACUSE_MAX_RESPONSE_BYTES` (default 25 MiB), `DATASET_CACHE_TTL_SECS` (default 3600)

### Syracuse and OCPL endpoints

- `SYRACUSE_ARCGIS_BASE_URL`, `SYRACUSE_HUB_BASE_URL`, `SYRACUSE_HUB_SHARING_BASE_URL`, `SYRACUSE_HUB_SITE_ITEM_ID`, `SYRACUSE_HUB_PUBLIC_GROUP_ID`
- `OCPL_BASE_URL`, `OCPL_LOCATIONS_URL`, `OCPL_LIBCAL_BASE_URL`, `OCPL_LIBCAL_HOME_URL`
- `OCPL_CATALOG_BASE_URL`, `OCPL_CATALOG_SEARCH_URL`
- `OCPL_PLAYWRIGHT_PROFILE_DIR`, `OCPL_PLAYWRIGHT_LOGIN_TIMEOUT_SECS`

### External official APIs

- `IMLS_PLS_FY2023_ZIP_URL`
- `CENSUS_API_BASE_URL`
- `BLS_PUBLIC_API_URL`
- `HEALTH_DATA_NY_CATALOG_API_URL`, `HEALTH_DATA_NY_RESOURCE_BASE_URL`

## Repo Layout

- [`src/datacuse_mcp_server/config.py`](src/datacuse_mcp_server/config.py) — environment, constants, curated inventories, credential-tool gating
- [`src/datacuse_mcp_server/http.py`](src/datacuse_mcp_server/http.py) — bounded cache, retries for idempotent reads, response size caps, redirect guard
- [`src/datacuse_mcp_server/arcgis.py`](src/datacuse_mcp_server/arcgis.py) — Syracuse Hub + REST adapters
- [`src/datacuse_mcp_server/ocpl_catalog.py`](src/datacuse_mcp_server/ocpl_catalog.py) — Polaris search/detail/availability/login; scraped URLs are host-checked before fetching or posting credentials
- [`src/datacuse_mcp_server/ocpl_browser.py`](src/datacuse_mcp_server/ocpl_browser.py) — Playwright session, holds, renewals (Playwright imported lazily)
- [`src/datacuse_mcp_server/ocpl_content.py`](src/datacuse_mcp_server/ocpl_content.py) — branches, events, IMLS stats
- [`src/datacuse_mcp_server/geo.py`](src/datacuse_mcp_server/geo.py) — geographic inventory, Census, Health Data NY helpers
- [`src/datacuse_mcp_server/tools.py`](src/datacuse_mcp_server/tools.py) — the 38 MCP tool definitions
- [`src/datacuse_mcp_server/server.py`](src/datacuse_mcp_server/server.py) — entry point; re-exports module names for backwards compatibility
- [`tests/`](tests/) — mocked adapter/security/gating tests plus a tool name/signature snapshot; no network or credentials needed
- `data/` (created at runtime, git-ignored) — local runtime artifacts including the Playwright profile

## Development

```bash
pip install -e ".[dev]"
python -m pytest -q
ruff check src tests
ruff format --check src tests
```

CI runs lint, format check, and the test suite on Python 3.11–3.13.

## Security Notes

- Do not commit `.venv/`, `data/`, or the Playwright OCPL browser profile.
- Do not expose this server publicly without authentication; see the HTTP defaults above.
- Barcode/PIN values passed as tool arguments transit your MCP client and chat history. Prefer the browser-login flow, and rotate the PIN if it was ever pasted into a chat you do not control.
- To clear local OCPL session state, close the browser session and delete the local Playwright profile.

## License

MIT
