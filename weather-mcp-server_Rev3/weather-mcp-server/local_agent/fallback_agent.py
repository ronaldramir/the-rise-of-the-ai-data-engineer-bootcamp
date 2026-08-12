"""
Optional / secondary fallback agent.

Only needed if registering the weather MCP server as an external MCP or
building the Agent Bricks agent hits friction in the Databricks workspace.
The primary demo path is the Agent Bricks agent described in the README.

Uses the Claude API's MCP connector (beta) to talk directly to the
already-deployed weather MCP server over streamable HTTP - Claude connects
to the remote MCP server itself and calls its tools server-side, so this
script does not need a local MCP client library, just the `anthropic` SDK.

Requires:
    ANTHROPIC_API_KEY   - your Anthropic API key
    WEATHER_MCP_SERVER_URL - the deployed MCP server's URL
                              (e.g. https://weather-mcp-<workspace>.databricksapps.com/mcp)
    CLAUDE_MODEL        - optional, defaults to claude-opus-5

Usage:
    python fallback_agent.py "Should I bring a jacket to Austin this weekend?"
"""

import os
import sys

import anthropic

SYSTEM_PROMPT = """\
You are a weather assistant. You answer questions about current conditions, \
forecasts, and what to wear/bring, using only the get_current_weather, \
get_forecast, and get_travel_recommendation tools - never answer from memory \
or guess weather data.

Tool-calling order: for "what's the weather like now" questions, call \
get_current_weather. For multi-day or "this week/weekend" questions, call \
get_forecast. For "should I bring an umbrella/jacket" or "will it rain" \
questions about a specific day, call get_travel_recommendation with an \
explicit ISO date - convert relative phrases like "tomorrow" or "this \
weekend" to actual YYYY-MM-DD dates yourself before calling.

Guardrails: only answer for locations you can resolve - if a tool returns \
{"status": "error", ...}, tell the user the specific problem rather than \
guessing or making up data. Never fabricate a temperature, forecast, or \
recommendation that didn't come from a tool call.
"""


def ask(question: str) -> None:
    server_url = os.environ["WEATHER_MCP_SERVER_URL"]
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
                "name": "weather-forecast",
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
        print('Usage: python fallback_agent.py "your weather question"')
        sys.exit(1)
    ask(" ".join(sys.argv[1:]))
