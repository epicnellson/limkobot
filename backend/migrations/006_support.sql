-- Human-support handoff (Postgres / Supabase).
--
-- A conversation moves between bot -> waiting -> assigned -> bot. While a
-- ticket is assigned to a staff member the bot stops replying so the staff
-- member can talk to the student directly from the dashboard. Tickets keep
-- their own lifecycle so the dashboard can show history.
--
-- Safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS support_state VARCHAR(20) NOT NULL DEFAULT 'bot';
ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS assigned_user_id UUID REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS support_requested_at TIMESTAMPTZ;
ALTER TABLE conversations
    ADD COLUMN IF NOT EXISTS support_resolved_at TIMESTAMPTZ;

ALTER TABLE messages
    ADD COLUMN IF NOT EXISTS sender_user_id UUID REFERENCES users(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS ix_conversations_support_state
    ON conversations (support_state);

CREATE TABLE IF NOT EXISTS support_tickets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL DEFAULT 'waiting',
    priority VARCHAR(20) NOT NULL DEFAULT 'normal',
    subject VARCHAR(255),
    assigned_user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    assigned_at TIMESTAMPTZ,
    resolved_at TIMESTAMPTZ,
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_support_tickets_status
    ON support_tickets (status);
CREATE INDEX IF NOT EXISTS ix_support_tickets_conversation
    ON support_tickets (conversation_id);
CREATE INDEX IF NOT EXISTS ix_support_tickets_user
    ON support_tickets (user_id);
