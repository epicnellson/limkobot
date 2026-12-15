-- Repair schema drift for databases that recorded 007_identity_resolution.sql
-- before the students.semester column existed. Without this column every
-- Student query fails (UndefinedColumn), which silently pushed all personal
-- chat replies to the LLM instead of the class/timetable lookups.
--
-- Additive and safe to run more than once.

ALTER TABLE students ADD COLUMN IF NOT EXISTS semester VARCHAR(10);
ALTER TABLE students ADD COLUMN IF NOT EXISTS pending_intent VARCHAR(30);
