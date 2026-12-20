-- Optimistic compare-and-set version for conversation state (Part D1).
-- Existing rows start at 0; every save/mutation increments the version so a
-- stale navigation write can be retried instead of clobbering a newer turn.

ALTER TABLE conversation_states
    ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 0;
