# Databricks notebook source
# MAGIC %md
# MAGIC # Seed the destinations/activities catalog
# MAGIC
# MAGIC Installs this folder's `requirements.txt` into the Serverless notebook's Python
# MAGIC environment, then runs `seed_data.py`'s `main()` (geocode -> Wikipedia summary ->
# MAGIC embed -> upsert, per destination in `SEED_DESTINATIONS`).
# MAGIC
# MAGIC Idempotent - safe to re-run anytime (`ON CONFLICT ... DO UPDATE`).
# MAGIC
# MAGIC **Important:** this notebook must live in `mcp_server/`, in the same folder as
# MAGIC `seed_data.py` and `requirements.txt`, so the relative path below and the
# MAGIC subprocess call at the bottom both resolve.

# COMMAND ----------

# MAGIC %pip install -r requirements.txt

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

# MAGIC %md
# MAGIC Run in a fresh subprocess, not imported into this kernel process. The
# MAGIC Databricks notebook kernel preloads `grpc`/`protobuf` (for Spark
# MAGIC Connect / Unity Catalog); `psycopg2` bundles its own OpenSSL,
# MAGIC and importing it into a process that already has those loaded causes
# MAGIC a native symbol clash that aborts the kernel (SIGABRT / exit 134). A
# MAGIC subprocess starts clean and avoids the collision, while still
# MAGIC inheriting this notebook's env vars (so `WorkspaceClient()` auth in
# MAGIC `lakebase.py` still works).

# COMMAND ----------

import subprocess
import sys

subprocess.run([sys.executable, "seed_data.py"], check=True)
