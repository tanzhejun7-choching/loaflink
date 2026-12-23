-- Run before deploying the new API so existing rows pass response validation.
BEGIN;

-- Restore the defaults only for retired design options.
UPDATE qrcodes
SET frame = CASE WHEN frame = 'cat' THEN 'none' ELSE frame END,
    corners = CASE WHEN corners = 'cat' THEN 'square' ELSE corners END,
    updated_at = CURRENT_TIMESTAMP
WHERE frame = 'cat' OR corners = 'cat';

UPDATE barcodes
SET frame = 'none', updated_at = CURRENT_TIMESTAMP
WHERE frame = 'cat';

-- Apply the same options as the request and response models.
ALTER TABLE qrcodes
    DROP CONSTRAINT IF EXISTS qrcodes_frame_check,
    DROP CONSTRAINT IF EXISTS qrcodes_corners_check,
    ADD CONSTRAINT qrcodes_frame_check CHECK (frame IN ('none', 'border')),
    ADD CONSTRAINT qrcodes_corners_check CHECK (corners IN ('square', 'round'));

ALTER TABLE barcodes
    DROP CONSTRAINT IF EXISTS barcodes_frame_check,
    ADD CONSTRAINT barcodes_frame_check CHECK (frame IN ('none', 'border'));

COMMIT;
