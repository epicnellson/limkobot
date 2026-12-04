-- Structured department timetable slots (Postgres / Supabase).
--
-- Each row is one class cell from a timetable image. Structured columns are
-- best-effort OCR; `raw` keeps the original cell text so replies can fall back
-- to it and never answer with blanks.
--
-- Safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

CREATE TABLE IF NOT EXISTS timetable_slots (
    id UUID PRIMARY KEY,
    programme VARCHAR(80) NOT NULL,
    semester VARCHAR(20),
    day VARCHAR(12) NOT NULL,
    day_order INTEGER NOT NULL DEFAULT 0,
    time VARCHAR(20) NOT NULL,
    time_order INTEGER NOT NULL DEFAULT 0,
    course_code VARCHAR(40),
    course_name VARCHAR(200),
    room VARCHAR(80),
    lecturer VARCHAR(120),
    raw TEXT,
    source_file VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_timetable_slots_programme ON timetable_slots (programme);
CREATE UNIQUE INDEX IF NOT EXISTS uq_timetable_slot
    ON timetable_slots (programme, semester, day, time, course_name);
