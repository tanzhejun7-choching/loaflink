-- Run on an existing LoafLink database to add the barcode scan path.
BEGIN;

ALTER TABLE barcodes ADD COLUMN IF NOT EXISTS barcode_url TEXT;

-- Preserve existing tracking codes and any paths already assigned.
UPDATE barcodes
SET barcode_url = '/b/' || tracking_code
WHERE barcode_url IS NULL;

ALTER TABLE barcodes ALTER COLUMN barcode_url SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS barcodes_barcode_url_key ON barcodes (barcode_url);
COMMENT ON COLUMN barcodes.barcode_url IS 'Public scan path including /b/, e.g. /b/bar456';

COMMIT;

SELECT barcode_id, tracking_code, barcode_url
FROM barcodes
ORDER BY barcode_id DESC
LIMIT 10;
