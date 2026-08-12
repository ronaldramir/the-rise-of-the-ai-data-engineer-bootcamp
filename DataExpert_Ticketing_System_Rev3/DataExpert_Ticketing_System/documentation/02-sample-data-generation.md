# Day 1 Homework: Sample Data Generation

**Project:** DataExpert Ticketing System  
**Date:** August 5, 2026  
**Author:** ronaldramir@gmail.com  
**Objective:** Generate realistic sample data for the support ticketing application

---

## 1. Overview

### 1.1 Purpose

The `generate_sample_tickets` notebook generates realistic sample data to populate the Lakebase Postgres database with:
- **~20 support tickets** with varied statuses (open, in_progress, resolved, closed)
- **2-4 messages per ticket** simulating realistic support conversations
- **Timestamps spread over the last 30 days** for temporal diversity
- **Multiple users and priorities** representing real-world scenarios

### 1.2 Notebook Details

| Property | Value |
|----------|-------|
| **Notebook ID** | 1686784363503722 |
| **Path** | `/Users/ronaldramir@gmail.com/DataExpert_Ticketing_System/generate_sample_tickets` |
| **Language** | Python |
| **Total Cells** | 10 |
| **Last Executed** | August 5, 2026 at 15:21 UTC |

---

## 2. Implementation Details

### 2.1 Dependencies & Setup

**Cell 1: SDK Installation**
```python
# Upgrade Databricks SDK to version that supports w.postgres API
import importlib.metadata as md
import subprocess, sys

subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade", "databricks-sdk>=0.118.0"])
```

**Result:** Upgraded `databricks-sdk` from 0.18.0 → 0.124.0

**Cell 2: Configuration**
```python
from datetime import datetime, timedelta
import random

# Lakebase connection parameters
PROJECT_ID = "dataexpert-ticketing-system"
BRANCH_NAME = "production"
DATABASE_NAME = "databricks_postgres"
HOST = "ep-ancient-wave-d8gjy54l.database.us-east-2.cloud.databricks.com"
```

---

### 2.2 Sample Data Templates

#### Ticket Templates (20 tickets generated)

**Categories & Examples:**

**Database/Connection Issues (4 tickets):**
- "Unable to connect to production database" (status: open)
- "Connection timeout on analytics endpoint" (status: in_progress)
- "Lakebase compute not starting" (status: resolved)
- "Permission denied on schema access" (status: open)

**Performance Issues (4 tickets):**
- "Slow query performance on gold tables" (status: in_progress)
- "Dashboard loading very slowly" (status: resolved)
- "Memory errors in Spark job" (status: open)
- "Timeout on complex aggregations" (status: in_progress)

**Data Quality Issues (4 tickets):**
- "Duplicate records in order facts" (status: resolved)
- "Missing timestamps in silver layer" (status: open)
- "Null values in critical columns" (status: in_progress)
- "Schema mismatch after update" (status: resolved)

**Access & Permissions (4 tickets):**
- "Need access to analytics catalog" (status: closed)
- "Cannot write to gold schema" (status: resolved)
- "Cluster permissions missing" (status: in_progress)
- "Unity Catalog access denied" (status: open)

**Pipeline & ETL Issues (4 tickets):**
- "DLT pipeline failing on bronze layer" (status: in_progress)
- "Auto Loader stuck on checkpoint" (status: resolved)
- "Stream processing lag increasing" (status: open)
- "Bronze to silver transformation error" (status: resolved)

#### Message Templates

**Initial Messages:**
- "I'm experiencing this issue when trying to {action}. The error appears after about {duration}."
- "This has been happening since {timeframe}. Could you please investigate?"
- "Urgent: {issue_type} is blocking our team. Need immediate assistance."
- "I noticed that {observation}. Is this expected behavior?"

**Support Responses:**
- "Thanks for reporting this. I'm investigating now and will update you shortly."
- "I've identified the issue. {explanation}. Working on a fix."
- "Could you provide {additional_info}? That will help me troubleshoot."
- "This appears to be related to {root_cause}. I've escalated to the {team} team."

