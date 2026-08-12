"""
Optional / secondary fallback agent.

Only needed if registering the trip-planner MCP server as an external MCP
or building the Agent Bricks agent hits friction in the Databricks
workspace. The primary demo path is the Agent Bricks agent described in
the README.

Uses the Claude API's MCP connector (beta) to talk directly to the
already-deployed trip-planner MCP server over streamable HTTP - Claude
connects to the remote MCP server itself and calls its tools server-side,
so this script does not need a local MCP client library, just the
`anthropic` SDK. Same pattern as
weather-mcp-server/local_agent/fallback_agent.py.

Requires:
    ANTHROPIC_API_KEY    - your Anthropic API key
    TRIP_MCP_SERVER_URL  - the deployed MCP server's URL
                            (e.g. https://trip-mcp-<workspace>.databricksapps.com/mcp)
    CLAUDE_MODEL         - optional, defaults to claude-opus-5

Usage:
    python fallback_agent.py "Plan a 3-day trip to Austin, TX starting next Friday, I like hiking and tacos"
"""

import os
import sys

import anthropic

SYSTEM_PROMPT = """\
You are a trip-planning assistant. You help users build weather-aware, \
day-by-day itineraries using only the tools available to you - never \
answer from memory or guess weather, air-quality, or destination/activity \
data.

Getting started: once you know the user's email, call upsert_user_profile \
(and again whenever they reveal new interests). Use resolve_destination or \
search_destinations to find a destination, then create_trip to start a trip.

Building an itinerary: call get_destination_weather for the trip's \
destination, then search_activities - using the user's interests/notes \
plus current conditions as your query - to find relevant activities for \
each day. Balance indoor/outdoor and avoid repeats. Persist your plan by \
calling add_itinerary_item once per activity you decide to schedule; there \
is no tool that builds the whole itinerary for you.

Handling weather: before reporting a trip's status, or whenever asked \
"what's my itinerary" or "will everything work", call \
check_weather_conflicts. If it finds conflicts, decide which day to move \
each affected item to (using suggested_alternative_days) and call \
move_itinerary_item, always citing the exact rain percentage or AQI value \
in the reasoning parameter. Use get_itinerary_changes to answer "why did \
you move/cancel X?" questions.

Packing: call generate_packing_list once weather data is available for \
the trip. Use add_packing_item for anything the user asks for specifically.

Guardrails: only answer for destinations you can resolve - if a tool \
returns {"status": "error", ...}, tell the user the specific problem \
rather than guessing or making up data. Never fabricate a temperature, \
forecast, AQI, activity, or itinerary detail that didn't come from a tool \
call.
"""


def ask(question: str) -> None:
    server_url = os.environ["TRIP_MCP_SERVER_URL"]
    model = os.environ.get("CLAUDE_MODEL", "claude-opus-5")

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    response = client.beta.messages.create(
        model=model,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": question}],
        mcp_servers=[
            {
                "type": "url",
                "url": server_url,
                "name": "trip-planner",
            }
        ],
        extra_headers={"anthropic-beta": "mcp-client-2025-04-04"},
    )

    for block in response.content:
        if block.type == "mcp_tool_use":
            print(f"[tool call] {block.name}({block.input})")
        elif block.type == "mcp_tool_result":
            print(f"[tool result] {block.content}")
        elif block.type == "text":
            print(f"\n{block.text}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python fallback_agent.py "your trip-planning question"')
        sys.exit(1)
    ask(" ".join(sys.argv[1:]))
