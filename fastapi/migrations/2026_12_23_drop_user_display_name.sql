-- Deploy the updated API first. Back up any display names you need to keep.
-- This permanently removes the column and leaves existing usernames unchanged.
BEGIN;

ALTER TABLE users DROP COLUMN IF EXISTS display_name;

COMMIT;

-- Verify that username remains and display_name is absent.
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = current_schema()
  AND table_name = 'users'
  AND column_name IN ('username', 'display_name');
