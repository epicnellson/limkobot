-- Remember the personal lookup that asked for a student ID so the answer can
-- be resumed once the ID is saved (e.g. "what class am I in?"). Also keep the
-- student's semester so a correction like "no, I am in semester 2" sticks.
--
-- Safe to run more than once. Applied automatically on startup by
-- app.bootstrap.ensure_schema_migrations.

ALTER TABLE students ADD COLUMN IF NOT EXISTS pending_intent VARCHAR(30);
ALTER TABLE students ADD COLUMN IF NOT EXISTS semester VARCHAR(10);
