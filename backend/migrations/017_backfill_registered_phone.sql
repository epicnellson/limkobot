-- Backfill registered_phone for existing students so OTP requests can be
-- limited to numbers already registered with the university.
--
-- A student row is legitimate when it was verified or moved past first-contact
-- ('new'). Rows still in 'new' were likely created by the previously
-- unauthenticated OTP endpoint and must stay blocked (registered_phone NULL).
-- Rows are skipped when another row already owns that registered_phone, or
-- when two eligible rows share the same phone_number (lowest id wins).
--
-- Idempotent and safe to replay: only NULL registered_phone values are set.

UPDATE students AS s
SET registered_phone = s.phone_number
WHERE s.registered_phone IS NULL
  AND s.phone_number IS NOT NULL
  AND (s.otp_verified = TRUE OR s.onboarding_state IS DISTINCT FROM 'new')
  AND NOT EXISTS (
      SELECT 1
      FROM students AS existing
      WHERE existing.registered_phone = s.phone_number
  )
  AND NOT EXISTS (
      SELECT 1
      FROM students AS dup
      WHERE dup.phone_number = s.phone_number
        AND dup.student_id <> s.student_id
        AND dup.registered_phone IS NULL
        AND (dup.otp_verified = TRUE OR dup.onboarding_state IS DISTINCT FROM 'new')
        AND dup.student_id < s.student_id
  );
