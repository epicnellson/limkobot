-- Additive first-contact onboarding columns for students (Postgres / Supabase).
--
-- id_number lets the bot answer personal questions ("what class am I in?").
-- onboarding_state tracks whether the bot has already asked for name + ID:
--   new | awaiting_identity | awaiting_name | complete | skipped
--
-- Safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

ALTER TABLE students ADD COLUMN IF NOT EXISTS id_number VARCHAR(50);
ALTER TABLE students ADD COLUMN IF NOT EXISTS onboarding_state VARCHAR(20) DEFAULT 'new';

CREATE INDEX IF NOT EXISTS ix_students_id_number ON students (id_number);
