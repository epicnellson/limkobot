-- Persist student OTP verification and document requests (R1).
--
-- Before this migration the API kept both in process memory, so codes and
-- requests vanished on restart and a student token could 401 on another
-- worker. These tables give the REST surface the same durable backing as the
-- WhatsApp webhook.
--
-- Additive and safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.
--
-- ``document_requests`` also existed in an earlier prototype without
-- ``created_at`` (and with a nullable ``student_id`` / naive ``generated_at``),
-- so the table is repaired in place before its indexes are created. Each
-- repair is conditional so replaying this file never rewrites live values.

CREATE TABLE IF NOT EXISTS student_otps (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    code_hash VARCHAR(64) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    used BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_student_otps_student_created
    ON student_otps (student_id, created_at);

CREATE TABLE IF NOT EXISTS document_requests (
    request_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id UUID NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    doc_type VARCHAR(30) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    generated_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE document_requests
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();

ALTER TABLE document_requests
    ALTER COLUMN status SET DEFAULT 'pending';

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'document_requests'
          AND column_name = 'generated_at'
          AND data_type = 'timestamp without time zone'
    ) THEN
        ALTER TABLE document_requests
            ALTER COLUMN generated_at TYPE TIMESTAMPTZ
            USING generated_at AT TIME ZONE 'UTC';
    END IF;
END
$$;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'document_requests'
          AND column_name = 'student_id'
          AND is_nullable = 'YES'
    ) AND NOT EXISTS (
        SELECT 1 FROM document_requests WHERE student_id IS NULL
    ) THEN
        ALTER TABLE document_requests ALTER COLUMN student_id SET NOT NULL;
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS ix_document_requests_student_created
    ON document_requests (student_id, created_at);
