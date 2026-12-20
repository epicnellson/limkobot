-- Rollback for 019_conversation_state_version.sql.

ALTER TABLE conversation_states
    DROP COLUMN IF EXISTS version;
