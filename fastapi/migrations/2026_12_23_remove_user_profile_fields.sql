-- Run after deploying the updated API. Back up any values you need first.
-- Dropping these columns permanently removes their contents.
BEGIN;

ALTER TABLE users
    DROP COLUMN IF EXISTS profile_picture,
    DROP COLUMN IF EXISTS pronouns;

COMMIT;

-- Review the remaining columns in the users table.
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = current_schema() AND table_name = 'users'
ORDER BY ordinal_position;
