-- Merge legacy barcode text and styles into one optional caption.
BEGIN;

-- Allow free text before copying any existing captions.
ALTER TABLE barcodes
    DROP CONSTRAINT IF EXISTS barcodes_caption_check,
    DROP CONSTRAINT IF EXISTS barcodes_caption_length_check,
    ALTER COLUMN caption DROP DEFAULT,
    ALTER COLUMN caption DROP NOT NULL;

-- Only convert legacy rows once. A later caption may literally say "none".
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_attribute
        WHERE attrelid = 'barcodes'::regclass
          AND attname = 'custom_caption' AND NOT attisdropped
    ) THEN
        UPDATE barcodes
        SET caption = CASE
            WHEN btrim(custom_caption) <> '' THEN custom_caption
            WHEN caption = 'none' THEN NULL
            WHEN caption IN ('text', 'pill', 'arrow') THEN 'Scan me'
            ELSE caption
        END;

        ALTER TABLE barcodes DROP COLUMN custom_caption;
    END IF;
END;
$$;

ALTER TABLE barcodes ADD CONSTRAINT barcodes_caption_length_check
    CHECK (char_length(caption) <= 200);

COMMIT;

-- Review the saved text after migration.
SELECT barcode_id, caption FROM barcodes ORDER BY barcode_id DESC LIMIT 10;
