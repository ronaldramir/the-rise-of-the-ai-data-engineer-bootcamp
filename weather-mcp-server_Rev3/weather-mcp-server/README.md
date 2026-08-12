# Weather-Prediction MCP Server + Agent

Homework: Build Your Own Weather-Prediction MCP Server + Agent, based on Day 3's
`databricks-lakebase-app-day-3` (Agent Bricks + Alpaca Markets paper-trading MCP
server) pattern - reused here as a reference pattern for weather instead of trading.

## Architecture

```
 Databricks Agent Bricks agent
           │  (MCP tool calls: get_current_weather / get_forecast / get_travel_recommendation)
           ▼
 mcp_server/weather_mcp_server.py   (FastMCP, streamable-HTTP, deployed as a Databricks App)
           │
           ├──► weather_broker.py ──► Open-Meteo API (geocoding + forecast, keyless)
           │
           └──► query_log.py ──► lakebase.py ──► Lakebase Postgres: weather_queries table
                                                   (best-effort logging, lays groundwork
                                                    for a future dashboard - not built yet)
```

- `mcp_server/weather_mcp_server.py` - the MCP server, exposes 3 tools via `@mcp.tool`, streamable-HTTP transport.
- `mcp_server/weather_broker.py` - adapter module; all HTTP calls to Open-Meteo and the umbrella/jacket recommendation logic live here. No raw `requests` calls happen inside the MCP tool functions.
- `mcp_server/lakebase.py` - generic Lakebase (Databricks-managed Postgres) connection helper, same pattern as the Day 3 reference.
- `mcp_server/query_log.py` - best-effort logging of every tool call (success or error) into the `weather_queries` table; a logging failure never breaks a tool's actual response.
- `local_agent/fallback_agent.py` - **optional/secondary** - a small script using Claude's MCP connector to talk directly to the deployed MCP server, only needed as a backup if Agent Bricks/MCP registration hits friction in the workspace.

**Note on dependency files:** there is exactly one file named `requirements.txt` in this repo - `mcp_server/requirements.txt` - referenced by `mcp_server/app.yaml`, and it is the only one used at deploy time. The optional `local_agent/fallback_agent.py` script (see step 10 below) has its own separate `local_agent/requirements-fallback.txt` (just `anthropic`), deliberately named differently so it can't be mistaken for a second deployment requirements file.

## Tools

| Tool | Signature | Purpose |
|---|---|---|
| Current conditions | `get_current_weather(location: str) -> dict` | Temperature, feels-like, conditions, humidity, wind for a location. |
| Forecast | `get_forecast(location: str, days: int = 5) -> dict` | Multi-day temp high/low, precipitation chance, wind, conditions (1-16 days). |
| Prediction/recommendation | `get_travel_recommendation(location: str, date: str) -> dict` | Umbrella/jacket recommendation derived from thresholds applied to the forecast, with the reasoning spelled out - not a raw passthrough. |

**Recommendation logic** (`weather_broker.get_recommendation`):

| Rule | Condition | Effect |
|---|---|---|
| Umbrella (primary) | precipitation probability ≥ 40% | recommend umbrella, reasoning cites the exact % |
| Umbrella (backup) | no % available but conditions text implies rain | recommend umbrella, reasoning cites the conditions |
| Jacket | low temp < 50°F, or (high temp < 60°F and wind > 15 mph) | recommend jacket, reasoning cites which branch fired |
| Extreme heat | high temp ≥ 90°F | `extreme_heat` advisory |
| High wind | wind ≥ 25 mph | `high_wind` advisory |
| Snow | conditions include snow | `snow` advisory |

All three tools catch failures (unresolvable location, API outage) and return `{"status": "error", "message": ...}` instead of raising, so the agent can react sensibly instead of seeing a stack trace.

## Weather API + auth

