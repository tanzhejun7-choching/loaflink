# LoafLink Database Schema

This reference describes the [PostgreSQL schema](loaflink-schema.sql) and how the current [short link](fastapi/loaflink_api/routers/shorturl.py), [QR code](fastapi/loaflink_api/routers/qrcode.py), and [barcode](fastapi/loaflink_api/routers/barcode.py) routes use it. The [API documentation](loaflink-api.md) also covers planned features.

## Short links, QR codes and barcodes at a glance

Use an internal ID to read a saved record while signed in. Open the saved public path to visit its destination. Only a successful redirect adds an event.

| Operation | Example request | Database lookup or write | Analytics |
|---|---|---|---|
| Create or reuse a short link | `POST /short-links/create` | Save or reuse `short_urls` and the current `short_code_registry` entry. Add the caller to `short_url_users`. | No click |
| Read a short link | `GET /short-links/42/read` | Match `shortlink_id = 42` and the caller’s association. | Read shared `clicks` |
| Delete a custom short link | `DELETE /short-links/42/delete` | Require `created_by_user_id = caller`; retire its code, then delete the link. | Click rows cascade on delete |
| Follow a short link | `GET /about-us` | Find the current `short_code_registry.short_code = 'about-us'` and its destination. | One `click` for link 42 |
| Create or reuse a QR code | `POST /qr-codes/create` | Find a matching usable record for the caller or insert into `qrcodes`. | Read `scans` |
| Read a QR code | `GET /qr-codes/57` | Match `qrcode_id = 57` and the caller’s `user_id`. | Read `scans` |
| Delete a QR code | `DELETE /qr-codes/57/delete` | Match `qrcode_id = 57` and the caller’s `user_id`, then delete it. | Scan rows cascade on delete |
| Open a QR code | `GET /q/qr123` | Find `qrcodes.qr_code_url = '/q/qr123'`. | One `scan` for QR code 57 |
| Create or reuse a barcode | `POST /barcode/create` | Save or reuse a barcode owned by the caller. | Read `scans` |
| Read a barcode | `GET /barcode/68` | Match `barcode_id = 68` and the caller’s `user_id`. | Read `scans` |
| Delete a barcode | `DELETE /barcode/68/delete` | Match `barcode_id = 68` and the caller’s `user_id`, then delete it. | Scan rows cascade on delete |
| Open a barcode | `GET /b/bar456` | Find `barcodes.barcode_url = '/b/bar456'`. | One `scan` for barcode 68 |

**Swagger examples**

For short-link read and delete, use `42` as `shortlink_id`; delete only succeeds for a custom link created by the caller. For QR and barcode read/delete, use the corresponding owned record ID. For public redirects, use `about-us` in `short_code`, `qr123` in the QR `tracking_code`, or `bar456` in the barcode `tracking_code`. Replace these examples with values from the creation response.