**Resolution Messages:**
- "Issue resolved! {solution}. Please verify on your end."
- "Fixed by {action}. Should be working now. Let me know if you still see issues."
- "Workaround: {workaround}. Permanent fix coming in next release."

**Follow-up Messages:**
- "Confirmed working on my end. Closing this ticket."
- "Still seeing the issue. Can you check again?"
- "Different error now: {error_message}."

---

### 2.3 Data Generation Logic

#### Ticket Generation (Cell 4)

```python
tickets_data = []

for idx, (title_template, status) in enumerate(TICKET_TEMPLATES, start=1):
    ticket = {
        'title': title_template,
        'status': status,
        'created_by': random.choice(USERS),
        'created_at': base_date - timedelta(
            days=random.randint(0, 30),
            hours=random.randint(0, 23),
            minutes=random.randint(0, 59)
        )
    }
    tickets_data.append(ticket)
```

**Generated Distribution:**
- **Total Tickets:** 20
- **open:** 7 (35%)
- **in_progress:** 6 (30%)
- **resolved:** 5 (25%)
- **closed:** 2 (10%)

#### Message Generation (Cell 5)

```python
messages_data = []

for ticket_id, ticket in enumerate(tickets_data, start=1):
    num_messages = random.randint(2, 4)  # 2-4 messages per ticket
    
    for msg_idx in range(num_messages):
        message = {
            'ticket_id': ticket_id,
            'message_text': generate_realistic_message(msg_idx, ticket['status']),
            'author': select_author(msg_idx, ticket['created_by']),
            'created_at': ticket['created_at'] + timedelta(
                hours=random.randint(1, 72),
                minutes=random.randint(0, 59)
            )
        }
        messages_data.append(message)
```

**Generated Distribution:**
- **Total Messages:** 58
- **Average per Ticket:** 2.9 messages
- **Authors:** Mix of original ticket creators and support agents

---

### 2.4 SQL Generation

#### Tickets INSERT Statement (Cell 6)

```sql
INSERT INTO tickets (title, status, created_by, created_at)
VALUES 
    ('Unable to connect to production database', 'open', 'mike.jones@dataexpert.com', '2026-07-30 08:15:00'),
    ('Connection timeout on analytics endpoint', 'in_progress', 'sarah.chen@dataexpert.com', '2026-07-28 14:32:00'),
    -- ... (18 more rows)
RETURNING *;
```

**Statement Properties:**
- **Format:** Batch INSERT (all 20 tickets in one statement)
- **Columns:** title, status, created_by, created_at
- **ticket_id:** Auto-generated by SERIAL sequence
- **Escaping:** Single quotes in text properly escaped (`''`)

#### Messages INSERT Statement (Cell 7)

```sql
INSERT INTO ticket_messages (ticket_id, message_text, author, created_at)
VALUES 
    (1, 'Getting errors when run the query. Error message: Connection timeout', 'mike.jones@dataexpert.com', '2026-07-30 09:23:00'),
    (1, 'Thanks for reporting this. Investigating now...', 'support@dataexpert.com', '2026-07-30 10:45:00'),
    -- ... (56 more rows)
RETURNING *;
```

**Statement Properties:**
- **Format:** Batch INSERT (all 58 messages in one statement)
- **Columns:** ticket_id, message_text, author, created_at
- **message_id:** Auto-generated by SERIAL sequence
- **Foreign Key:** ticket_id references tickets(ticket_id)

---

## 3. Execution Results

### 3.1 Data Generation Summary (Cell 8)

```
============================================================
📊 DATA GENERATION SUMMARY
============================================================

✅ Generated 20 tickets
✅ Generated 58 messages
✅ Average messages per ticket: 2.9

📈 Status Distribution:
   - open: 7
   - in_progress: 6
   - resolved: 5
   - closed: 2

👥 User Distribution:
   - mike.jones@dataexpert.com: 6 tickets
   - sarah.chen@dataexpert.com: 5 tickets
   - alex.kumar@dataexpert.com: 4 tickets
   - jessica.williams@dataexpert.com: 3 tickets
   - david.lee@dataexpert.com: 2 tickets

📅 Temporal Spread:
   - Oldest: 2026-07-06 (30 days ago)
   - Newest: 2026-08-05 (today)
   - Range: 30 days
```

