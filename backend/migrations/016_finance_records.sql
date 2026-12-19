-- Finance records (Part B1): one row per student, admin-imported.

CREATE TABLE IF NOT EXISTS finance_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_id_number VARCHAR(50) NOT NULL UNIQUE,
    registered_phone VARCHAR(32) NULL,
    full_name VARCHAR(150) NULL,
    programme VARCHAR(150) NULL,
    level VARCHAR(50) NULL,
    semester VARCHAR(50) NULL,
    currency VARCHAR(8) NOT NULL DEFAULT 'NLE',
    amount_due NUMERIC(12, 2) NOT NULL DEFAULT 0,
    amount_paid NUMERIC(12, 2) NOT NULL DEFAULT 0,
    last_payment_date DATE NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_finance_records_registered_phone
    ON finance_records (registered_phone);
