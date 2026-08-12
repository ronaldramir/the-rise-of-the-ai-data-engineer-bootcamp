-- ============================================================================
-- DataExpert Ticketing System - Database Schema (DDL)
-- ============================================================================
-- Project: DataExpert Ticketing System
-- Database: Lakebase Postgres 17
-- Author: ronaldramir@gmail.com
-- Date: August 5, 2026
-- Purpose: Complete schema definition for deployment and migrations
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. CREATE TABLES
-- ----------------------------------------------------------------------------

-- Table: tickets
-- Stores support ticket metadata
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id SERIAL PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    status VARCHAR(50) NOT NULL DEFAULT 'open',
    priority VARCHAR(20) NOT NULL DEFAULT 'medium',
    created_by VARCHAR(100) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

COMMENT ON TABLE tickets IS 'Support ticket metadata and status tracking';
COMMENT ON COLUMN tickets.ticket_id IS 'Unique ticket identifier (auto-increment)';
COMMENT ON COLUMN tickets.title IS 'Ticket subject or brief description';
COMMENT ON COLUMN tickets.status IS 'Current status: open, in_progress, resolved, closed';
COMMENT ON COLUMN tickets.priority IS 'Priority level: high, medium, low';
COMMENT ON COLUMN tickets.created_by IS 'Email address of ticket creator';
COMMENT ON COLUMN tickets.created_at IS 'Timestamp when ticket was created';

-- Table: ticket_messages
-- Stores conversation messages within tickets
CREATE TABLE IF NOT EXISTS ticket_messages (
    message_id SERIAL PRIMARY KEY,
    ticket_id INTEGER NOT NULL,
    message_text TEXT NOT NULL,
    author VARCHAR(100) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_ticket_id 
        FOREIGN KEY (ticket_id) 
        REFERENCES tickets(ticket_id) 
        ON DELETE CASCADE
);

COMMENT ON TABLE ticket_messages IS 'Conversation thread for each support ticket';
COMMENT ON COLUMN ticket_messages.message_id IS 'Unique message identifier (auto-increment)';
COMMENT ON COLUMN ticket_messages.ticket_id IS 'Foreign key reference to parent ticket';
COMMENT ON COLUMN ticket_messages.message_text IS 'Message content (unlimited length)';
COMMENT ON COLUMN ticket_messages.author IS 'Email address of message author';
COMMENT ON COLUMN ticket_messages.created_at IS 'Timestamp when message was posted';

-- ----------------------------------------------------------------------------
-- 2. CREATE INDEXES (for performance optimization)
-- ----------------------------------------------------------------------------

-- Index on ticket status for filtering
CREATE INDEX IF NOT EXISTS idx_tickets_status 
    ON tickets(status);

-- Index on ticket priority for filtering
CREATE INDEX IF NOT EXISTS idx_tickets_priority 
    ON tickets(priority);

-- Index on ticket creator for user-specific queries
CREATE INDEX IF NOT EXISTS idx_tickets_created_by 
    ON tickets(created_by);

-- Index on ticket_messages.ticket_id for efficient FK lookups
CREATE INDEX IF NOT EXISTS idx_messages_ticket_id 
    ON ticket_messages(ticket_id);

-- Index on message author for user-specific queries
CREATE INDEX IF NOT EXISTS idx_messages_author 
    ON ticket_messages(author);

-- Composite index for common dashboard queries
CREATE INDEX IF NOT EXISTS idx_tickets_status_priority 
    ON tickets(status, priority);

-- ----------------------------------------------------------------------------
-- 3. CREATE DATABASE USER (Application Service Account)
-- ----------------------------------------------------------------------------

-- Create dedicated user for Databricks App
-- NOTE: Replace '<secure-password>' with actual password stored in Databricks Secrets
CREATE USER ticketing_app_db_user WITH PASSWORD '<stored-in-databricks-secrets>';

-- Grant table-level permissions
GRANT SELECT, INSERT, UPDATE, DELETE ON tickets TO ticketing_app_db_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ticket_messages TO ticketing_app_db_user;

-- Grant sequence usage (required for SERIAL columns)
GRANT USAGE, SELECT ON SEQUENCE tickets_ticket_id_seq TO ticketing_app_db_user;
GRANT USAGE, SELECT ON SEQUENCE ticket_messages_message_id_seq TO ticketing_app_db_user;

-- ----------------------------------------------------------------------------
-- 4. VERIFICATION QUERIES (for post-deployment validation)
-- ----------------------------------------------------------------------------

-- Verify tables exist
SELECT 
    table_name, 
    table_type
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name IN ('tickets', 'ticket_messages')
ORDER BY table_name;

-- Verify foreign key constraint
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

-- Verify indexes
SELECT 
    schemaname,
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN ('tickets', 'ticket_messages')
ORDER BY tablename, indexname;

-- Verify user permissions
SELECT 
    grantee,
    table_name,
    privilege_type
FROM information_schema.table_privileges
WHERE grantee = 'ticketing_app_db_user'
  AND table_schema = 'public'
ORDER BY table_name, privilege_type;

-- ============================================================================
-- END OF SCHEMA
-- ============================================================================
