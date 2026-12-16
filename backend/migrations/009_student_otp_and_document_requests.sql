-- Persist student OTP verification and document requests (R1).
--
-- Before this migration the API kept both in process memory, so codes and
-- requests vanished on restart and a student token could 401 on another
-- worker. These tables give the REST surface the same durable backing as the
-- WhatsApp webhook.
--
-- Additive and safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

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

CREATE INDEX IF NOT EXISTS ix_document_requests_student_created
    ON document_requests (student_id, created_at);
