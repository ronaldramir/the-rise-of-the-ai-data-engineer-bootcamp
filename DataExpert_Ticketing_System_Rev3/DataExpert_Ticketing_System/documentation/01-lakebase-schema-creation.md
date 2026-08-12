# Day 1 Homework: Lakebase Schema Creation

**Project:** DataExpert Ticketing System  
**Date:** August 5, 2026  
**Author:** ronaldramir@gmail.com  
**Objective:** Create Lakebase Postgres database schema for support ticket management system

---

## 1. Project Creation

### 1.1 Create Lakebase Postgres Project

Using the Databricks Python SDK (`databricks-sdk >= 0.118.0`), created a new Lakebase Postgres project:

```python
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.postgres import Project, ProjectSpec

w = WorkspaceClient()

op = w.postgres.create_project(
    project=Project(spec=ProjectSpec(
        display_name="DataExpert Ticketing System",
        pg_version=17
    )),
    project_id="dataexpert-ticketing-system",
)

project = op.wait()  # Blocks until creation completes
```

**Auto-created resources:**
- **Branch:** `production`
- **Endpoint:** `primary` (1 CU min/max, scale-to-zero enabled)
- **Database:** `databricks_postgres`

### 1.2 Project Details

| Property | Value |
|----------|-------|
| Project ID | `dataexpert-ticketing-system` |
| Display Name | DataExpert Ticketing System |
| Postgres Version | 17 |
| Branch | `production` |
| Database | `databricks_postgres` |
| Endpoint Host | `ep-ancient-wave-d8gjy54l.database.us-east-2.cloud.databricks.com` |
| Endpoint State | ACTIVE |

---

## 2. Schema Design

### 2.1 Entity-Relationship Diagram

```
┌─────────────────────┐
│      tickets        │
├─────────────────────┤
│ ticket_id (PK)      │
│ title               │
│ status              │
│ created_by          │
│ created_at          │
└─────────────────────┘
          │
          │ 1:N
          │
          ▼
┌─────────────────────┐
│  ticket_messages    │
├─────────────────────┤
│ message_id (PK)     │
│ ticket_id (FK)      │
│ message_text        │
│ author              │
│ created_at          │
└─────────────────────┘
```

### 2.2 Table Specifications

#### Table: `tickets`

Stores support ticket metadata.

| Column | Data Type | Constraints | Default | Description |
|--------|-----------|-------------|---------|-------------|
| `ticket_id` | INTEGER | PRIMARY KEY, AUTO INCREMENT | `nextval()` | Unique ticket identifier |
| `title` | VARCHAR(255) | NOT NULL | - | Ticket subject/title |
| `status` | VARCHAR(50) | NOT NULL | `'open'` | Current status (open, in_progress, resolved) |
| `priority` | VARCHAR(20) | NOT NULL | `'medium'` | Ticket priority (high, medium, low) |
| `created_by` | VARCHAR(100) | NOT NULL | - | Email of ticket creator |
| `created_at` | TIMESTAMP | NOT NULL | `CURRENT_TIMESTAMP` | Ticket creation timestamp |

#### Table: `ticket_messages`

Stores conversation messages within tickets.

| Column | Data Type | Constraints | Default | Description |
|--------|-----------|-------------|---------|-------------|
| `message_id` | INTEGER | PRIMARY KEY, AUTO INCREMENT | `nextval()` | Unique message identifier |
| `ticket_id` | INTEGER | NOT NULL, FOREIGN KEY | - | References tickets(ticket_id) |
| `message_text` | TEXT | NOT NULL | - | Message content |
| `author` | VARCHAR(100) | NOT NULL | - | Email of message author |
| `created_at` | TIMESTAMP | NOT NULL | `CURRENT_TIMESTAMP` | Message creation timestamp |

**Foreign Key Constraint:**
- `ticket_messages.ticket_id` → `tickets.ticket_id` (ON DELETE CASCADE)

---

## 3. Database Implementation

### 3.1 Create Tables

#### Create `tickets` table:

