-- Roll back 011_jobs_and_identity.sql.
--
-- Run manually against the database before removing the migration from
-- backend/migrations; the startup runner never executes this file.

DROP INDEX IF EXISTS ux_students_registered_phone;
DROP INDEX IF EXISTS ux_students_wa_id;

ALTER TABLE students DROP COLUMN IF EXISTS wa_id;
ALTER TABLE students DROP COLUMN IF EXISTS registered_phone;

DROP TABLE IF EXISTS verification_locks;
DROP TABLE IF EXISTS whatsapp_verifications;
DROP TABLE IF EXISTS jobs;
DROP TABLE IF EXISTS inbound_messages;
