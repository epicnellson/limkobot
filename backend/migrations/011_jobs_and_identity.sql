-- Durable webhook queue and verified student binding (Phase 1).
--
-- Inbound WhatsApp messages are recorded and turned into jobs in the same
-- transaction the webhook returns from, so a dropped background task or a
-- Render restart never loses a student's message. Verification attempts and
-- OTP locks live in tables so every instance enforces the same limits, and
-- students gain the registered phone (the source of truth for OTP delivery)
-- plus the WhatsApp number they verified from.
--
-- Additive and safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

CREATE TABLE IF NOT EXISTS inbound_messages (
    message_id VARCHAR(255) PRIMARY KEY,
    phone_number VARCHAR(32) NOT NULL,
    message_type VARCHAR(32) NOT NULL DEFAULT 'text',
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_inbound_messages_phone_received
    ON inbound_messages (phone_number, received_at);

CREATE TABLE IF NOT EXISTS jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind VARCHAR(40) NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    ordering_key VARCHAR(120),
    dedupe_key VARCHAR(255),
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    run_after TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_at TIMESTAMPTZ,
    locked_by VARCHAR(80),
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_jobs_dedupe_key
    ON jobs (dedupe_key) WHERE dedupe_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_jobs_claim
    ON jobs (status, run_after, created_at);

CREATE INDEX IF NOT EXISTS ix_jobs_ordering
    ON jobs (ordering_key, created_at) WHERE status IN ('pending', 'processing');

CREATE TABLE IF NOT EXISTS whatsapp_verifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    wa_id VARCHAR(32) NOT NULL,
    id_number VARCHAR(50) NOT NULL,
    code_hash VARCHAR(64) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    used BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_whatsapp_verifications_wa_created
    ON whatsapp_verifications (wa_id, created_at);

CREATE INDEX IF NOT EXISTS ix_whatsapp_verifications_id_created
    ON whatsapp_verifications (id_number, created_at);

CREATE TABLE IF NOT EXISTS verification_locks (
    scope VARCHAR(16) NOT NULL,
    lock_value VARCHAR(120) NOT NULL,
    locked_until TIMESTAMPTZ NOT NULL,
    reason VARCHAR(120),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (scope, lock_value)
);

ALTER TABLE students ADD COLUMN IF NOT EXISTS registered_phone VARCHAR(20);
ALTER TABLE students ADD COLUMN IF NOT EXISTS wa_id VARCHAR(32);

CREATE UNIQUE INDEX IF NOT EXISTS ux_students_wa_id
    ON students (wa_id) WHERE wa_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ux_students_registered_phone
    ON students (registered_phone) WHERE registered_phone IS NOT NULL;
