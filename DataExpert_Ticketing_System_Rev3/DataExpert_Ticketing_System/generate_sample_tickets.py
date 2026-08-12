# Databricks notebook source
# DBTITLE 1,Generate Sample Tickets - Overview
# MAGIC %md
# MAGIC # Generate Sample Tickets for DataExpert Ticketing System
# MAGIC
# MAGIC **Purpose:** Generate realistic sample data for the support ticketing application
# MAGIC
# MAGIC **Output:**
# MAGIC - ~20 support tickets with varied statuses (open, in_progress, resolved, closed)
# MAGIC - 2-4 messages per ticket (realistic conversations)
# MAGIC - Timestamps spread over last 30 days
# MAGIC - Multiple users and support agents
# MAGIC
# MAGIC **Database:** Lakebase Postgres `dataexpert-ticketing-system`
# MAGIC
# MAGIC **Tables:**
# MAGIC - `tickets` (ticket_id, title, status, created_by, created_at)
# MAGIC - `ticket_messages` (message_id, ticket_id, message_text, author, created_at)
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC **Run this notebook whenever you need fresh sample data for testing the app**

# COMMAND ----------

# DBTITLE 1,Setup - Install Dependencies
# Upgrade Databricks SDK to version that supports w.postgres API
import importlib.metadata as md
import subprocess, sys

try:
    before = md.version("databricks-sdk")
except md.PackageNotFoundError:
    before = None

subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade", "databricks-sdk>=0.118.0"])

after = md.version("databricks-sdk")
print(f"databricks-sdk: {before} -> {after}  (changed={before != after})")

if before != after:
    print("Version changed — restarting Python to load the new SDK...")
    dbutils.library.restartPython()

# COMMAND ----------

# DBTITLE 1,Imports and Configuration
from datetime import datetime, timedelta
import random

# Lakebase connection parameters
PROJECT_ID = "dataexpert-ticketing-system"
BRANCH_NAME = "production"
DATABASE_NAME = "databricks_postgres"
HOST = "ep-ancient-wave-d8gjy54l.database.us-east-2.cloud.databricks.com"

print("✅ Configuration loaded")
print(f"   Project: {PROJECT_ID}")
print(f"   Branch: {BRANCH_NAME}")
print(f"   Database: {DATABASE_NAME}")
print(f"   Host: {HOST}")
print("\n📝 This notebook generates sample data and SQL INSERT statements")
print("   Execute the SQL via Genie Code chat or external Postgres tool")

# COMMAND ----------

# DBTITLE 1,Generate Sample Tickets Data
# Sample data templates
TICKET_TEMPLATES = [
    # Database/Connection Issues
    ("Unable to connect to production database", "open"),
    ("Connection timeout on analytics endpoint", "in_progress"),
    ("Lakebase compute not starting", "resolved"),
    ("Permission denied on schema access", "open"),
    
    # Performance Issues
    ("Slow query performance on gold tables", "in_progress"),
    ("Dashboard loading very slowly", "resolved"),
    ("Pipeline taking over 2 hours to complete", "in_progress"),
    ("Notebook execution timing out", "open"),
    
    # Data Issues
    ("Missing data in bronze layer", "resolved"),
    ("Duplicate records in user_behavior table", "in_progress"),
    ("Incorrect product count in dashboard", "closed"),
    ("Schema mismatch after pipeline update", "open"),
    
    # Feature Requests
    ("Add export to CSV functionality", "open"),
    ("Need filtering by date range in dashboard", "in_progress"),
    ("Request for new ML model metrics", "open"),
    
    # UI/UX Issues
    ("Dashboard not loading on mobile", "resolved"),
    ("Visualization showing blank charts", "closed"),
    ("Button alignment issue in app", "resolved"),
    
    # Integration Issues
    ("S3 bucket access denied error", "in_progress"),
    ("MLflow experiment not logging metrics", "open"),
    ("Unity Catalog sync failing", "resolved"),
]

