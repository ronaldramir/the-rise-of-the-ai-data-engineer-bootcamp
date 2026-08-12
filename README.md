# 🚀 The Rise of the AI Data Engineer — Bootcamp

![Banner](./the-rise-of-the-ai-data-engineer-boot-camp-8b5975.png)

> A one-week intensive building AI-powered data applications on **Databricks**: operational lakehouse, context engineering, vector search, and AI agents — from lecture to four deployed projects.

---

## 📅 Program Structure

Three live sessions over one intensive week:

| Session | Date | Time |
|---|---|---|
| Day 1 | August 3, 2026 | 5:00 PM PT |
| Day 2 | August 5, 2026 | 5:00 PM PT |
| Day 3 | August 7, 2026 | 5:00 PM PT |

**Topics covered:**

- 🏔️ **Lakehouse** — operational data architecture on Databricks
- 🧠 **Context engineering** — structuring data so an agent can actually use it well
- 🔎 **Vector databases** — embeddings and semantic search with `pgvector`
- 🤖 **AI agents (Agent Bricks)** — agents wired to MCP tools that read *and* write real data

**🎓 Certification:** 3 homework assignments + a final capstone project, submitted by **August 9, 11:59 PM PT**.

---

## 📦 What's in this repo

This repository holds the three homework assignments and the final capstone project, each built on the same reference pattern: **Databricks App + Lakebase (Postgres) + Agent Bricks / MCP**.

### 1️⃣ Day 1 — Lakebase-Powered Support Ticketing System
📁 [`DataExpert_Ticketing_System_Rev3/`](./DataExpert_Ticketing_System_Rev3/DataExpert_Ticketing_System/README.md)

A full-stack support ticketing app built with **Databricks Apps** (Gradio) and **Lakebase Postgres**. Full CRUD on tickets and messages, a live dashboard, and stats.

- ✅ Relational schema `tickets` ↔ `ticket_messages` (1:N, CASCADE)
- ✅ Gradio UI with input validation and error handling
- ✅ Bonus: priority levels, filtering, statistics, delete confirmation

### 2️⃣ Day 2 — Vector Weather Retrieval Service
📁 [`Vector_Weather_Retrieval_Service_Rev7/`](./Vector_Weather_Retrieval_Service_Rev7/Vector_Weather_Retrieval_Service/README.md)

An end-to-end **unstructured data → embeddings → semantic retrieval** pipeline, built on narrative weather text (alerts and detailed forecasts) from the National Weather Service.

- ✅ Harvesting from `api.weather.gov` (no API key required)
- ✅ Vectorization with `sentence-transformers` (384-dim) over `pgvector`
- ✅ `POST /weather/search` REST endpoint with cosine-similarity search

### 3️⃣ Day 3 — Weather-Prediction MCP Server + Agent
📁 [`weather-mcp-server_Rev3/`](./weather-mcp-server_Rev3/weather-mcp-server/README.md)

An **MCP server** (FastMCP) deployed as a Databricks App, wired to an **Agent Bricks** agent that answers natural-language weather questions using real tool calls — no hallucinated data.

- ✅ 3 tools: current conditions, multi-day forecast, and umbrella/jacket recommendation with explicit reasoning
- ✅ Data source: Open-Meteo (zero credentials)
- ✅ Best-effort logging of every query into Lakebase

<p align="center">
  <img src="./weather-mcp-server_Rev3/weather-mcp-server/image_1786248100435.png" alt="Weather agent answering a natural-language question with tool calls and reasoning" width="720">
  <br><em>The Agent Bricks agent calling <code>get_travel_recommendation</code> and explaining its umbrella recommendation.</em>
</p>

### 🏆 Capstone — AI Trip & Outdoor Activity Planner
📁 [`capstone-trip-planner_Rev1/`](./capstone-trip-planner_Rev1/capstone-trip-planner/README.md)

The final project: an agent that builds weather-aware, day-by-day trip itineraries by combining **semantic retrieval (RAG)** over a destinations/activities catalog with **real writes** to the database.

- ✅ Data pipeline (geocoding + Wikimedia descriptions + embeddings) via plain `psycopg2` — no Spark
- ✅ Third-party integrations: Open-Meteo (weather + air quality) and Wikimedia
- ✅ 18+ MCP tools: semantic search, itinerary management, weather-conflict detection, automatic packing lists
- ✅ A standalone Flask dashboard deployed as a second Databricks App

<p align="center">
  <img src="./capstone-trip-planner_Rev1/capstone-trip-planner/image_1786295428880.png" alt="Agent creating a new trip from a natural-language request" width="49%">
  <img src="./capstone-trip-planner_Rev1/capstone-trip-planner/image_1786295483887.png" alt="Trip planner dashboard showing weather, itinerary and packing list" width="49%">
  <br><em>Left: the agent creating a trip from a plain-English request. Right: the read-only dashboard rendering the resulting itinerary, weather, and packing list.</em>
</p>

---

## 🧱 Shared architecture pattern

All four projects build on the same skeleton, reinforced session by session:

```
        Databricks Agent Bricks agent
                    │  (MCP tool calls)
                    ▼
        MCP Server (FastMCP, streamable-HTTP)
                    │
        ┌───────────┼────────────────┐
        ▼           ▼                ▼
  Broker/adapter   Embeddings    Lakebase Postgres
  (external APIs)  (pgvector)    (operational data)
```

- **Lakebase (Databricks-managed Postgres)** as an operational database, not just an analytics one.
- **Broker/adapter modules** that isolate external HTTP calls — `@mcp.tool` functions stay thin.
- **pgvector** for semantic retrieval over unstructured text (alerts, descriptions, trip notes).
- **Agent Bricks** as the orchestration layer: the agent decides *what* to do, the tools expose *how* to do it.

---

## 🗂️ Original assignment instructions

Full requirements for each homework and the capstone live in [`Homework_Capstone_Project_Instructions.md`](./Homework_Capstone_Project_Instructions.md).

---

**Author:** ronaldramir@gmail.com