```sql
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id SERIAL PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'open',
    created_by VARCHAR(100) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

#### Create `ticket_messages` table:

```sql
CREATE TABLE IF NOT EXISTS ticket_messages (
    message_id SERIAL PRIMARY KEY,
    ticket_id INTEGER NOT NULL,
    message_text TEXT NOT NULL,
    author VARCHAR(100) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (ticket_id) REFERENCES tickets(ticket_id) ON DELETE CASCADE
);
```

### 3.2 Execution Results

**Tables created successfully:**

✅ `tickets` table:
- PRIMARY KEY: `ticket_id` (SERIAL)
- Default status: `'open'`
- Timestamp auto-generated on insertion

✅ `ticket_messages` table:
- PRIMARY KEY: `message_id` (SERIAL)
- FOREIGN KEY: `ticket_id` → `tickets(ticket_id)` with CASCADE deletion
- Timestamp auto-generated on insertion

**Verification Query:**

```sql
-- List all tables in current database
SELECT table_name 
FROM information_schema.tables 
WHERE table_schema = 'public' 
  AND table_type = 'BASE TABLE';

-- Expected output:
-- tickets
-- ticket_messages
```

---

## 4. Database User Management

### 4.1 Create Dedicated Application User

For production security, created a dedicated database user with limited privileges:

```sql
-- Create user for the Databricks App
CREATE USER ticketing_app_db_user WITH PASSWORD '<stored-in-databricks-secrets>';

-- Grant permissions on tables
GRANT SELECT, INSERT, UPDATE, DELETE ON tickets TO ticketing_app_db_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ticket_messages TO ticketing_app_db_user;

-- Grant sequence usage (for SERIAL columns)
GRANT USAGE, SELECT ON SEQUENCE tickets_ticket_id_seq TO ticketing_app_db_user;
GRANT USAGE, SELECT ON SEQUENCE ticket_messages_message_id_seq TO ticketing_app_db_user;
```

**Security Best Practices Applied:**
- ✅ Dedicated user (not using root/admin account)
- ✅ Principle of least privilege (only necessary permissions)
- ✅ Password stored in environment variables (not hardcoded)
- ✅ SSL/TLS connection required (`sslmode=require`)

---

## 5. Schema Validation

### 5.1 Verify Schema Integrity

```sql
-- Check tickets table structure
SELECT 
    column_name, 
    data_type, 
    is_nullable, 
    column_default
FROM information_schema.columns
WHERE table_name = 'tickets'
ORDER BY ordinal_position;

-- Check foreign key constraints
SELECT
    tc.constraint_name,
    tc.table_name,
    kcu.column_name,
    ccu.table_name AS foreign_table_name,
    ccu.column_name AS foreign_column_name,
    rc.delete_rule
FROM information_schema.table_constraints AS tc
JOIN information_schema.key_column_usage AS kcu
    ON tc.constraint_name = kcu.constraint_name
JOIN information_schema.constraint_column_usage AS ccu
    ON ccu.constraint_name = tc.constraint_name
JOIN information_schema.referential_constraints AS rc
    ON tc.constraint_name = rc.constraint_name
WHERE tc.constraint_type = 'FOREIGN KEY'
  AND tc.table_name = 'ticket_messages';
```

**Expected Output:**

| constraint_name | table_name | column_name | foreign_table_name | foreign_column_name | delete_rule |
|----------------|------------|-------------|-------------------|-------------------|-------------|
| ticket_messages_ticket_id_fkey | ticket_messages | ticket_id | tickets | ticket_id | CASCADE |

---

## 6. Next Steps

With the schema created and validated:

✅ **Step 1 Complete:** Lakebase Postgres database schema ready

**Next:**
- 📝 **Step 2:** Generate sample data → See `02-sample-data-generation.md`
- 🚀 **Step 3:** Build Databricks App → See `03-databricks-app-development.md`
- ✅ **Step 4:** Deploy and test

---

**Created:** August 5, 2026  
**Last Updated:** August 5, 2026  
**Status:** ✅ Complete
