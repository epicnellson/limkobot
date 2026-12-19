-- Rollback for 017_backfill_registered_phone.sql.
-- Clears only rows whose registered_phone equals their own phone_number; rows
-- whose number was imported independently are left untouched.

UPDATE students
SET registered_phone = NULL
WHERE registered_phone IS NOT NULL
  AND registered_phone = phone_number;
