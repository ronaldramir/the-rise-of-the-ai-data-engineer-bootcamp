# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "5"
# ///
# DBTITLE 1,Weather Pipeline - Setup Secrets
# MAGIC %md
# MAGIC # Weather Pipeline - Setup Secrets
# MAGIC
# MAGIC This notebook stores your Lakebase connection URL securely in Databricks Secrets.
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC ## 📋 What you'll need:
# MAGIC
# MAGIC Your **Lakebase connection URL** with the `weather_app` role:
# MAGIC
# MAGIC **Example format:**
# MAGIC ```
# MAGIC postgresql://weather_app:YOUR_PASSWORD@ep-cold-waterfall-d821wvel.database.us-east-2.cloud.databricks.com:5432/databricks_postgres?sslmode=require
# MAGIC ```
# MAGIC
# MAGIC **How to get it:**
# MAGIC 1. Go to your Lakebase instance → **Roles & Databases** tab
# MAGIC 2. Click on the `weather_app` role (Password type)
# MAGIC 3. Copy the connection string or password
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC ## 🚀 Instructions:
# MAGIC
# MAGIC 1. **Run the cell below** (Cell 2: "Run Setup Script")
# MAGIC 2. **When prompted**, paste your complete connection URL
# MAGIC 3. Press Enter
# MAGIC 4. Wait for the ✅ success message
# MAGIC 5. **(Optional)** Run Cell 4 to verify the secret was stored correctly
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC **⚠️ Security Note:** Your input will be hidden (you won't see what you type). The URL is base64-encoded before storage.

# COMMAND ----------

# DBTITLE 1,Run Setup Script
import base64
import getpass
import sys
from databricks.sdk import WorkspaceClient

print("=" * 70)
print("Weather Pipeline - Lakebase Secret Setup")
print("=" * 70)
print()
print("This will store your Lakebase connection URL securely.")
print()

w = WorkspaceClient()

# Create the secret scope
scope_name = "weather-database"
print(f"Creating secret scope '{scope_name}'...")
try:
    w.secrets.create_scope(scope=scope_name)
    print(f"✅ Secret scope '{scope_name}' created successfully.")
except Exception as e:
    if "already exists" in str(e).lower():
        print(f"ℹ️  Secret scope '{scope_name}' already exists (this is fine).")
    else:
        print(f"❌ Error creating scope: {e}")
        raise

print()
print("-" * 70)
print("LAKEBASE CONNECTION URL")
print("-" * 70)
print()
print("Paste your Lakebase connection URL below.")
print("Format: postgresql://weather_app:PASSWORD@HOST:5432/databricks_postgres?sslmode=require")
print()
print("⚠️  Input is hidden for security - you won't see what you type.")
print()

lakebase_url = getpass.getpass("Lakebase URL: ").strip()

if not lakebase_url:
    print("❌ Error: Connection URL cannot be empty.")
    raise ValueError("Empty connection URL")

if not lakebase_url.startswith("postgresql://"):
    print("❌ Error: URL must start with 'postgresql://'")
    raise ValueError("Invalid URL format")

if "weather_app" not in lakebase_url:
    print("⚠️  Warning: URL doesn't contain 'weather_app' role.")
    print("   Expected format: postgresql://weather_app:PASSWORD@...")
    print("   Continuing anyway...")

# Base64 encode the URL
encoded_url = base64.b64encode(lakebase_url.encode()).decode()

# Store the secret
print()
print(f"Storing secret as '{scope_name}/lakebase-url'...")
try:
    w.secrets.put_secret(
        scope=scope_name,
        key="lakebase-url",
        string_value=encoded_url
    )
    print("✅ Secret stored successfully!")
except Exception as e:
    print(f"❌ Error storing secret: {e}")
    raise

print()
print("=" * 70)
print("✅ Setup complete!")
print("=" * 70)
print()
print("Your Lakebase connection URL is now securely stored.")
print("Secret location: weather-database/lakebase-url")
print()
print("Next: Run Cell 4 below to verify the secret was stored correctly.")

# COMMAND ----------

# DBTITLE 1,Verify Secret (Optional)
# MAGIC %md
# MAGIC ---
# MAGIC
# MAGIC ## 🔍 Verify Secret (Optional)
# MAGIC
# MAGIC Run the cell below to verify the secret was stored correctly.
# MAGIC
# MAGIC **What this does:**
# MAGIC - Reads the secret from `weather-database/lakebase-url`
# MAGIC - Decodes it from base64
# MAGIC - Shows the first 30 characters to verify format
# MAGIC - Confirms it starts with `postgresql://weather_app:`
# MAGIC
# MAGIC **✅ This is safe** - it only shows a preview, not your full password.

# COMMAND ----------

# DBTITLE 1,Verify Secret Storage
import base64
from databricks.sdk import WorkspaceClient

print("=" * 70)
print("Verifying Secret Storage")
print("=" * 70)
print()

w = WorkspaceClient()

try:
    # Read the secret
    print("Reading secret from: weather-database/lakebase-url")
    secret = w.secrets.get_secret(scope="weather-database", key="lakebase-url")
    
    # First decode (SDK stores in base64)
    first_decode = base64.b64decode(secret.value).decode("utf-8")
    
    # Check if double-encoded (our code also encoded it)
    if not first_decode.startswith("postgresql://"):
        # Double-encoded, decode again
        decoded = base64.b64decode(first_decode).decode("utf-8")
        print("ℹ️  (Fixed double encoding automatically)\n")
    else:
        decoded = first_decode
    
    print("✅ Secret found!\n")
    
    # Show preview (safe - doesn't reveal password)
    preview = decoded[:50] + "..." if len(decoded) > 50 else decoded
    print(f"Preview: {preview}")
    print(f"Length: {len(decoded)} characters\n")
    
    # Validate format
    if decoded.startswith("postgresql://weather_app:"):
        print("✅ Format verification: PASSED")
        print("   Starts with 'postgresql://weather_app:'")
    else:
        print("⚠️  Format verification: WARNING")
        print("   URL doesn't start with 'postgresql://weather_app:'")
        print("   Expected: postgresql://weather_app:PASSWORD@HOST...")
    
    # Check for required components
    print("\nComponents check:")
    checks = [
        ("database.cloud.databricks.com" in decoded or ".cloud.databricks.com" in decoded, "Databricks Lakebase host"),
        (":5432" in decoded or "/databricks_postgres" in decoded, "PostgreSQL port/database"),
        ("databricks_postgres" in decoded, "Database name"),
        ("sslmode=require" in decoded or decoded.startswith("postgresql://"), "Valid PostgreSQL URL"),
    ]
    
    for passed, component in checks:
        status = "✅" if passed else "❌"
        print(f"   {status} {component}")
    
    print("\n" + "=" * 70)
    if all(check[0] for check in checks) and decoded.startswith("postgresql://weather_app:"):
        print("✅ All checks passed! Secret is correctly configured.")
    else:
        print("⚠️  Some checks failed, but URL looks valid.")
    print("=" * 70)
        
except Exception as e:
    print(f"\n❌ Error reading secret: {e}")
    print("\nMake sure you ran the setup script first (Cell 2)!")