-- Run on an existing LoafLink database before using the updated QR routes.
BEGIN;

ALTER TABLE qrcodes ADD COLUMN IF NOT EXISTS qr_code_url TEXT;

-- Preserve existing tracking codes and any paths already assigned.
UPDATE qrcodes
SET qr_code_url = '/q/' || tracking_code
WHERE qr_code_url IS NULL;

ALTER TABLE qrcodes ALTER COLUMN qr_code_url SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS qrcodes_qr_code_url_key ON qrcodes (qr_code_url);
COMMENT ON COLUMN qrcodes.qr_code_url IS 'Public scan path including /q/, e.g. /q/qr123';

COMMIT;

SELECT qrcode_id, tracking_code, qr_code_url
FROM qrcodes
ORDER BY qrcode_id DESC
LIMIT 10;
