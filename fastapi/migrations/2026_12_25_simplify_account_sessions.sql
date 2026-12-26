-- Website sessions now use one fixed 30-day lifetime and no refresh token.
-- Run once against an existing database before deploying the updated API.
BEGIN;

ALTER TABLE account_sessions
    DROP CONSTRAINT IF EXISTS account_sessions_hash_key,
    DROP CONSTRAINT IF EXISTS account_sessions_hash_check,
    DROP CONSTRAINT IF EXISTS account_sessions_idle_check;

ALTER TABLE account_sessions
    DROP COLUMN IF EXISTS refresh_token_hash,
    DROP COLUMN IF EXISTS idle_expires_at;

COMMIT;