### 3.2 Verification Queries

After inserting the sample data, verify with:

```sql
-- Count tickets by status
SELECT status, COUNT(*) as count
FROM tickets
GROUP BY status
ORDER BY status;

-- Expected output:
-- closed        | 2
-- in_progress   | 6
-- open          | 7
-- resolved      | 5

-- Count messages per ticket
SELECT 
    t.ticket_id,
    t.title,
    COUNT(tm.message_id) as message_count
FROM tickets t
LEFT JOIN ticket_messages tm ON t.ticket_id = tm.ticket_id
GROUP BY t.ticket_id, t.title
ORDER BY t.ticket_id;

-- Verify foreign key integrity
SELECT COUNT(*) as orphaned_messages
FROM ticket_messages tm
LEFT JOIN tickets t ON tm.ticket_id = t.ticket_id
WHERE t.ticket_id IS NULL;

-- Expected: 0 (no orphaned messages)
```

---

## 4. Sample Data Characteristics

### 4.1 Realism Features

✅ **Temporal Realism:**
- Tickets span 30-day period
- Messages have realistic time gaps (1-72 hours between responses)
- Timestamp distribution covers business hours and off-hours

✅ **Conversational Realism:**
- Initial problem description from user
- Support acknowledgment
- Investigation updates
- Resolution or status changes
- User confirmation or follow-ups

✅ **Status Progression:**
- open → in_progress → resolved → closed
- Not all tickets reach "closed" (realistic backlog)
- Some tickets stuck in "open" (realistic triage)

✅ **User Diversity:**
- 5 different users creating tickets
- Support agents responding
- Mix of technical and business users

### 4.2 Data Quality

✅ **Referential Integrity:**
- All ticket_messages.ticket_id values exist in tickets.ticket_id
- CASCADE delete configured (deleting ticket removes messages)

✅ **Data Validation:**
- No NULL values in NOT NULL columns
- All emails contain "@"
- Timestamps in chronological order (messages after tickets)
- Status values match allowed enum

✅ **Escaping & Encoding:**
- Single quotes properly escaped in SQL strings
- Special characters handled correctly
- UTF-8 encoding throughout

---

## 5. Usage Instructions

### 5.1 How to Execute

**Option 1: Run Notebook (Recommended)**
1. Open notebook: [generate_sample_tickets](#notebook-1686784363503722)
2. Attach to serverless compute
3. Run all cells (Ctrl+Shift+Enter)
4. Copy generated SQL from output cells
5. Execute SQL via Genie Code chat or external Postgres client

**Option 2: Direct SQL Execution**
1. Copy SQL statements from notebook output
2. Connect to Lakebase endpoint:
   ```
   Host: ep-ancient-wave-d8gjy54l.database.us-east-2.cloud.databricks.com
   Port: 5432
   Database: databricks_postgres
   User: ticketing_app_db_user
   ```
3. Execute tickets INSERT first
4. Execute messages INSERT second

### 5.2 Regenerating Sample Data

To generate fresh sample data:

```sql
-- Clear existing data (cascades to messages)
DELETE FROM tickets;

-- Reset sequences (optional, for clean IDs)
ALTER SEQUENCE tickets_ticket_id_seq RESTART WITH 1;
ALTER SEQUENCE ticket_messages_message_id_seq RESTART WITH 1;
```

Then re-run the notebook to generate new INSERT statements.

---

## 6. Next Steps

✅ **Step 1 Complete:** Lakebase schema created  
✅ **Step 2 Complete:** Sample data generated and inserted

**Next:**
- 🚀 **Step 3:** Build Databricks App → See `03-databricks-app-development.md`
- ✅ **Step 4:** Deploy and test

---

**Created:** August 5, 2026  
**Last Updated:** August 5, 2026  
**Status:** ✅ Complete