[Short link storage](#table-short_urls) · [Account associations](#table-short_url_users) · [Code reservations](#table-short_code_registry) · [QR storage and migration](#table-qrcodes) · [Barcode storage and migration](#table-barcodes) · [Analytics](#table-analytics)

## Entity Relationship Diagram

![LoafLink entity relationship diagram](loaflink-erd.svg)

The `...` row indicates additional columns shown in the [full ER diagram](loaflink-erd-full.svg). The `UK*` marker on `short_urls.short_code` means the unique index covers non-null codes. Each QR code and barcode has one owner. Short links can be shared through `short_url_users`. Each resource can have zero or more events. In `analytics`, each resource foreign key is individually optional, and `analytics_one_resource_check` requires exactly one of the three to be set on each row.

Each app grant belongs to one user. A grant can have multiple tokens over its lifetime. Users also own website sessions and bulk jobs. Password reset fields are part of `users`. Each bulk job has one or more source rows. Short code reservations can outlive a short link.

## Database Tables

---

### Table: **users**

**Purpose** — Stores LoafLink accounts, including sign-in details, profiles, preferences, and the current password reset credential.

[PUT /users/my-profile](loaflink-api.md#23-update-my-profile) accepts the eight fields from `first_name` through `location`. The [profile response](loaflink-api.md#22-get-my-profile) also includes `user_id`, `username` and `email`. Credentials and password reset data stay out of the response.

For an existing database, deploy the updated API first and back up any values you need to keep. The [account name migration](fastapi/migrations/2026_12_23_drop_user_display_name.sql) permanently removes the separate name column and preserves every username. The earlier [user profile migration](fastapi/migrations/2026_12_23_remove_user_profile_fields.sql) removes the two other retired profile columns independently.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| user_id | SERIAL | PRIMARY KEY | Permanent internal account identifier assigned at creation |
| username | TEXT | NOT NULL UNIQUE | Account name shown on the profile and used for local sign-in (e.g., `loaf-baker`). Read-only after registration. |
| email | TEXT | UNIQUE, nullable | Optional account email address (e.g., `baker@example.com`). Read-only after registration in this version. |
| hashed_password | TEXT |  | Password hash for accounts that use local sign-in |
| password_reset_token_hash | TEXT | Nullable, UNIQUE, 64 lowercase hex characters | Digest of the account’s current reset token |
| password_reset_expires_at | TIMESTAMPTZ | Nullable, paired with the reset token hash | When the current reset link expires |
| auth_provider | TEXT | Paired with `auth_provider_id` | `NULL` for local-only accounts or `google` for accounts linked to Google |
| auth_provider_id | TEXT | Unique with `auth_provider` | External account identifier. For Google, store the verified ID token’s `sub` as text (e.g., `10769150350006150715113082367`) |
| first_name | TEXT | Max 50 characters | Optional first name (e.g., `Alex`) |
| last_name | TEXT | Max 50 characters | Optional last name (e.g., `Chen`) |
| birthday | DATE |  | Optional birthday (e.g., `1995-06-15`) |
| nationality | TEXT | Max 80 characters | Optional nationality (e.g., `Canadian`) |
| bio | TEXT | Max 500 characters | Optional profile biography (e.g., `I bake sourdough on weekends.`) |
| phone_number | TEXT | Max 15 characters | Optional phone number stored as text (e.g., `+14165550100`) |
| website | TEXT | Max 255 characters | Optional website URL (e.g., `https://example.com`) |
| location | TEXT | Max 120 characters | Optional profile location (e.g., `Toronto, ON`) |
| is_active | BOOLEAN | NOT NULL DEFAULT TRUE | Whether the account is active |
| is_verified | BOOLEAN | NOT NULL DEFAULT FALSE | Whether to show the verified account badge |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the record was created |
| updated_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When a stored account value last changed, including profile, password, or password reset fields |

**Indexes:**
- UNIQUE INDEX `users_pkey` on `user_id`, created by the primary key constraint
  - **Use case**. Load an account by its internal ID, such as when opening the Account page.
- UNIQUE INDEX `users_username_key` on `username`, created by the username uniqueness constraint
  - **Use case**. Find the account during username-and-password sign-in and prevent duplicate usernames.
- UNIQUE INDEX `users_email_key` on `email`, created by the email uniqueness constraint
  - **Use case**. Find an account by email and prevent a second account from registering the same address.
- UNIQUE INDEX `users_auth_provider_key` on `(auth_provider, auth_provider_id)`, created by the provider identity uniqueness constraint
  - **Use case**. Find the linked account when a user signs in with Google and prevent the same Google identity from being linked to multiple accounts.

- UNIQUE INDEX `users_password_reset_token_key` on `password_reset_token_hash`, created by the uniqueness constraint
  - **Use case**. Find the account associated with a submitted reset token by its digest.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS users (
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
```

**Validation example:** An account with a password hash and both provider fields set to `NULL` passes the credential checks. Setting `auth_provider = 'google'` without an ID fails `users_auth_provider_pair_check`. Saving a reset token hash without an expiry fails `users_password_reset_pair_check`.

**Forgot Password Example**

1. Alex selects **Forgot Password**. FastAPI generates a random token and emails a reset link. It stores the token's digest in `password_reset_token_hash` and the link's expiry in `password_reset_expires_at`.
2. Alex opens the link and submits a new password. FastAPI checks that the token's digest matches and the link is still valid.
3. FastAPI saves the new password hash in `hashed_password` and clears both reset fields to `NULL` in the same transaction. Alex can now sign in with the new password, and the reset link can only be used once.

---

### Table: **short_urls**

**Purpose** — Stores the destination, sharing settings, and status for each short link.

For a link to `https://example.com/about`, the ending `about-us` produces the public code `about-us`. The path is independent of the creator’s username. The creation route writes the link, its code reservation and the creator’s association in one transaction.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| shortlink_id | SERIAL | PRIMARY KEY | Internal record identifier |
| created_by_user_id | INTEGER | NULL REFERENCES users(user_id) ON DELETE SET NULL | Account that first created this shared link record |
| original_url | TEXT | NOT NULL | Destination URL entered in the Create form (e.g., `https://example.com/my-website`) |
| short_code | TEXT | Nullable, unique when present | Current public code without the leading slash or product-name prefix, e.g. `about-us` |
| short_link | TEXT | Nullable in the reset SQL | Absolute URL built from `https://loaflinks.ca` or the supplied custom domain, e.g. `https://loaflinks.ca/about-us` |
| domain | TEXT | Max 253 characters | Optional requested domain from the designer (e.g., `loaf.example`) |
| path_style | TEXT | NOT NULL DEFAULT 'automatic', Max 20 characters | Link ending mode: `automatic`, `title`, `destination`, or `custom` |
| custom_path | TEXT | Max 64 characters | The API requires a nonblank ending for `custom`. Omit it or send `null` for all other styles. |
| title | TEXT | Max 80 characters | Optional link title for saved-resource history, sharing, and the title-based ending (e.g., `My Website`) |
| copy_format | TEXT | NOT NULL DEFAULT 'link', Max 20 characters | Sharing format: `link` or `title-link` |
| upload_type | TEXT | NOT NULL DEFAULT 'single', CHECK `single` or `batch` | Source of the first successful creation of this shared link record. Reuse keeps the saved value. |
| is_active | BOOLEAN | NOT NULL DEFAULT TRUE | Whether the resource is enabled |
| expires_at | TIMESTAMPTZ |  | Optional expiration time |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the record was created |
| updated_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the record was last updated |

**Creation and reuse**

| `path_style` | How the API chooses a new ending | When an active record is reused |
|---|---|---|
| `automatic` (default) | Seven random lowercase letters or digits | Same trimmed destination across accounts. The first saved settings and code are retained. |
| `title` | Lowercase slug from the title | Same destination, style, domain, custom path, title and copy format |
| `destination` | First hostname label after removing `www.` | Same six settings as `title`, with style `destination` |
| `custom` | Trimmed `custom_path` | Same six settings, including the requested ending |

The API accepts an absolute HTTP or HTTPS destination without embedded credentials. The optional `title`, `domain` and `custom_path` default to `null`. The default `copy_format` is `link`. Title and destination styles fall back to a random ending if the derived slug is empty.

**Storage limits and current differences**

- The create request limits titles to 64 characters. PostgreSQL and the detail response allow 80.
- The registry limits the code to 64 characters. New codes store only the ending; older prefixed values remain readable for compatibility.
- The [ORM model](fastapi/loaflink_api/models.py) declares `short_link` non-null and unique. The reset SQL allows nulls and only indexes `short_code` for uniqueness. New API records populate both fields.

**Indexes:**
- UNIQUE INDEX `short_urls_pkey` on `shortlink_id`, created by the primary key constraint
  - **Use case**. Open or update a saved short link by its internal record ID.
- UNIQUE INDEX `idx_short_urls_short_code` on non-null `short_code` values
- UNIQUE INDEX `idx_short_auto_dest` on `original_url` for automatic links, including inactive rows
  - **Use case**. Share one automatic short link for the same destination across all accounts.
- UNIQUE INDEX `idx_short_custom_config` on the exact customized settings for active links
  - **Use case**. Reuse an identical customized link across accounts while allowing different configurations.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS short_urls (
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
    upload_type TEXT NOT NULL DEFAULT 'single'
        CONSTRAINT short_urls_upload_type_check CHECK (upload_type IN ('single', 'batch')),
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

CREATE UNIQUE INDEX IF NOT EXISTS idx_short_urls_short_code
    ON short_urls (short_code) WHERE short_code IS NOT NULL;

-- Share one automatic link globally for each exact saved destination.
CREATE UNIQUE INDEX IF NOT EXISTS idx_short_auto_dest
    ON short_urls (original_url) WHERE path_style = 'automatic';
-- Reuse identical active customized link configurations globally.
CREATE UNIQUE INDEX IF NOT EXISTS idx_short_custom_config
    ON short_urls (
        original_url,
        COALESCE(domain, ''),
        path_style,
        COALESCE(custom_path, ''),
        COALESCE(title, ''),
        copy_format
    ) WHERE path_style <> 'automatic' AND is_active;
```

**Validation example:** With `path_style = 'custom'`, `custom_path = 'my-website'` passes the custom-path check. A missing or space-only path fails `short_urls_custom_path_required_check`.

---

### Table: **short_url_users**

**Purpose** — Records which accounts can read a shared short link. Clicks belong to the shared `shortlink_id`. Deleting the link cascades to these association rows; only the original creator may call the custom-link DELETE endpoint.

If user 3 creates link 42 and user 5 reuses it, `short_urls.created_by_user_id` stays 3. The association table contains `(3, 42)` and `(5, 42)`. Another request by user 5 reuses the same pair. Both users see the same URL and total clicks.

`GET /short-links/42/read` checks the caller’s association and returns the link’s `created_by_user_id`. A missing link or association returns `404`. Associated users can inspect inactive or expired links. `DELETE /short-links/42/delete` is limited to the original creator and custom links; it retires the current code before removing the shared link. The API returns `409` if the saved URL or current code is unavailable.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| user_id | INTEGER | NOT NULL REFERENCES users(user_id) ON DELETE CASCADE | Account associated with the link |
| shortlink_id | INTEGER | NOT NULL REFERENCES short_urls(shortlink_id) ON DELETE CASCADE | Shared link record |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When this account gained access to the link |

**Indexes:**
- UNIQUE INDEX `short_url_users_pkey` on `(user_id, shortlink_id)`
  - **Use case**. Prevent duplicate account-to-link associations.
- INDEX `idx_short_url_users_user_date` on `(user_id, created_at DESC)`
  - **Use case**. List a user’s newest saved links.
- INDEX `idx_short_url_users_link` on `(shortlink_id, user_id)`
  - **Use case**. Find all accounts associated with one shared link.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS short_url_users (
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    shortlink_id INTEGER NOT NULL REFERENCES short_urls(shortlink_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT short_url_users_pkey PRIMARY KEY (user_id, shortlink_id)
);

CREATE INDEX IF NOT EXISTS idx_short_url_users_user_date
    ON short_url_users (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_short_url_users_link
    ON short_url_users (shortlink_id, user_id);
```

---

### Table: **short_code_registry**

**Purpose** — Stores public short codes, identifies the link each current code opens, and reserves retired endings.

**How to read the rows** — An in-use code has a `shortlink_id` and `retired_at = NULL`, so it joins to its `short_urls` row. For example, `short_code = 'about-us'`, `shortlink_id = 42`, `retired_at = NULL` points to short URL 42. After that link is physically deleted, the same registry row remains with `shortlink_id = NULL` and `retired_at` set to the deletion time. The code remains reserved, but it no longer joins to `short_urls`.

To rename an existing database table without losing its rows, run [`2026_12_24_rename_short_codes_to_short_code_registry.sql`](fastapi/migrations/2026_12_24_rename_short_codes_to_short_code_registry.sql) once.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| shortlink_id | INTEGER | REFERENCES short_urls(shortlink_id) ON DELETE SET NULL, Required for current codes | Link record associated with the ending |
| short_code | TEXT | PRIMARY KEY, 1–64 characters | Reserved public code, e.g. `about-us`. Legacy rows may include the former `loaflink/` prefix. |
| retired_at | TIMESTAMPTZ | Nullable | When the address permanently stopped redirecting |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the ending was reserved |

**Indexes:**
- UNIQUE INDEX `short_code_registry_pkey` on `short_code`, created by the primary key
  - **Use case**. Prevent both current and retired endings from being assigned again.

- UNIQUE INDEX `idx_short_code_registry_current` on `shortlink_id` for current codes
  - **Use case**. Find a link’s current public address and enforce at most one current code per link.
- INDEX `idx_short_code_registry_link` on `shortlink_id`
  - **Use case**. Find current and retired codes tied to a link when permanently deleting the link.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS short_code_registry (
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

-- Allow one current public ending per link.
CREATE UNIQUE INDEX IF NOT EXISTS idx_short_code_registry_current
    ON short_code_registry (shortlink_id) WHERE retired_at IS NULL;

-- Find the short codes associated with a link.
CREATE INDEX IF NOT EXISTS idx_short_code_registry_link ON short_code_registry (shortlink_id);
```

**Current codes and redirect lookup**

- A row with `retired_at IS NULL` is current. The partial unique index permits at most one current code per link. The primary key keeps retired codes reserved.
- The detail route reads `short_urls.short_code` and falls back to the current registry entry when the field is empty. It removes the former `loaflink/` prefix from legacy values in the response.
- The public route looks up the full code in `short_code_registry`, then tries the legacy ending. It filters out retired rows, so a retired-only match currently returns `404`. The API proposal calls for `410` for retired codes. An inactive or expired destination already returns `410`.

---

### Table: **qrcodes**

**Purpose** — Stores QR code destinations, tracking codes, public scan paths, and design settings.

**One QR code from creation to scan**

Suppose user 3 saves a QR code for `https://example.com/about`. The example uses the same short sample code as the ER diagrams. The current generator produces seven lowercase letters or digits.

| Value | Source | How it is used |
|---|---|---|
| `qrcode_id = 57` | PostgreSQL assigns the primary key. | The owner reads the record with `GET /qr-codes/57`. |
| `user_id = 3` | The authenticated account supplies the owner ID. | The detail query matches both ID and owner. |
| `tracking_code = 'qr123'` | The server allocates a unique code. | This is the value to enter in Swagger’s public route parameter. |
| `qr_code_url = '/q/qr123'` | The server saves the path once when inserting the row. | POST and GET return the stored path. Opening it triggers a scan. |
| `original_url = 'https://example.com/about'` | The user supplies the destination. | The redirect returns this URL in the `Location` header. |
| `scans = 0` | The API counts matching `analytics` rows. | A successful public redirect adds one event. The next detail request shows `1`. |

The create and detail response includes `upload_type` (`single` or `batch`), matching the first successful creation path of the saved row.

**Creation and reuse**

- `POST /qr-codes/create` requires an authenticated account. The only required request field is `original_url`. The API trims it, checks for HTTP or HTTPS and a hostname, and rejects embedded credentials and unknown fields.
- The title may be omitted or `null`. Omitted design settings use the defaults below. Explicit `null` is invalid for design settings.
- Reuse requires the same `user_id`, `original_url`, `title`, `pattern`, `corners`, `color`, `frame` and `caption`. The API chooses the highest matching `qrcode_id` with `is_active = TRUE` and no expiry or a future expiry. Reuse keeps the ID, code, path, creation time and scan history.
- `upload_type` records whether this row was first created through the single-create endpoint or Bulk Upload. Reusing a row preserves its original value.
- A different owner or design gets a separate row and scan history. The API checks up to ten candidate codes. Database uniqueness applies to the code and path individually. The reuse check is application logic, so concurrent requests can still create matching designs.

**Reading and redirecting**

- `GET /qr-codes/{qrcode_id}` takes a positive integer and returns the saved settings, status, timestamps and all-time scan total. An unknown ID or a record owned by another user returns `404`. The owner can still inspect an inactive or expired record.
- `GET /q/{tracking_code}` is public. The router matches the path against `qrcodes.qr_code_url`. Unknown paths return `404`. Disabled records and records with `expires_at <= now` return `410`. Neither response adds an analytics row.
- `DELETE /qr-codes/{qrcode_id}/delete` requires the authenticated owner. Deleting the QR row cascades to its `analytics` scan events. The tracking code is not held in a separate reservation table, so deleting the row makes that unique value available again.
- A successful redirect commits one `scan` event for the matching `qrcode_id` and returns `302 Found` with `Cache-Control: no-store`. Register this route before the catch-all short link route in [main.py](fastapi/loaflink_api/main.py).
- Image rendering is pending. The saved path identifies the scan endpoint. To render a QR image, resolve it against the public host, for example `https://loaf.example/q/qr123`. Keep the host out of the stored path so local development URLs stay out of production records.

**Upgrade an existing database**

1. In pgAdmin, open Query Tool for the database configured by `LOAFLINK_DATABASE_URL`.
2. Run the entire [QR path migration](fastapi/migrations/2026_12_23_add_qr_code_url.sql). It fills missing paths from existing tracking codes, preserves assigned paths and enforces uniqueness and non-null values. The [full schema reset](loaflink-schema.sql) deletes existing data.
3. Inspect the returned rows. For example, `tracking_code = 'qr123'` corresponds to `qr_code_url = '/q/qr123'`. The [public redirect](loaflink-api.md#43-redirect-from-a-qr-code) looks up this path and records scans by `qrcode_id`.

**Design values**

| Field | Default | Accepted values |
|---|---|---|
| `pattern` | `square` | `square`, `round`, `dot` |
| `corners` | `square` | `square`, `round` |
| `color` | `#6b321d` | `#6b321d`, `#007c70`, `#c44412`, `#175bc4`, `#000000` |
| `frame` | `none` | `none`, `border` |
| `caption` | `none` | `none`, `text`, `pill`, `arrow` |

**Columns**

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| qrcode_id | SERIAL | PRIMARY KEY | Internal record identifier |
| user_id | INTEGER | NOT NULL REFERENCES users(user_id) | Account that owns this resource |
| original_url | TEXT | NOT NULL | Destination URL entered in the Create form (e.g., `https://example.com/my-website`) |
| tracking_code | TEXT | NOT NULL UNIQUE, Max 64 characters | Public identifier assigned by the backend (e.g., `qr123`) |
| qr_code_url | TEXT | NOT NULL UNIQUE | Tracking path saved at creation (e.g., `/q/qr123`) |
| title | TEXT | Max 80 characters | Optional label for saved-resource history and Analytics (e.g., `My Website`) |
| pattern | TEXT | NOT NULL DEFAULT 'square', Max 20 characters | Module shape: `square`, `round`, or `dot` |
| corners | TEXT | NOT NULL DEFAULT 'square', Max 20 characters | Corner markers can be `square` or `round`. |
| color | TEXT | NOT NULL DEFAULT '#6b321d', Max 7 characters | Ink color from the designer palette (e.g., `#007c70` for Teal) |
| frame | TEXT | NOT NULL DEFAULT 'none', Max 20 characters | Frame style, either `none` or `border` |
| caption | TEXT | NOT NULL DEFAULT 'none', Max 20 characters | Caption style: `none`, `text`, `pill`, or `arrow` |
| qr_code_image | TEXT |  | Optional reference to a backend-rendered image (e.g., `qrcodes/abc123.png`) |
| upload_type | TEXT | NOT NULL DEFAULT 'single', CHECK `single` or `batch` | Whether this QR code row was first created singly or by Bulk Upload; reuse keeps its value. |
| is_active | BOOLEAN | NOT NULL DEFAULT TRUE | Whether the resource is enabled |
| expires_at | TIMESTAMPTZ |  | Optional expiration time |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the record was created |
| updated_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the record was last updated |

**Indexes:**
- UNIQUE INDEX `qrcodes_pkey` on `qrcode_id`, created by the primary key constraint
  - **Use case**. Load a saved QR code by its internal ID when opening its details.
- UNIQUE INDEX `qr_tracking_code_key` on `tracking_code`, created by the uniqueness constraint
  - **Use case**. Prevent two QR codes from sharing the same tracking code.
- UNIQUE INDEX `qrcodes_qr_code_url_key` on `qr_code_url` keeps each tracking path unique.
  - **Use case**. Look up the scanned QR code by its full request path (e.g., `/q/qr123`) before redirecting to `original_url`.
- INDEX `idx_qr_owner_date` on `(user_id, created_at)` for date sorting in saved-resource history
  - **Use case**. Show a user’s most recently created QR codes in saved-resource history.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS qrcodes (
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
    upload_type TEXT NOT NULL DEFAULT 'single'
        CONSTRAINT qrcodes_upload_type_check CHECK (upload_type IN ('single', 'batch')),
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
```

**Validation example:** With the other fields valid, `pattern = 'dot'` passes. `pattern = 'triangle'` fails `qrcodes_pattern_check`.

---

### Table: **barcodes**

**Purpose** — Stores barcode destinations, tracking codes, public scan paths, and design settings.

For an existing database, run the [barcode path migration](fastapi/migrations/2026_12_23_add_barcode_url.sql) in pgAdmin’s Query Tool. It fills missing paths from existing tracking codes and returns up to ten records for review.

The [barcode caption migration](fastapi/migrations/2026_12_23_drop_barcode_custom_caption.sql) copies nonblank custom text into `caption`, even when the old style was hidden. Without custom text, a hidden caption becomes `NULL` and a visible caption becomes `Scan me`. The migration removes the old style choices and the separate text column in one transaction.

The implemented barcode create (`POST /barcode/create`), detail (`GET /barcode/{barcode_id}`), delete (`DELETE /barcode/{barcode_id}/delete`) and public redirect endpoints save and use `/b/bar456` as `barcode_url` for `tracking_code = 'bar456'`. Deleting a barcode requires its owner and cascades to its scan events. Deletion removes the unique tracking-code value too, so a future generated code could reuse it. The image renderer is still planned and will encode the absolute scan URL.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| barcode_id | SERIAL | PRIMARY KEY | Internal record identifier |
| user_id | INTEGER | NOT NULL REFERENCES users(user_id) | Account that owns this resource |
| original_url | TEXT | NOT NULL | Destination URL entered in the Create form (e.g., `https://example.com/my-website`) |
| tracking_code | TEXT | NOT NULL UNIQUE, Max 64 characters | Public identifier assigned by the backend for the barcode tracking route (e.g., `bar456`) |
| barcode_url | TEXT | NOT NULL UNIQUE | Public scan path saved at creation (e.g., `/b/bar456`) |
| title | TEXT | Max 80 characters | Optional label for saved-resource history and Analytics (e.g., `My Website`) |
| height | TEXT | NOT NULL DEFAULT 'standard', Max 20 characters | Bar height: `short`, `standard`, or `tall` |
| color | TEXT | NOT NULL DEFAULT '#000000', Max 7 characters | Ink color from the designer palette (e.g., `#007c70` for Teal) |
| frame | TEXT | NOT NULL DEFAULT 'none', Max 20 characters | Frame style, either `none` or `border` |
| caption | TEXT | Nullable, max 200 characters | Text displayed with the barcode (e.g., `Scan for menu`). `NULL` hides it. |
| barcode_image | TEXT |  | Optional reference to a backend-rendered image (e.g., `barcodes/bar456.png`) |
| upload_type | TEXT | NOT NULL DEFAULT 'single', CHECK `single` or `batch` | Whether this barcode row was first created singly or by Bulk Upload; reuse keeps its value. |
| is_active | BOOLEAN | NOT NULL DEFAULT TRUE | Whether the resource is enabled |
| expires_at | TIMESTAMPTZ |  | Optional expiration time |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the record was created |
| updated_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the record was last updated |

**Indexes:**
- UNIQUE INDEX `barcodes_pkey` on `barcode_id`, created by the primary key constraint
  - **Use case**. Load a saved barcode by its internal ID when opening its details.
- UNIQUE INDEX `bar_tracking_code_key` on `tracking_code`, created by the uniqueness constraint
  - Prevent two barcodes from sharing the same tracking code.
- UNIQUE INDEX `barcodes_barcode_url_key` on `barcode_url` keeps each scan path unique and supports redirect lookups.
- INDEX `idx_bar_owner_date` on `(user_id, created_at)` for date sorting in saved-resource history
  - **Use case**. Show a user’s most recently created barcodes in saved-resource history.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS barcodes (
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
    upload_type TEXT NOT NULL DEFAULT 'single'
        CONSTRAINT barcodes_upload_type_check CHECK (upload_type IN ('single', 'batch')),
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
```

**Validation example** — With the other fields valid, `height = 'tall'` and `caption = 'Scan for menu'` pass. A 201-character caption fails `barcodes_caption_length_check`.

---

### Table: **analytics**

**Purpose** — Stores one event for each successful public redirect. It is the source of click and scan totals, trends, and source breakdowns.

The QR and short link detail routes count events across all dates. They do not write events. The following read-only query shows the QR record and its scan count in pgAdmin. Replace `3` and `57` with the owner and QR IDs from the same response. The left join keeps records with zero scans visible.

```sql
SELECT q.qrcode_id, q.user_id, q.tracking_code, q.qr_code_url,
       q.original_url, COUNT(a.event_id) AS scans
FROM qrcodes AS q
LEFT JOIN analytics AS a
    ON a.qrcode_id = q.qrcode_id AND a.event_type = 'scan'
WHERE q.user_id = 3 AND q.qrcode_id = 57
GROUP BY q.qrcode_id;
```

For shared short links, check the caller’s association before counting events. Filtering the association by `user_id` avoids multiplying each click by the number of linked accounts.

```sql
SELECT su.shortlink_id, su.short_code, su.short_link,
       su.original_url, COUNT(a.event_id) AS clicks
FROM short_urls AS su
JOIN short_url_users AS access_row
    ON access_row.shortlink_id = su.shortlink_id
LEFT JOIN analytics AS a
    ON a.shortlink_id = su.shortlink_id AND a.event_type = 'click'
WHERE access_row.user_id = 3 AND su.shortlink_id = 42
GROUP BY su.shortlink_id;
```

**Columns**

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| event_id | BIGSERIAL | PRIMARY KEY | Internal ID for each recorded click or scan |
| shortlink_id | INTEGER | REFERENCES short_urls(shortlink_id) ON DELETE CASCADE | Short link clicked, if applicable |
| qrcode_id | INTEGER | REFERENCES qrcodes(qrcode_id) ON DELETE CASCADE | QR code scanned, if applicable |
| barcode_id | INTEGER | REFERENCES barcodes(barcode_id) ON DELETE CASCADE | Barcode scanned, if applicable |
| event_type | TEXT | NOT NULL, Must match the linked resource | `click` for short links or `scan` for either code format |
| event_date | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | Timestamp of the recorded click or scan (e.g., `2026-11-28T19:30:00Z`) |
| referrer | TEXT |  | QR scans store the referring hostname when available. Short link clicks currently store the full `Referer` header. |
| browser | TEXT |  | Short link clicks currently store the raw `User-Agent` header. QR scans leave this field null. |
| device_type | TEXT | `desktop`, `mobile`, `tablet`, `other`, or `NULL` | Device category when known (e.g., `mobile`) |

**Indexes:**
- UNIQUE INDEX `analytics_pkey` on `event_id`, created by the primary key constraint
  - **Use case**. Find a specific analytics event by its ID, such as when investigating a reported click or scan.
- INDEX `idx_event_link_date` on `(shortlink_id, event_date)`, limited to short-link events
  - **Use case**. Count one link’s clicks over a date range or rank a user’s links by clicks in that period.
- INDEX `idx_event_qr_date` on `(qrcode_id, event_date)`, limited to QR code events
  - **Use case**. Count one QR code’s scans over a date range or rank a user’s QR codes by scans in that period.
- INDEX `idx_event_bar_date` on `(barcode_id, event_date)`, limited to barcode events
  - **Use case**. Count one barcode’s scans over a date range or rank a user’s barcodes by scans in that period.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS analytics (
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
```

**Validation example:** With an existing QR code, `qrcode_id = 42` and `event_type = 'scan'` pass when the other resource IDs are `NULL`. Setting two resource IDs fails `analytics_one_resource_check`. A QR event marked `click` fails `analytics_event_type_check`.

For visitor metadata, `device_type = 'mobile'` passes and `device_type = 'phone'` fails `analytics_device_type_check`. Use `NULL` when the device category is unknown.

**Dashboard queries**

| View | Data used |
|------|-----------|
| Overview totals and daily activity | Filter by short link association or QR and barcode ownership. Count events by format and `America/Toronto` calendar day within the requested range. |
| Saved-resource history counts | Count events for each accessible resource across all dates. Items without events return zero. |
| Resource counts | Count the user’s rows in `short_url_users`, `qrcodes` and `barcodes`, including resources with zero events. |
| Previous period | Run the same query for the preceding range of equal length. |
| Top links and codes | Group events in the selected period by resource and sort by event count. |
| Resource details | Filter by resource ID. Group events by day or by `referrer`, `browser`, and `device_type`. |

---

### Table: **app_grants**

**Purpose** — Records which LoafLink user authorized each app and what the app is allowed to do.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| grant_id | SERIAL | PRIMARY KEY | Internal ID for one authorization granted to an app |
| user_id | INTEGER | NOT NULL REFERENCES users(user_id) ON DELETE CASCADE | LoafLink user who authorized the app |
| app_key | TEXT | NOT NULL, Allowed app | Integration identifier (e.g., `browser_extension` or `zapier`) |
| scopes | TEXT[] | NOT NULL, At least one approved scope | Allowed creation actions (e.g., `short_links:create`, `qr_codes:create`, and `barcodes:create`) |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the user approved the connection |
| revoked_at | TIMESTAMPTZ | At or after creation when set | When access was revoked. `NULL` indicates an active grant |

**Indexes:**
- UNIQUE INDEX `app_grants_pkey` on `grant_id`, created by the primary key constraint
  - **Use case**. Check which authorization a token belongs to.
- UNIQUE INDEX `idx_app_active` on `(user_id, app_key)`, limited to active grants
  - **Use case**. List active connections for a user and prevent two active grants for the same app. A user can reconnect after revoking a grant.
- INDEX `idx_grant_user` on `user_id`
  - **Use case**. Find all grants for an account, including revoked grants, when deleting the account.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS app_grants (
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
```

**Validation example:** A Zapier grant with `short_links:create` passes. A Zapier grant with `barcodes:create` also passes. A grant with an unsupported scope fails `app_grants_scopes_check`. A second active Zapier grant for the same account fails `idx_app_active`.

---

### Table: **app_tokens**

**Purpose** — Tracks the API credentials issued under each app grant and when they expire or are revoked.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| token_id | BIGSERIAL | PRIMARY KEY | Internal record ID for an issued token |
| grant_id | INTEGER | NOT NULL REFERENCES app_grants(grant_id) ON DELETE CASCADE | Authorization under which the token was issued |
| token_hash | TEXT | NOT NULL UNIQUE, 64 lowercase hex characters | SHA-256 digest of a randomly generated LoafLink token |
| token_type | TEXT | NOT NULL, `access` or `refresh` | Access tokens call the API. Refresh tokens renew access |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the token was issued |
| expires_at | TIMESTAMPTZ | NOT NULL, After creation | When the token expires |
| revoked_at | TIMESTAMPTZ | At or after creation when set | When the token stopped being usable before expiry (e.g., during rotation) |

**Indexes:**
- UNIQUE INDEX `app_tokens_pkey` on `token_id`, created by the primary key constraint
  - **Use case**. Find a particular token record when investigating a failed or revoked connection.
- UNIQUE INDEX `app_token_hash_key` on `token_hash`, created by the uniqueness constraint
  - **Use case**. Look up an incoming token by its digest and prevent duplicate token records.
- INDEX `idx_token_grant` on `grant_id`
  - **Use case**. Find tokens issued for one authorization during token management or grant deletion.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS app_tokens (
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
```

**Validation example:** An access token that expires after its creation time passes the time check. A token with an expiry at or before its creation fails `app_tokens_expiry_check`. An expired token can remain in the table for bookkeeping. The API checks its expiry when it is used.

---

### Table: **account_sessions**

**Purpose** — Tracks website sign-ins so the API can enforce the 30-day session lifetime and revoke a session at logout.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| session_id | UUID | PRIMARY KEY | Identifier generated by the backend |
| user_id | INTEGER | NOT NULL REFERENCES users(user_id) ON DELETE CASCADE | LoafLink account |
| revoked_at | TIMESTAMPTZ | Nullable | When the session was invalidated |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When issued |
| expires_at | TIMESTAMPTZ | NOT NULL, after creation | Access-token and session expiry, 30 days after sign-in |

**Indexes:**
- UNIQUE INDEX `account_sessions_pkey` on `session_id`, created by the primary key
  - **Use case**. Identify a stored credential record.
- INDEX `idx_account_sessions_user` on `user_id`
  - **Use case**. Find sessions for an account.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS account_sessions (
    session_id UUID,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT account_sessions_pkey PRIMARY KEY (session_id),
    CONSTRAINT account_sessions_expiry_check CHECK (expires_at > created_at)
);

-- Find sessions belonging to the same account.
CREATE INDEX IF NOT EXISTS idx_account_sessions_user ON account_sessions (user_id);
```

**Validation example:** Website requests must fail when the session has been revoked or its 30-day expiration has passed.

**Existing database migration** — Run [`2026_12_25_simplify_account_sessions.sql`](fastapi/migrations/2026_12_25_simplify_account_sessions.sql) once before deploying the updated API. It removes the unused refresh-token and inactivity columns while preserving session records.

---

### Table: **bulk_jobs**

**Purpose** — Stores owned batch submissions and tracks whether their rows have finished processing.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| job_id | UUID | PRIMARY KEY | Public batch identifier returned by the API |
| user_id | INTEGER | NOT NULL REFERENCES users(user_id) ON DELETE CASCADE | Account that submitted the batch |
| idempotency_key | TEXT | NOT NULL, UNIQUE with user_id | Client retry key |
| request_hash | TEXT | NOT NULL, 64 lowercase hex characters | Digest of the normalized submission used to detect key reuse with a different request |
| output_type | TEXT | NOT NULL | Format this batch generates. One of `short-links`, `qr-codes`, or `barcodes` |
| batch_defaults | JSONB | NOT NULL DEFAULT empty object | Output settings used when a row leaves a setting blank (e.g., `{"path_style":"automatic"}`) |
| status | TEXT | NOT NULL DEFAULT queued | Whole-batch status. `queued` before processing starts, `processing` while the batch is underway, and `completed` once every row has a final result |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT CURRENT_TIMESTAMP | When the job was submitted |
| completed_at | TIMESTAMPTZ | Required for completed jobs | When all rows reached a final outcome |

**Indexes:**
- UNIQUE INDEX `bulk_jobs_pkey` on `job_id`, created by the primary key
  - **Use case**. Retrieve progress for a job.
- UNIQUE INDEX `bulk_job_request_key` on `(user_id, idempotency_key)`, created by the unique constraint
  - **Use case**. Find an existing submission when the same account retries.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS bulk_jobs (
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
```

**Validation example:** A second submission with the same account and key resolves to the existing batch. The API compares request digests before reusing it.

---

### Table: **bulk_upload_rows**

**Purpose** — Stores each source row and its processing outcome so progress and results survive a page refresh.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| job_id | UUID | PRIMARY KEY with row_number, REFERENCES bulk_jobs(job_id) ON DELETE CASCADE | Owning batch |
| row_number | INTEGER | PRIMARY KEY with job_id, positive | Original source row number returned as `row` |
| row_input | JSONB | NOT NULL, JSON object | Submitted job row values, including original_url and any per-row settings. These override matching bulk_jobs.batch_defaults during processing. |
| status | TEXT | NOT NULL DEFAULT queued | Queued, processing, created, reused, or failed |
| output_item_id | INTEGER | Required for created and reused | Internal ID of the generated or reused item. Depending on `output_type`, it identifies a `shortlink_id`, `qrcode_id`, or `barcode_id` |
| output_url | TEXT | Required for created and reused | Share address saved when the row succeeds. Short links use the returned short_link. QR codes and barcodes use the public origin plus the returned qr_code_url or barcode_url scan path. |
| error | JSONB | Required for failed | Error code and message returned for this row |

**Indexes:**
- UNIQUE INDEX `bulk_upload_rows_pkey` on `(job_id, row_number)`, created by the primary key
  - **Use case**. Preserve source order and give each source row one result.
- INDEX `idx_bulk_row_status` on `(job_id, status, row_number)`
  - **Use case**. Count outcomes and filter results, for example to list failed rows.

**SQL for creating the table:**

```sql
CREATE TABLE IF NOT EXISTS bulk_upload_rows (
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
```

**Validation example:** A failed row requires an error object. A created or reused row requires an output item ID and output URL.

**Example row** — Row 18 submits `{"original_url":"https://example.com/menu","title":"Menu","path_style":"title"}` as its `row_input`. If the batch creates short links and this row succeeds, `output_item_id = 42` identifies short link 42 in `short_urls`. The `output_url` is the address users can open, such as `https://loaflinks.ca/menu`.

`bulk_upload_rows.output_item_id` is a polymorphic link: `bulk_jobs.output_type` tells the application whether that ID belongs to `short_urls.shortlink_id`, `qrcodes.qrcode_id`, or `barcodes.barcode_id`. It is an application-level relationship and does not use a database foreign key.

---

## Key Relationships

**Relationship 1: User-to-Resource**

- A user can own many QR codes and barcodes through `user_id`. Short links use `short_url_users` for shared access.
- Saved-resource history can use `short_url_users.created_at` to show when the caller associated a link. The detail response uses `short_urls.created_at` for the original creation time.
- Deleting an account removes its link associations and clears its `created_by_user_id` references. Other accounts keep their associations. QR and barcode ownership foreign keys block account deletion while those resources reference the user.

**Relationship 2: Resource-to-Analytics**

- Each resource can have many analytics events. Every event references exactly one resource through a foreign key.
- Short links record clicks. QR codes and barcodes record scans when their tracking URLs are opened.
- Deactivating a resource preserves its related analytics rows. Permanent deletion removes them.

**Relationship 3: User-to-App Grant-to-Token**

- `app_grants.user_id` references `users.user_id`. A user can authorize multiple apps, with at most one active grant per app.
- `app_tokens.grant_id` references `app_grants.grant_id`. A grant can have multiple access and refresh tokens over time.
- Deleting a user cascades through their grants and tokens once any owned resources that block account deletion have been handled.

**Relationship 4: User-to-Website Session**

- `account_sessions.user_id` references `users.user_id`. Password and Google sign-in use the same session table.

**Relationship 5: User-to-Batch-to-Row**

- `bulk_jobs.user_id` references `users.user_id`. `bulk_upload_rows.job_id` references `bulk_jobs.job_id`.
- A row's result ID and URL are historical output values interpreted using the job's `output_type`. This lets batch results survive permanent deletion of a generated resource.

**Relationship 6: Short Code Reservations**

- **Automatic creation.** One automatic record per trimmed destination is shared globally. The API reuses active matches. An inactive row still occupies the unique index entry.
- **Custom creation.** Identical active configurations can be shared. A different available ending creates a separate link to the same destination while preserving the original link and its history.
- **Editing is pending.** Changing a shared row would affect every associated account. A future code change would need to retire the old reservation, reserve the new code and update both saved fields in one transaction while keeping the same `shortlink_id` and history.
- **Relationship.** `short_code_registry.shortlink_id` references `short_urls.shortlink_id`. A link can have at most one current code and multiple retired codes. A retired code can remain reserved after its link is deleted.

## Notes on Implementation

1. **Account and authentication**
   - Keep `user_id` fixed for the life of the account. Show `username` on the profile. The API treats `username` and `email` as read-only after registration.
   - Local-only accounts store a password hash and leave both provider fields `NULL`. For Google, set `auth_provider` to `google` and store the verified ID token’s `sub` in `auth_provider_id`. A Google-only account leaves `hashed_password` as `NULL`. An account with both credentials can use either sign-in method.
   - Access tokens identify an `account_sessions` row. Check token expiry, session expiry and revocation on authenticated requests. A session lasts 30 days or until logout; website activity does not extend the deadline.
   - An eligible account has at most one current reset link. A new request replaces both reset fields in `users`. Lock the account row and recheck the digest and expiry before changing the password. Clear both reset fields and revoke website sessions in the same transaction. A signed-in password change also clears pending reset credentials and revokes website sessions.
2. **Short-link customization**
   - [Short link creation](#table-short_urls) writes only the code ending to both `short_urls.short_code` and `short_code_registry.short_code`. `short_link` is an absolute URL built from the canonical `https://loaflinks.ca` origin or the supplied custom domain. Reuse rebuilds it from the saved code.
   - [Account associations](#table-short_url_users) control detail access. The [code registry](#table-short_code_registry) controls public routing. Before permanent deletion, the API retires the current code; `ON DELETE SET NULL` then clears its link ID while preserving the reservation.
3. **QR code and barcode generation**
   - QR and barcode creation and detail routes return their saved public paths. QR codes use `qr_code_url`; barcodes use `barcode_url`. Their delete routes require the owning user and cascade to the resource's analytics rows.
   - All three QR handlers use synchronous `def` with SQLAlchemy `Session`. Route parameters use one line each and four spaces of indentation. The create and detail handlers build their responses inline. Inside `db.execute()`, put `select()`, `.where()` and each filter on separate lines. Use `.scalar_one_or_none()` for a single record and `.scalar_one()` for a count.
   - Planned image rendering will encode the absolute tracking address and apply the saved design. QR codes use `caption` to style “Scan me” or hide it with `none`. Barcodes display the text in `caption` and omit it when the value is `NULL`.
4. **History and analytics**
   - Interpret Analytics date filters and daily totals in `America/Toronto`. Convert the selected start date and the day after the selected end date to UTC timestamp bounds, then filter using `event_date >= start` and `event_date < end`. Group daily counts in the Toronto time zone.
   - Saved-resource history lists active and inactive resources. Set `is_active` to enable or suspend public redirects.
   - Public redirects require an enabled, unexpired resource. Inactive and expired resources return `410 Gone`. Changing active status preserves existing events.
   - Insert one analytics row per successful redirect. Count event rows for totals and rankings. The three resource tables store no per-resource counters. If reporting becomes slow at higher volumes, add a rebuildable daily summary derived from events.
   - The QR redirect stores only the referring hostname and ignores malformed referrers. The short link redirect currently stores the raw referrer and user agent. See [analytics](#table-analytics) for the fields each route populates. Group missing metadata as “Unknown” in reports.
   - Record a scan only for a successful public redirect. Reading a QR or barcode record, viewing the image, or scanning without opening the URL produces no event.
5. **Constraints and indexes**
   - Named `PRIMARY KEY` and `UNIQUE` constraints create their backing indexes automatically. The names use `_pkey` and `_key`.
   - Ordinary `CREATE INDEX` statements support sorting and date-range queries. A partial unique index, such as `idx_app_active`, enforces uniqueness only for rows that match its filter.
   - Named `CHECK` constraints validate inserts and updates. A failed check rejects the write, and the backend can use the constraint name to return a field-specific error.
6. **Integrations**
   - Keep the app catalog in application configuration while the catalog consists of the browser extension and Zapier. The grants table powers the future Connected apps view.
   - Store only the digest of each high-entropy token issued by LoafLink. Keep app registration settings and OAuth client secrets in server configuration or a secrets manager.
   - On an API call, check the token type, expiration, and revocation status, plus the grant’s status and scopes. Disconnecting an app revokes its grant and blocks every token tied to it. Rotate refresh tokens in a transaction so a refresh token can only be redeemed once.
   - The extension and Zapier will use the existing creation rules. Associate shared links with the authorizing account through `short_url_users` and assign QR codes and barcodes to that account through `user_id`.
   - Store one-time authorization codes in Redis as described below. Durable grants, app tokens, and their revocation state stay in PostgreSQL.
7. **Bulk Upload**
   - A file with 100 input rows creates one job and 100 row records. Look up individual results by `job_id` and `row_number`. Keep `batch_defaults` on the job so each row only stores its own submitted values.
   - Store the batch and source rows together. Count `created`, `reused`, and `failed` as processed. A job is completed once all rows have a final outcome.
   - Persist each resource and its result in the same transaction. Lock the batch row being processed so a worker retry cannot duplicate a completed result.
8. **Database setup**
   - The [schema reset](loaflink-schema.sql) drops and recreates all 12 tables. For an existing database, run only the migrations that apply.
   - The [user profile migration](fastapi/migrations/2026_12_23_remove_user_profile_fields.sql) drops two retired profile columns. The [account name migration](fastapi/migrations/2026_12_23_drop_user_display_name.sql) drops the separate name column. Back up any values you need before dropping columns.
   - The [upload type migration](fastapi/migrations/2026_12_26_add_upload_type.sql) adds the `single`/`batch` source field to all three resource tables. Existing rows default to `single`.
   - The [QR path migration](fastapi/migrations/2026_12_23_add_qr_code_url.sql) and [barcode path migration](fastapi/migrations/2026_12_23_add_barcode_url.sql) add missing scan paths to `qrcodes` and `barcodes` respectively.
   - The [barcode caption migration](fastapi/migrations/2026_12_23_drop_barcode_custom_caption.sql) moves the saved text into a single nullable `caption` column.
   - Run the [design options migration](fastapi/migrations/2026_12_23_update_design_options.sql) before loading saved records with the updated API. It resets retired frames to `none` and retired QR corners to `square` while preserving all other styles.
   - String columns use `TEXT` throughout. Column-level `CHECK` constraints enforce character limits where specified.
   - Treat `updated_at` as an application-managed timestamp after insert. Create the tables in the documented order so foreign keys can resolve.

## Redis Storage and Cache

The following cache rules are proposed. Current short link and QR redirects query PostgreSQL directly.

| Purpose | Rule |
|---------|------|
| Public redirect cache | Look up routing data by resource type and public code. Read PostgreSQL on a cache miss or outage. Verify current resource status in PostgreSQL during the redirect transaction before recording activity. Invalidate affected entries after destination, status, code, or deletion changes commit. |
| Analytics cache | Check account access before reading cache entries. Key results by account, resource or view, and Toronto-local date range. Use a short expiry for new activity. Invalidate affected results after permanent deletion. Read PostgreSQL on a miss or outage. |
| OAuth authorization codes | Store the code digest and approved grant ID, app, callback, scopes, and applicable PKCE challenge in a dedicated Redis keyspace with a short time to live. Validate the binding and atomically consume the matching entry once. After consumption, recheck and lock the active grant in PostgreSQL before issuing tokens in a transaction. If the exchange cannot complete after consumption, start a new authorization. Discard pending code entries after restoring Redis from a backup. |

PostgreSQL records website sessions, permissions, revocations, resource state, analytics events, and batch progress. Redis entries for authorization codes are temporary credentials with their own storage policy. Keep their keyspace distinct from ordinary caches.
