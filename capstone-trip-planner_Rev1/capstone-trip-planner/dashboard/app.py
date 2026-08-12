"""
Trip planner dashboard: a small read-mostly Flask app to WATCH what the
Agent Bricks agent has planned via the trip-planner MCP server
(mcp_server/trip_mcp_server.py). Reads trips/itinerary/weather/packing
list straight from Lakebase - the same tables the MCP server writes to.

Identity: users are looked up by the email they registered with via the
agent's upsert_user_profile tool (typed into a simple field in the UI),
not via Databricks Apps' X-Forwarded-Email header - this avoids relying on
identity headers being reliably present in Free Edition workspaces, and
keeps the dashboard testable standalone.

The only write path is the packing-list "packed" checkbox - everything
else (itinerary, packing suggestions, trip notes) is only ever written by
the agent through the MCP server, so there is a single source of truth for
*why* something is on the plan.

Deploy this as its OWN Databricks App (separate from mcp_server/) - one
app serves MCP tool calls, the other serves the human-facing UI.

Run locally:
    python app.py
"""

import os

from flask import Flask, jsonify, render_template, request

import lakebase

app = Flask(__name__)

DEFAULT_USER_EMAIL = os.environ.get("DEMO_USER_EMAIL", "")


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok"})


@app.errorhandler(Exception)
def handle_exception(err):
    """Ensure all unhandled errors return JSON (not an HTML error page)."""
    status_code = getattr(err, "code", 500)
    if not isinstance(status_code, int):
        status_code = 500
    return jsonify({"error": str(err)}), status_code


@app.route("/")
def index():
    return render_template("index.html", default_user_email=DEFAULT_USER_EMAIL)


@app.route("/api/trips")
def api_trips():
    """List a user's trips, looked up by email."""
    email = request.args.get("email", "").strip().lower()
    if not email:
        return jsonify({"error": "email query param is required"}), 400

    rows = lakebase.run_query(
        """
        SELECT t.id AS trip_id, t.title, t.start_date, t.end_date, t.status, d.name AS destination_name
        FROM trips t
        JOIN users u ON u.id = t.user_id
        JOIN destinations d ON d.id = t.destination_id
        WHERE u.email = %s
        ORDER BY t.created_at DESC
        """,
        (email,),
    )
    return jsonify([dict(r) for r in rows])


@app.route("/api/trip/<int:trip_id>")
def api_trip_detail(trip_id):
    """Full trip detail: trip + destination + itinerary by day + packing list + weather."""
    trip_rows = lakebase.run_query(
        """
        SELECT t.id, t.title, t.start_date, t.end_date, t.notes, t.status,
               d.id AS destination_id, d.name AS destination_name, d.country
        FROM trips t JOIN destinations d ON d.id = t.destination_id
        WHERE t.id = %s
        """,
        (trip_id,),
    )
    if not trip_rows:
        return jsonify({"error": f"No trip with id {trip_id}"}), 404
    trip = trip_rows[0]

    itinerary = lakebase.run_query(
        """
        SELECT id AS item_id, day_date, start_time, title, category, is_outdoor, status, sort_order, reasoning
        FROM itinerary_items
        WHERE trip_id = %s
        ORDER BY day_date, sort_order
        """,
        (trip_id,),
    )

    packing_list = lakebase.run_query(
        """
        SELECT id AS item_id, item_name, category, quantity, reasoning, is_packed, source
        FROM packing_items
        WHERE trip_id = %s
        ORDER BY category, item_name
        """,
        (trip_id,),
    )

    weather = lakebase.run_query(
        """
        SELECT DISTINCT ON (snapshot_date)
               snapshot_date, temp_high_f, temp_low_f, precipitation_probability_percent,
               conditions, wind_speed_mph, us_aqi, pm2_5, pm10, uv_index_max
        FROM weather_snapshots
        WHERE destination_id = %s AND snapshot_date BETWEEN %s AND %s
        ORDER BY snapshot_date, captured_at DESC
        """,
        (trip["destination_id"], trip["start_date"], trip["end_date"]),
    )

    return jsonify(
        {
            "trip": {
                "trip_id": trip["id"],
                "title": trip["title"],
                "start_date": str(trip["start_date"]),
                "end_date": str(trip["end_date"]),
                "notes": trip["notes"],
                "status": trip["status"],
            },
            "destination": {"destination_id": trip["destination_id"], "name": trip["destination_name"], "country": trip["country"]},
            "itinerary": [dict(i) for i in itinerary],
            "packing_list": [dict(p) for p in packing_list],
            "weather": [dict(w) for w in weather],
        }
    )


@app.route("/api/trip/<int:trip_id>/packing/<int:item_id>/toggle", methods=["POST"])
def api_toggle_packing_item(trip_id, item_id):
    """Toggle a packing item's is_packed flag. The only write endpoint in the dashboard."""
    rows = lakebase.run_query("SELECT is_packed FROM packing_items WHERE id = %s AND trip_id = %s", (item_id, trip_id))
    if not rows:
        return jsonify({"error": f"No packing item {item_id} on trip {trip_id}"}), 404

    new_value = not rows[0]["is_packed"]
    lakebase.run_write("UPDATE packing_items SET is_packed = %s WHERE id = %s", (new_value, item_id))
    return jsonify({"item_id": item_id, "is_packed": new_value})


if __name__ == "__main__":
    host = os.getenv("FLASK_RUN_HOST", "0.0.0.0")
    port = int(os.getenv("FLASK_RUN_PORT", 8001))
    app.run(debug=True, host=host, port=port)
