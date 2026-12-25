-- Preserve all code reservations while renaming the registry table.
BEGIN;

ALTER TABLE short_codes RENAME TO short_code_registry;
ALTER TABLE short_code_registry
    RENAME CONSTRAINT short_codes_pkey TO short_code_registry_pkey;
ALTER TABLE short_code_registry
    RENAME CONSTRAINT short_codes_length_check TO short_code_registry_length_check;
ALTER TABLE short_code_registry
    RENAME CONSTRAINT short_codes_current_link_check TO short_code_registry_current_link_check;

ALTER INDEX idx_short_code_current RENAME TO idx_short_code_registry_current;
ALTER INDEX idx_short_code_link RENAME TO idx_short_code_registry_link;

COMMIT;
