-- Roll back 012_registered_phone_imports.sql.
--
-- Run manually against the database before removing the migration from
-- backend/migrations; the startup runner never executes this file.

DROP INDEX IF EXISTS ix_registered_phone_imports_created_at;
DROP TABLE IF EXISTS registered_phone_imports;
