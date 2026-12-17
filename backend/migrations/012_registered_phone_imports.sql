-- Audit log for registrar roster imports that populate students.registered_phone.

CREATE TABLE IF NOT EXISTS registered_phone_imports (
    id UUID PRIMARY KEY,
    imported_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    filename VARCHAR(255) NOT NULL DEFAULT '',
    dry_run BOOLEAN NOT NULL DEFAULT FALSE,
    total_rows INTEGER NOT NULL DEFAULT 0,
    matched INTEGER NOT NULL DEFAULT 0,
    updated INTEGER NOT NULL DEFAULT 0,
    created INTEGER NOT NULL DEFAULT 0,
    unchanged INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    conflicts INTEGER NOT NULL DEFAULT 0,
    report JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_registered_phone_imports_created_at
    ON registered_phone_imports (created_at DESC);
