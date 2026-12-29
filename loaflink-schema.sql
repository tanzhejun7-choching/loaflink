-- LoafLink PostgreSQL schema reset.
-- This permanently deletes all data in the 12 LoafLink tables listed below.
-- For existing databases, apply only the relevant scripts in fastapi/migrations/.
-- External foreign keys or other dependencies block the reset and preserve existing data.

BEGIN;

-- Remove dependent tables first, before replacing their referenced tables.
DROP TABLE IF EXISTS bulk_upload_rows;
DROP TABLE IF EXISTS bulk_jobs;
DROP TABLE IF EXISTS account_sessions;
DROP TABLE IF EXISTS app_tokens;
DROP TABLE IF EXISTS app_grants;
DROP TABLE IF EXISTS analytics;
DROP TABLE IF EXISTS barcodes;
DROP TABLE IF EXISTS qrcodes;
DROP TABLE IF EXISTS short_codes;
DROP TABLE IF EXISTS short_code_registry;
DROP TABLE IF EXISTS short_url_users;
DROP TABLE IF EXISTS short_urls;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    user_id SERIAL,
    username TEXT NOT NULL,
    email TEXT,
    hashed_password TEXT,
    password_reset_token_hash TEXT,
    password_reset_expires_at TIMESTAMPTZ,
    auth_provider TEXT,
    auth_provider_id TEXT,
    first_name TEXT CONSTRAINT users_first_name_length_check
        CHECK (char_length(first_name) <= 50),
    last_name TEXT CONSTRAINT users_last_name_length_check
        CHECK (char_length(last_name) <= 50),
    birthday DATE,
    nationality TEXT CONSTRAINT users_nationality_length_check
        CHECK (char_length(nationality) <= 80),
    bio TEXT CONSTRAINT users_bio_length_check
        CHECK (char_length(bio) <= 500),
    phone_number TEXT CONSTRAINT users_phone_number_length_check
        CHECK (char_length(phone_number) <= 15),
    website TEXT CONSTRAINT users_website_length_check
        CHECK (char_length(website) <= 255),
    location TEXT CONSTRAINT users_location_length_check
        CHECK (char_length(location) <= 120),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- PostgreSQL creates an index with the same name for each of these constraints.
    CONSTRAINT users_pkey PRIMARY KEY (user_id),
    CONSTRAINT users_username_key UNIQUE (username),
    CONSTRAINT users_email_key UNIQUE (email),
    CONSTRAINT users_auth_provider_key UNIQUE (auth_provider, auth_provider_id),
    CONSTRAINT users_password_reset_token_key UNIQUE (password_reset_token_hash),

    -- CHECK constraints validate credential values without creating indexes.
    CONSTRAINT users_auth_provider_pair_check CHECK ((auth_provider IS NULL) = (auth_provider_id IS NULL)),
    CONSTRAINT users_auth_provider_nonblank_check CHECK (auth_provider IS NULL OR BTRIM(auth_provider) <> ''),
    CONSTRAINT users_auth_provider_id_nonblank_check CHECK (auth_provider_id IS NULL OR BTRIM(auth_provider_id) <> ''),
    CONSTRAINT users_password_reset_pair_check CHECK (
        (password_reset_token_hash IS NULL) = (password_reset_expires_at IS NULL)
    ),
    CONSTRAINT users_password_reset_hash_check CHECK (
        password_reset_token_hash COLLATE "C" ~ '^[0-9a-f]{64}$'
    ),
    CONSTRAINT users_sign_in_method_check CHECK (hashed_password IS NOT NULL OR auth_provider IS NOT NULL)
);