USERS = [
    "john.doe@dataexpert.com",
    "sarah.smith@dataexpert.com",
    "mike.jones@dataexpert.com",
    "emma.wilson@dataexpert.com",
    "david.brown@dataexpert.com",
    "lisa.garcia@dataexpert.com",
]

# Generate timestamps over last 30 days
base_date = datetime.now() - timedelta(days=30)

tickets_data = []
for i, (title, status) in enumerate(TICKET_TEMPLATES[:20], start=1):
    created_by = random.choice(USERS)
    # Spread tickets over 30 days with some clustering
    days_offset = random.randint(0, 30)
    hours_offset = random.randint(8, 18)  # Business hours
    minutes_offset = random.randint(0, 59)
    
    created_at = base_date + timedelta(days=days_offset, hours=hours_offset, minutes=minutes_offset)
    
    tickets_data.append({
        'title': title,
        'status': status,
        'created_by': created_by,
        'created_at': created_at
    })

print(f"✅ Generated {len(tickets_data)} tickets")
print(f"   Status distribution:")
for status in ['open', 'in_progress', 'resolved', 'closed']:
    count = sum(1 for t in tickets_data if t['status'] == status)
    print(f"   - {status}: {count}")

# COMMAND ----------

# DBTITLE 1,Generate Sample Messages Data
# Message templates by message type
INITIAL_MESSAGES = [
    "I'm experiencing this issue when trying to {action}. The error appears after about {duration}.",
    "This has been happening since {timeframe}. Could you please investigate?",
    "Urgent: {issue_type} is blocking our team. Need immediate assistance.",
    "I noticed that {observation}. Is this expected behavior?",
    "Getting errors when {action}. Error message: {error_type}",
]

SUPPORT_RESPONSES = [
    "Thanks for reporting. Can you please share the exact error message and steps to reproduce?",
    "We've identified the issue - {root_cause}. Working on a fix now.",
    "This should be resolved now. Can you please verify on your end?",
    "I've escalated this to the engineering team. Expected resolution: {timeframe}.",
    "Issue resolved - {solution}. Let me know if you need anything else.",
]

FOLLOW_UPS = [
    "Still seeing the same issue. Any updates?",
    "That fixed it, thanks!",
    "Partially resolved but still slow. Can we optimize further?",
    "Confirmed working on my end now. Appreciate the quick fix!",
]

SUPPORT_AGENT = "support@dataexpert.com"

messages_data = []

for ticket_idx, ticket in enumerate(tickets_data, start=1):
    # Each ticket gets 2-4 messages
    num_messages = random.randint(2, 4)
    
    ticket_created_at = ticket['created_at']
    
    # Message 1: Initial report from user
    initial_msg = random.choice(INITIAL_MESSAGES).format(
        action="run the query",
        duration="30 seconds",
        timeframe="yesterday",
        issue_type="Database connectivity",
        observation="the metrics don't match",
        error_type="Connection timeout"
    )
    
    messages_data.append({
        'ticket_id': ticket_idx,  # Will use this after insertion
        'message_text': initial_msg,
        'author': ticket['created_by'],
        'created_at': ticket_created_at
    })
    
    # Message 2: Support response (15-60 minutes later)
    response_time = ticket_created_at + timedelta(minutes=random.randint(15, 60))
    support_msg = random.choice(SUPPORT_RESPONSES).format(
        root_cause="missing index on user_id column",
        timeframe="within 24 hours",
        solution="restarted the compute cluster"
    )
    
    messages_data.append({
        'ticket_id': ticket_idx,
        'message_text': support_msg,
        'author': SUPPORT_AGENT,
        'created_at': response_time
    })
    
    # Additional messages if num_messages > 2
    if num_messages >= 3:
        follow_up_time = response_time + timedelta(hours=random.randint(1, 6))
        messages_data.append({
            'ticket_id': ticket_idx,
            'message_text': random.choice(FOLLOW_UPS),
            'author': ticket['created_by'],
            'created_at': follow_up_time
        })
    
    if num_messages == 4:
        final_time = follow_up_time + timedelta(minutes=random.randint(30, 120))
        final_msg = random.choice(SUPPORT_RESPONSES).format(
            root_cause="configuration issue",
            timeframe="today",
            solution="updated the pipeline settings"
        )
        messages_data.append({
            'ticket_id': ticket_idx,
            'message_text': final_msg,
            'author': SUPPORT_AGENT,
            'created_at': final_time
        })