**Open-Meteo** (https://open-meteo.com/) - no signup, no API key, ~10,000 calls/day (non-commercial use). Chosen specifically because it needs zero credentials, so the whole pipeline could be built and tested before touching Databricks secrets at all.

If a stretch tool using a keyed API (e.g. WeatherAPI.com) is added later, follow the same secret pattern as `lakebase.py`/the reference repo's `alpaca_broker.py`: store the key as a Databricks secret and read it via `WorkspaceClient().secrets.get_secret(...)`, never hardcoded.

## Setup

### Phase A - already done locally (this repo)

All code in `mcp_server/`, `setup_secrets.py`, and `local_agent/` is written and the broker module has passing local smoke tests (`mcp_server/test_weather_broker.py`) against the real Open-Meteo API.

### Phase B - manual steps in your Databricks workspace (Free Edition)

Do these **in order**:

0. **Verify outbound connectivity to Open-Meteo first.** Free Edition workspaces may restrict outbound internet to an undocumented trusted-domain allowlist unless the workspace has LinkedIn identity verification. From a notebook:
   ```python
   import requests
   requests.get("https://api.open-meteo.com/v1/forecast?latitude=30.27&longitude=-97.74&current=temperature_2m").json()
   ```
   If this hangs or errors, don't invest further time until it's resolved (consider requesting LinkedIn verification for the workspace).

1. Create a Lakebase Postgres instance manually (Compute / OLTP Database → Create), and get its connection URL (`postgresql://role:password@host:5432/databricks_postgres?sslmode=require`).

2. Run `mcp_server/schema.sql` against that instance (Databricks SQL editor connected to Lakebase, `psql`, or a notebook cell) to create the `weather_queries` table.

3. Store the `lakebase-url` secret. Either:
   ```bash
   %sh python setup_secrets.py
   ```
   from a notebook, or directly via CLI:
   ```bash
   databricks secrets put-secret database lakebase-url --string-value "$(echo -n 'postgresql://...' | base64)"
   ```

4. Create a Git folder in the workspace pointing at this repo (or import the files another way) so Compute → Apps can deploy from `weather-mcp-server/mcp_server/`.

5. Deploy the MCP server as a Databricks App: **Compute → Apps → Create app → Custom**, source = `weather-mcp-server/mcp_server/`, name it e.g. `weather-mcp`, Deploy. Copy the app URL.
   > Free Edition allows up to 3 Databricks Apps, each auto-stopping 24h after its last start/update. This is App #1 - leave headroom for an optional future dashboard app.

6. **(Planned, not actually performed as a separate step).** The original plan was to smoke-test the deployed app directly (curl or an MCP Inspector session against the app URL) before touching any agent-building UI: confirm the 3 tools list, call `get_current_weather` for a known city, then check `weather_queries` in Lakebase for the logged row. In practice this was skipped - the deployed MCP server was validated directly through the Playground in step 8 below, which exercises the same tool-calling path end-to-end.

7. Register the MCP server as an external MCP: **AI Gateway → MCPs → Add MCP**, paste the deployed app's URL (streamable-HTTP endpoint), name it e.g. `weather-forecast`, save.

8. **Build and validate the agent in the Databricks Playground** - this is the path actually used, instead of the Agent Bricks "Create agent" wizard:
   - Open **Playground** and select the **Meta Llama 3.3 70B Instruct** endpoint.
   - Under **Tools**, select the `weather-forecast` MCP server (registered in step 7) to attach all 3 tools.
   - Paste the system prompt below.
   - Chat-test with natural-language questions to confirm correct tool-calling behavior (paste the transcripts into **Demo Q&A** below).
   - Once validated, click **Get Code**, then **Export to Databricks Apps** to deploy the agent itself as a Databricks App.

9. Chat-testing already happened inside the Playground as part of step 8 - paste at least 3 natural-language questions and the agent's tool-calling + final answers into the **Demo Q&A** section below.

10. **Not needed.** The Playground path in steps 7-9 worked without friction, so `local_agent/fallback_agent.py` was not used. It remains in the repo as an optional backup path (talks directly to the deployed MCP server via Claude's MCP connector) in case that route is ever needed.

11. Remember Free Edition apps auto-stop after 24h idle - restart `weather-mcp` (and the agent app exported in step 8, if it's gone idle too) before any grading/demo session.

## Agent system prompt

```
You are a weather assistant. You answer questions about current conditions, forecasts, and what to wear/bring, using only the get_current_weather, get_forecast, and get_travel_recommendation tools - never answer from memory or guess weather data.

Tool-calling order: for "what's the weather like now" questions, call get_current_weather. For multi-day or "this week/weekend" questions, call get_forecast. For "should I bring an umbrella/jacket" or "will it rain" questions about a specific day, call get_travel_recommendation with an explicit ISO date - convert relative phrases like "tomorrow" or "this weekend" to actual YYYY-MM-DD dates yourself before calling, and call the tool once per day for a multi-day range.

Guardrails: only answer for locations you can resolve - if a tool returns {"status": "error", ...}, tell the user the specific problem (e.g. "I couldn't find that location" or "the weather service is unavailable right now") rather than guessing or making up data. Never fabricate a temperature, forecast, or recommendation that didn't come from a tool call.
```

## Local smoke test

```bash
cd mcp_server
pip install requests
python test_weather_broker.py
```

Runs entirely against the real Open-Meteo API with no Databricks credentials needed.

## Demo Q&A

_Paste at least 3 natural-language questions and the agent's tool-calling + final answers here after testing in the Agent Bricks chat UI._

1. **Q:** _(e.g. "Will it rain in Chicago tomorrow?")_
   **A:** _(paste transcript/screenshot)_

2. **Q:**
   **A:**

3. **Q:**
   **A:**

## Future stretch ideas (not implemented)

- Severe weather alerts and historical lookups via the National Weather Service API (US-only, no key).
- Comparing weather across multiple cities in one tool call.
- A small dashboard app (like Day 3's `dashboard/`) reading from `weather_queries` to show recent agent activity - the logging table and schema are already in place for this.
