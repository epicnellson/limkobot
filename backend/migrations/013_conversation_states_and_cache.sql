-- Durable conversation state (Phase 2A) and a small generic JSON cache.

CREATE TABLE IF NOT EXISTS conversation_states (
    phone_number VARCHAR(32) PRIMARY KEY,
    state VARCHAR(32) NOT NULL DEFAULT 'new',
    data JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_activity_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NULL
);

CREATE INDEX IF NOT EXISTS ix_conversation_states_expires_at
    ON conversation_states (expires_at);

CREATE TABLE IF NOT EXISTS cache_entries (
    cache_key VARCHAR(512) PRIMARY KEY,
    value JSONB NOT NULL,
    expires_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_cache_entries_expires_at
    ON cache_entries (expires_at);