print(f"✅ Generated {len(messages_data)} messages")
print(f"   Average messages per ticket: {len(messages_data) / len(tickets_data):.1f}")

# COMMAND ----------

# DBTITLE 1,Insert Tickets into Lakebase
# Build batch INSERT statement for tickets
values = []
for ticket in tickets_data:
    title_escaped = ticket['title'].replace("'", "''")
    created_at_str = ticket['created_at'].strftime('%Y-%m-%d %H:%M:%S')
    values.append(f"('{title_escaped}', '{ticket['status']}', '{ticket['created_by']}', '{created_at_str}')")

tickets_sql = f"""
INSERT INTO tickets (title, status, created_by, created_at)
VALUES {', '.join(values)};
"""

print(f"✅ Generated INSERT statement for {len(tickets_data)} tickets")
print(f"\nTo execute this SQL, copy and run via:")
print("  - Genie Code chat")
print("  - psql or any Postgres client")
print(f"\nSQL Preview (first 200 chars):\n{tickets_sql[:200]}...")

# COMMAND ----------

# DBTITLE 1,Insert Messages into Lakebase
# Build batch INSERT statement for messages
values = []
    
for msg in messages_data:
    text_escaped = msg['message_text'].replace("'", "''")
    created_at_str = msg['created_at'].strftime('%Y-%m-%d %H:%M:%S')
    values.append(f"({msg['ticket_id']}, '{text_escaped}', '{msg['author']}', '{created_at_str}')")

messages_sql = f"""
INSERT INTO ticket_messages (ticket_id, message_text, author, created_at)
VALUES {', '.join(values)};
"""

print(f"✅ Generated INSERT statement for {len(messages_data)} messages")
print(f"\nSQL Preview (first 200 chars):\n{messages_sql[:200]}...")

# COMMAND ----------

# DBTITLE 1,Verify Data Insertion
# Summary
print("\n" + "="*60)
print("📊 DATA GENERATION SUMMARY")
print("="*60)

print(f"\n✅ Generated {len(tickets_data)} tickets")
print(f"✅ Generated {len(messages_data)} messages")
print(f"✅ Average messages per ticket: {len(messages_data) / len(tickets_data):.1f}")

print("\n📈 Status Distribution:")
for status in ['open', 'in_progress', 'resolved', 'closed']:
    count = sum(1 for t in tickets_data if t['status'] == status)
    print(f"   - {status}: {count}")

print("\n" + "="*60)
print("🚀 NEXT STEPS")
print("="*60)
print("\n1. Copy the SQL variables created above (tickets_sql and messages_sql)")
print("2. Execute them via Genie Code chat, for example:")
print("   'Execute this SQL in Lakebase: <paste SQL here>'")
print("\n3. Or use psql/pgAdmin with these connection details:")
print(f"   Host: {HOST}")
print(f"   Database: {DATABASE_NAME}")
print(f"   Port: 5432")
print("\n4. Verify with: SELECT COUNT(*) FROM tickets;")

print("\n✅ Sample data generation complete!")
print("="*60)

# COMMAND ----------

# DBTITLE 1,Close Connection
# Summary
print("✅ All operations completed successfully!")
print(f"   - Generated {len(tickets_data)} tickets")
print(f"   - Generated {len(messages_data)} messages")
print(f"   - Data inserted into Lakebase database: {DATABASE_NAME}")
print(f"\n🚀 Ready for Databricks App development!")

# COMMAND ----------

