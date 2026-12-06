-- Timetable versioning columns (Postgres / Supabase).
--
-- academic_year / effective_from record which version a slot belongs to, and
-- is_active lets a new import supersede older rows without deleting history.
-- The unique index is widened with academic_year so several years can coexist.
--
-- Safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

ALTER TABLE timetable_slots
    ADD COLUMN IF NOT EXISTS academic_year VARCHAR(20);
ALTER TABLE timetable_slots
    ADD COLUMN IF NOT EXISTS effective_from DATE;
ALTER TABLE timetable_slots
    ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true;

-- Replace the pre-versioning unique key. The old key may exist either as a
-- constraint (fresh DB created by SQLAlchemy) or as a plain index (migration
-- 003), so drop both forms before recreating it with academic_year.
ALTER TABLE timetable_slots DROP CONSTRAINT IF EXISTS uq_timetable_slot;
DROP INDEX IF EXISTS uq_timetable_slot;

CREATE UNIQUE INDEX IF NOT EXISTS uq_timetable_slot
    ON timetable_slots (programme, semester, academic_year, day, time, course_name);

CREATE INDEX IF NOT EXISTS ix_timetable_slots_active
    ON timetable_slots (programme, is_active);