CREATE TABLE short_urls (
    shortlink_id SERIAL,
    created_by_user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    original_url TEXT NOT NULL,
    short_code TEXT,
    short_link TEXT,
    domain TEXT CONSTRAINT short_urls_domain_length_check
        CHECK (char_length(domain) <= 253),
    path_style TEXT NOT NULL DEFAULT 'automatic' CONSTRAINT short_urls_path_style_length_check
        CHECK (char_length(path_style) <= 20),
    custom_path TEXT CONSTRAINT short_urls_custom_path_length_check
        CHECK (char_length(custom_path) <= 64),
    title TEXT CONSTRAINT short_urls_title_length_check
        CHECK (char_length(title) <= 80),
    copy_format TEXT NOT NULL DEFAULT 'link' CONSTRAINT short_urls_copy_format_length_check
        CHECK (char_length(copy_format) <= 20),
    upload_type TEXT NOT NULL DEFAULT 'single' CONSTRAINT short_urls_upload_type_check
        CHECK (upload_type IN ('single', 'batch')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT short_urls_pkey PRIMARY KEY (shortlink_id),

    CONSTRAINT short_urls_path_style_check CHECK (path_style IN ('automatic', 'title', 'destination', 'custom')),
    CONSTRAINT short_urls_custom_path_required_check CHECK (
        (path_style = 'custom' AND COALESCE(BTRIM(custom_path), '') <> '')
        OR (path_style <> 'custom' AND custom_path IS NULL)
    ),
    CONSTRAINT short_urls_copy_format_check CHECK (copy_format IN ('link', 'title-link'))
);

-- Deleting a short_urls row removes its account associations.
CREATE TABLE short_url_users (
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    shortlink_id INTEGER NOT NULL REFERENCES short_urls(shortlink_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT short_url_users_pkey PRIMARY KEY (user_id, shortlink_id)
);

-- List each user's newest owned or reused short links.
CREATE INDEX IF NOT EXISTS idx_short_url_users_user_date
    ON short_url_users (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_short_url_users_link
    ON short_url_users (shortlink_id, user_id);
-- Share one automatic short link globally for each exact saved destination.
CREATE UNIQUE INDEX IF NOT EXISTS idx_short_auto_dest
    ON short_urls (original_url) WHERE path_style = 'automatic';
-- Reuse an identical active customized configuration across accounts.
CREATE UNIQUE INDEX IF NOT EXISTS idx_short_custom_config
    ON short_urls (
        original_url,
        COALESCE(domain, ''),
        path_style,
        COALESCE(custom_path, ''),
        COALESCE(title, ''),
        copy_format
    ) WHERE path_style <> 'automatic' AND is_active;

-- Retain every assigned code. Deleting a link retires its code, then SET NULL preserves the reservation.
CREATE TABLE short_code_registry (
    shortlink_id INTEGER REFERENCES short_urls(shortlink_id) ON DELETE SET NULL,
    short_code TEXT,
    retired_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT short_code_registry_pkey PRIMARY KEY (short_code),
    CONSTRAINT short_code_registry_length_check CHECK (
        char_length(short_code) BETWEEN 1 AND 64 AND BTRIM(short_code) <> ''
    ),
    CONSTRAINT short_code_registry_current_link_check CHECK (retired_at IS NOT NULL OR shortlink_id IS NOT NULL)
);

-- Keep one current public code path on each short URL record.
CREATE UNIQUE INDEX IF NOT EXISTS idx_short_urls_short_code
    ON short_urls (short_code) WHERE short_code IS NOT NULL;

-- Allow one current public ending per link.
CREATE UNIQUE INDEX IF NOT EXISTS idx_short_code_registry_current
    ON short_code_registry (shortlink_id) WHERE retired_at IS NULL;

-- Find the short codes associated with a link.
CREATE INDEX IF NOT EXISTS idx_short_code_registry_link ON short_code_registry (shortlink_id);

CREATE TABLE qrcodes (
    qrcode_id SERIAL,
    user_id INTEGER NOT NULL CONSTRAINT qrcodes_user_id_fkey
        REFERENCES users(user_id),
    original_url TEXT NOT NULL,
    tracking_code TEXT NOT NULL CONSTRAINT qr_tracking_code_length_check
        CHECK (char_length(tracking_code) <= 64),
    qr_code_url TEXT NOT NULL UNIQUE,
    title TEXT CONSTRAINT qrcodes_title_length_check
        CHECK (char_length(title) <= 80),
    pattern TEXT NOT NULL DEFAULT 'square' CONSTRAINT qrcodes_pattern_length_check
        CHECK (char_length(pattern) <= 20),
    corners TEXT NOT NULL DEFAULT 'square' CONSTRAINT qrcodes_corners_length_check
        CHECK (char_length(corners) <= 20),
    color TEXT NOT NULL DEFAULT '#6b321d' CONSTRAINT qrcodes_color_length_check
        CHECK (char_length(color) <= 7),
    frame TEXT NOT NULL DEFAULT 'none' CONSTRAINT qrcodes_frame_length_check
        CHECK (char_length(frame) <= 20),
    caption TEXT NOT NULL DEFAULT 'none' CONSTRAINT qrcodes_caption_length_check
        CHECK (char_length(caption) <= 20),
    upload_type TEXT NOT NULL DEFAULT 'single' CONSTRAINT qrcodes_upload_type_check
        CHECK (upload_type IN ('single', 'batch')),
    qr_code_image TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT qrcodes_pkey PRIMARY KEY (qrcode_id),
    CONSTRAINT qr_tracking_code_key UNIQUE (tracking_code),

    CONSTRAINT qrcodes_pattern_check CHECK (pattern IN ('square', 'round', 'dot')),
    CONSTRAINT qrcodes_corners_check CHECK (corners IN ('square', 'round')),
    CONSTRAINT qrcodes_color_check CHECK (color IN ('#6b321d', '#007c70', '#c44412', '#175bc4', '#000000')),
    CONSTRAINT qrcodes_frame_check CHECK (frame IN ('none', 'border')),
    CONSTRAINT qrcodes_caption_check CHECK (caption IN ('none', 'text', 'pill', 'arrow'))
);

COMMENT ON COLUMN qrcodes.qr_code_url IS 'Public scan path including /q/, e.g. /q/qr123';

-- List a user's newest QR codes first.
CREATE INDEX IF NOT EXISTS idx_qr_owner_date
    ON qrcodes (user_id, created_at);

CREATE TABLE barcodes (
    barcode_id SERIAL,
    user_id INTEGER NOT NULL CONSTRAINT barcodes_user_id_fkey
        REFERENCES users(user_id),
    original_url TEXT NOT NULL,
    tracking_code TEXT NOT NULL CONSTRAINT bar_tracking_code_length_check
        CHECK (char_length(tracking_code) <= 64),
    barcode_url TEXT NOT NULL UNIQUE,
    title TEXT CONSTRAINT barcodes_title_length_check
        CHECK (char_length(title) <= 80),
    height TEXT NOT NULL DEFAULT 'standard' CONSTRAINT barcodes_height_length_check
        CHECK (char_length(height) <= 20),
    color TEXT NOT NULL DEFAULT '#000000' CONSTRAINT barcodes_color_length_check
        CHECK (char_length(color) <= 7),
    frame TEXT NOT NULL DEFAULT 'none' CONSTRAINT barcodes_frame_length_check
        CHECK (char_length(frame) <= 20),
    caption TEXT CONSTRAINT barcodes_caption_length_check
        CHECK (char_length(caption) <= 200),
    upload_type TEXT NOT NULL DEFAULT 'single' CONSTRAINT barcodes_upload_type_check
        CHECK (upload_type IN ('single', 'batch')),
    barcode_image TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT barcodes_pkey PRIMARY KEY (barcode_id),
    CONSTRAINT bar_tracking_code_key UNIQUE (tracking_code),

    CONSTRAINT barcodes_height_check CHECK (height IN ('short', 'standard', 'tall')),
    CONSTRAINT barcodes_color_check CHECK (color IN ('#6b321d', '#007c70', '#c44412', '#175bc4', '#000000')),
    CONSTRAINT barcodes_frame_check CHECK (frame IN ('none', 'border'))
);

COMMENT ON COLUMN barcodes.barcode_url IS 'Public scan path including /b/, e.g. /b/bar456';

-- List a user's newest barcodes first.
CREATE INDEX IF NOT EXISTS idx_bar_owner_date
    ON barcodes (user_id, created_at);

-- Deleting a short link, QR code, or barcode cascades to its analytics events.
CREATE TABLE analytics (
    event_id BIGSERIAL,
    shortlink_id INTEGER CONSTRAINT fk_analytics_click_to_short_url
        REFERENCES short_urls(shortlink_id) ON DELETE CASCADE,
    qrcode_id INTEGER CONSTRAINT fk_analytics_scan_to_qr_code
        REFERENCES qrcodes(qrcode_id) ON DELETE CASCADE,
    barcode_id INTEGER CONSTRAINT fk_analytics_scan_to_barcode
        REFERENCES barcodes(barcode_id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    event_date TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    referrer TEXT,
    browser TEXT,
    device_type TEXT CONSTRAINT analytics_device_type_check
        CHECK (device_type IN ('desktop', 'mobile', 'tablet', 'other')),
    CONSTRAINT analytics_pkey PRIMARY KEY (event_id),

    CONSTRAINT analytics_one_resource_check CHECK (num_nonnulls(shortlink_id, qrcode_id, barcode_id) = 1),
    CONSTRAINT analytics_event_type_check CHECK ((event_type = 'click' AND shortlink_id IS NOT NULL)
        OR (event_type = 'scan' AND shortlink_id IS NULL))
);

-- Find clicks for one short link within a date range.
CREATE INDEX IF NOT EXISTS idx_event_link_date
    ON analytics (shortlink_id, event_date)
    WHERE shortlink_id IS NOT NULL;
-- Find scans for one QR code within a date range.
CREATE INDEX IF NOT EXISTS idx_event_qr_date
    ON analytics (qrcode_id, event_date)
    WHERE qrcode_id IS NOT NULL;
-- Find scans for one barcode within a date range.
CREATE INDEX IF NOT EXISTS idx_event_bar_date
    ON analytics (barcode_id, event_date)
    WHERE barcode_id IS NOT NULL;

CREATE TABLE app_grants (
    grant_id SERIAL,
    user_id INTEGER NOT NULL CONSTRAINT app_grants_user_fkey
        REFERENCES users(user_id) ON DELETE CASCADE,
    app_key TEXT NOT NULL,
    scopes TEXT[] NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TIMESTAMPTZ,
    CONSTRAINT app_grants_pkey PRIMARY KEY (grant_id),
    CONSTRAINT app_grants_app_check CHECK (app_key IN ('browser_extension', 'zapier')),
    CONSTRAINT app_grants_scopes_check CHECK (
        cardinality(scopes) > 0
        AND scopes <@ ARRAY['short_links:create', 'qr_codes:create', 'barcodes:create']::TEXT[]
    ),
    CONSTRAINT app_grants_revoked_at_check CHECK (revoked_at >= created_at)
);

-- Allow one active connection per user and app while retaining revoked grants.
CREATE UNIQUE INDEX IF NOT EXISTS idx_app_active
    ON app_grants (user_id, app_key)
    WHERE revoked_at IS NULL;

-- Find all grants for the user during account deletion.
CREATE INDEX IF NOT EXISTS idx_grant_user
    ON app_grants (user_id);

CREATE TABLE app_tokens (
    token_id BIGSERIAL,
    grant_id INTEGER NOT NULL CONSTRAINT app_tokens_grant_fkey
        REFERENCES app_grants(grant_id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL,
    token_type TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    CONSTRAINT app_tokens_pkey PRIMARY KEY (token_id),
    CONSTRAINT app_token_hash_key UNIQUE (token_hash),
    CONSTRAINT app_tokens_hash_check CHECK (token_hash COLLATE "C" ~ '^[0-9a-f]{64}$'),
    CONSTRAINT app_tokens_type_check CHECK (token_type IN ('access', 'refresh')),
    CONSTRAINT app_tokens_expiry_check CHECK (expires_at > created_at),
    CONSTRAINT app_tokens_revoked_at_check CHECK (revoked_at >= created_at)
);

-- Find the tokens associated with a grant.
CREATE INDEX IF NOT EXISTS idx_token_grant
    ON app_tokens (grant_id);

CREATE TABLE account_sessions (
    session_id UUID,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT account_sessions_pkey PRIMARY KEY (session_id),
    CONSTRAINT account_sessions_expiry_check CHECK (expires_at > created_at)
);

-- Find credentials belonging to the same account.
CREATE INDEX IF NOT EXISTS idx_account_sessions_user ON account_sessions (user_id);

CREATE TABLE bulk_jobs (
    job_id UUID,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    output_type TEXT NOT NULL,
    batch_defaults JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'queued',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ,
    CONSTRAINT bulk_jobs_pkey PRIMARY KEY (job_id),
    CONSTRAINT bulk_job_request_key UNIQUE (user_id, idempotency_key),
    CONSTRAINT bulk_job_hash_check CHECK (request_hash COLLATE "C" ~ '^[0-9a-f]{64}$'),
    CONSTRAINT bulk_job_output_type_check CHECK (output_type IN ('short-links', 'qr-codes', 'barcodes')),
    CONSTRAINT bulk_job_defaults_check CHECK (jsonb_typeof(batch_defaults) = 'object'),
    CONSTRAINT bulk_job_status_check CHECK (status IN ('queued', 'processing', 'completed')),
    CONSTRAINT bulk_job_completion_check CHECK ((status = 'completed') = (completed_at IS NOT NULL))
);

CREATE TABLE bulk_upload_rows (
    job_id UUID REFERENCES bulk_jobs(job_id) ON DELETE CASCADE,
    row_number INTEGER,
    row_input JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    output_item_id INTEGER,
    output_url TEXT,
    error JSONB,
    CONSTRAINT bulk_upload_rows_pkey PRIMARY KEY (job_id, row_number),
    CONSTRAINT bulk_row_number_check CHECK (row_number > 0),
    CONSTRAINT bulk_row_input_check CHECK (jsonb_typeof(row_input) = 'object'),
    CONSTRAINT bulk_row_status_check CHECK (status IN ('queued', 'processing', 'created', 'reused', 'failed')),
    CONSTRAINT bulk_row_result_check CHECK (
        (status IN ('created', 'reused') AND output_item_id > 0 AND output_item_id IS NOT NULL AND output_url IS NOT NULL AND error IS NULL)
        OR (status = 'failed' AND output_item_id IS NULL AND output_url IS NULL AND error IS NOT NULL AND jsonb_typeof(error) = 'object')
        OR (status IN ('queued', 'processing') AND output_item_id IS NULL AND output_url IS NULL AND error IS NULL)
    )
);

-- List rows by status and aggregate progress for a batch.
CREATE INDEX IF NOT EXISTS idx_bulk_row_status ON bulk_upload_rows (job_id, status, row_number);

COMMIT;
