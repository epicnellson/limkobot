-- Share the inbound rate-limit window across Render instances (R4).
--
-- The webhook limiter used to count messages in process memory, so a sender
-- could send N messages per instance per minute. Each accepted message is now
-- recorded here and every worker counts the same window.
--
-- Additive and safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

CREATE TABLE IF NOT EXISTS rate_limit_hits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sender VARCHAR(120) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_rate_limit_hits_sender_created
    ON rate_limit_hits (sender, created_at);
