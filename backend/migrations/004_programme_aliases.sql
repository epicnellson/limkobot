-- Programme name/code bridge for timetable lookups (Postgres / Supabase).
--
-- Class lists spell programmes out ("Bachelor of Science ...") while department
-- timetables use short codes ("BICT1101F"). Rows are harvested from the uploaded
-- Academics documents so a saved programme name can resolve to its code.
--
-- Safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

CREATE TABLE IF NOT EXISTS programme_aliases (
    id UUID PRIMARY KEY,
    programme_code VARCHAR(80) NOT NULL,
    alias VARCHAR(200) NOT NULL,
    alias_key VARCHAR(200) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_programme_aliases_alias_key
    ON programme_aliases (alias_key);
CREATE UNIQUE INDEX IF NOT EXISTS uq_programme_alias
    ON programme_aliases (alias_key, programme_code);
