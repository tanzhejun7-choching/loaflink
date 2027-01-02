# LoafLink API Documentation

## Overview

This document describes implemented routes and planned API work for the LoafLink UI. Account, user, short-url, QR-code, and barcode creation, detail, delete, and redirect routes are implemented. Analytics, Bulk Upload review, job submission, and in-process row processing are implemented; durable background workers, Integrations, and QR/barcode image rendering remain planned.

The [database schema](./loaflink-database-schema.md) describes the underlying tables.

### HTTP Methods

| Method   | Use in LoafLink                                                                    | Example                          |
| -------- | ---------------------------------------------------------------------------------- | -------------------------------- |
| `GET`    | Read data or open a public redirect                                                | `GET /api/users/my-profile`      |
| `POST`   | Create a resource or submit an operation such as signing in or processing a batch  | `POST /short-urls/create`      |
| `PUT`    | Replace the complete writable representation of an existing resource              | `PUT /users/my-profile`          |
| `DELETE` | Permanently delete an item or disconnect an integration                            | `DELETE /api/short-urls/42/delete`     |

### Request and Response Conventions

- **Paths.** Use the paths in sections 3–5 directly on the local FastAPI server when those routes are available. The proposed deployment prefixes management endpoints with `/api`. Public redirects use paths such as `/about-us`, `/q/qr123` and `/b/bar456` without this prefix. Management routes use internal record IDs and public redirects use public codes.
- **Authentication.** Follow each endpoint’s **Authentication** field. Send tokens as `Authorization: Bearer <token>`. App tokens work on endpoints that explicitly accept them and require the listed scopes. The credential identifies the account. Public redirects are open to visitors.
- **Request format.** Each endpoint specifies its path parameters, query parameters, and body. Use `application/json` for JSON, `multipart/form-data` for files, and `application/x-www-form-urlencoded` for OAuth token forms.
- **Dates and times.** Analytics date filters use `YYYY-MM-DD` in the `America/Toronto` time zone. Event timestamps remain time-zone-aware.
- **Responses.** See the status code reference below. A `204` has an empty body. A public `302` sends the destination in the `Location` header. Most application errors include `error.code` and `error.message`. OAuth and per-row bulk errors are documented on their endpoints.

### Status Codes

| Status                       | Meaning                                                                  |
| ---------------------------- | ------------------------------------------------------------------------ |
| `200 OK`                     | Read, update, reuse, or batch processing completed                       |
| `201 Created`                | A new account or resource was created                                    |
| `202 Accepted`               | An asynchronous batch job was accepted for processing                    |
| `204 No Content`             | Delete or disconnect completed                                           |
| `302 Found`                  | Temporary public redirect or authorization callback                      |
| `400 Bad Request`            | Malformed file or request that cannot be interpreted                     |
| `401 Unauthorized`           | Missing, expired, or invalid credentials                                 |
| `403 Forbidden`              | The authenticated app lacks the required permission                      |
| `404 Not Found`              | Resource is missing or owned by someone else                             |
| `409 Conflict`               | A unique username, email, short code, or authorization is already in use |
| `410 Gone`                   | Public redirect resource is inactive, expired, or retired                |
| `413 Content Too Large`      | Upload exceeds the configured file-size limit                            |
| `415 Unsupported Media Type` | File or request format is unsupported                                    |
| `422 Unprocessable Entity`   | Parsed input fails field, row, or range validation                       |
| `429 Too Many Requests`      | Too many attempts in a short time                                        |
| `503 Service Unavailable`    | A required service is temporarily unavailable                            |

**Example: `422 Unprocessable Entity`**

If a short-url request contains an invalid `original_url`, the response identifies the field and tells the caller how to fix it.

```json
{
  "error": {
    "code": "validation_failed",
    "message": "Check the highlighted fields.",
    "fields": { "original_url": "Enter a complete HTTP or HTTPS URL." }
  }
}
```

## API Endpoints

---

### 1. Authentication

#### 1.1. Sign in with a password

**Purpose** — Exchange a username and password for LoafLink session credentials.

**Endpoint** — `/auth/token`

**Method** — `POST`

**Authentication** — None.

**Request body** — Form fields (`application/x-www-form-urlencoded`)

```text
username=alex&password=example-password
```

**Validation rules**

| Field      | Rule                                                                                          |
| ---------- | --------------------------------------------------------------------------------------------- |
| `username` | Require a non-empty string. Reject whitespace-only values and leading or trailing whitespace. |
| `password` | Require a non-empty string. Verify the password exactly as submitted, including any spaces.   |

**Response**

- `200 OK`

```json
{
  "access_token": "example_account_access_token",
  "token_type": "bearer",
  "expires_in": 2592000
}
```

**Errors**

- `401` for incorrect credentials or an inactive account.
- `422` for missing or invalid fields, with field-level details in `error.fields`.

**Session Lifetime**

`expires_in` is the access token and account-session lifetime in seconds. `2592000` is 30 days from sign-in. The user stays signed in until they log out or the 30-day lifetime ends. Token strings in examples are placeholders.

#### 1.2. Sign in with Google

**Purpose** — Sign in with a verified Google identity or register a new LoafLink account.

**Browser redirect flow** — Open `GET /auth/google/login` in the browser. The server redirects to Google and checks the OAuth state and ID token when Google returns to `GET /auth/google/callback`. The callback returns the LoafLink session token and user information as JSON. Open the login URL directly in the browser so Google can redirect back to it. For a new account, the username is based on the email address before `@`; if it is already taken, the server adds a number such as `_2`.

The local callback defaults to `http://localhost:8000/auth/google/callback`. Add that exact URL under the OAuth client's Authorized redirect URIs in Google Cloud. Set `GOOGLE_REDIRECT_URI` when using a different deployment address. The short-lived OAuth state is stored in a signed, HTTP-only session cookie.

**Endpoint** — `/auth/google`

**Method** — `POST`

**Authentication** — None.

**Request body**

```json
{
  "id_token": "example_google_id_token"
}
```

**Validation rules**

| Field      | Rule                                                                                                                                  |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `id_token` | Always required. Send a non-empty string. FastAPI verifies the Google token before using its identity claims.                         |

**Response**

- `200 OK` after sign-in.
- `201 Created` for a new account.

```json
{
  "access_token": "example_account_access_token",
  "token_type": "bearer",
  "expires_in": 2592000,
  "user": {
    "user_id": 43,
    "username": "alex-google",
    "email": "alex-google@example.com",
    "is_verified": true,
    "created_at": "2026-11-29T14:30:00Z"
  }
}
```

**Errors**

- `401` for an invalid Google ID token.
- `409` if the email or requested username conflicts with an existing account.
- `422` for missing or invalid request fields, with field-level details in `error.fields`.

**Session Lifetime**

`expires_in: 2592000` gives the access token and account session a 30-day lifetime. Google sign-in uses the same session rules as password sign-in: the user stays signed in until logout or expiry.

**Google Identity Matching and Account Linking**

Match the verified Google identity using `auth_provider = google` and `auth_provider_id = sub`. An existing local account with the same email must explicitly authorize linking while signed in.

#### 1.3. Sign out

**Purpose** — End the current client session.

**Endpoint** — `/auth/logout`

**Method** — `POST`

**Authentication** — LoafLink account access token in the Authorization header.

**Request body** — None.

**Response**

- `204 No Content` when the request has a valid account access token. The response has no body.

**Errors**

- `401` for a missing, invalid, revoked, or expired token.

**Client behavior** — After sign-out, clear the stored account credentials and return to the sign-in screen. Clear expired credentials and ask the user to sign in again after 30 days.

**Session revocation** — The server revokes the account session identified by the access token. Further requests using that session are rejected. The client must clear its locally stored credentials and navigate to sign-in after the `204` response.

#### 1.4. Change my password

**Purpose** — Let a signed-in user replace their LoafLink password from Account settings.

**Endpoint** — `/auth/change-password`

**Method** — `PUT`

**Authentication** — LoafLink account access token in the Authorization header.

**Request body**

```json
{
  "old_password": "example-current-password",
  "new_password": "example-new-password"
}
```

**Validation rules**

| Field              | Rule                                                                                                                 |
| ------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `old_password` | Require a string of at least 8 characters and verify it against the account's current password. |
| `new_password` | Require a string of at least 8 characters and no more than 72 UTF-8 bytes. Preserve spaces as submitted. |

**Response**

- `200 OK`

```json
{
  "message": "Password changed successfully"
}
```

**Errors**

- `400` if the new password matches the current password.
- `401` for an invalid session or incorrect current password.
- `404` if the account is missing.
- `422` for missing or invalid fields, including a password over 72 UTF-8 bytes.

---

### 2. Users

The [users table](loaflink-database-schema.md#table-users) stores 20 columns. Show `username` as the account name on the profile. The profile API returns three read-only identifiers and eight editable fields.

#### 2.1. Register a local account

**Purpose** — Create a LoafLink account using a username and password.

**Endpoint** — `/users/register`

**Method** — `POST`

**Authentication** — None.

**Request body**

```json
{
  "username": "alex",
  "password": "example-password"
}
```

**Validation rules**

Username and password are required. Email and the eight [editable profile fields](#23-update-my-profile) are optional at registration. Registration limits `bio` and `website` to 200 characters each and `location` to 100 characters.

| Field | Rule |
| --- | --- |
| `username` | 3–50 characters. |
| `password` | 8–72 characters and at most 72 UTF-8 bytes. |
| `email` | A valid email address, if provided. |

**Response**

- `201 Created` with `{"message": "User alex registered successfully"}` for the example above.

**Errors**

- `409` for an existing username or email.
- `422` for missing or invalid fields.

#### 2.2. Get my profile

**Purpose** — Read the profile shown in Account.

**Endpoint** — `/users/my-profile`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Response**

- `200 OK`

```json
{
  "user_id": 42,
  "username": "alex",
  "email": "alex@example.com",
  "first_name": "Alex",
  "last_name": "Chen",
  "birthday": null,
  "nationality": null,
  "bio": null,
  "phone_number": null,
  "website": null,
  "location": null
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the account is missing.

#### 2.3. Update my profile

**Purpose** — Replace the editable profile and preference fields for the signed-in account.

**Endpoint** — `/users/my-profile`

**Method** — `PUT`

**Authentication** — LoafLink account access token in the Authorization header.

**Request body**

```json
{
  "first_name": "Alex",
  "last_name": "Chen",
  "nationality": null,
  "bio": "I collect useful links.",
  "birthday": null,
  "website": null,
  "phone_number": null,
  "location": null
}
```

**Validation rules**

Send all eight fields in the table. Each field is required in the JSON object and accepts `null`. Send the current value for each field you want to keep, or `null` to clear it. A complete request with every field set to `null` clears the editable profile.

| Field          | Nullable | Validation when a value is provided                    |
| -------------- | -------- | ------------------------------------------------------ |
| `first_name`   | Yes      | Text, up to 50 characters.                             |
| `last_name`    | Yes      | Text, up to 50 characters.                             |
| `nationality`  | Yes      | Text, up to 80 characters.                             |
| `bio`          | Yes      | Text, up to 500 characters.                            |
| `birthday`     | Yes      | A calendar date in `YYYY-MM-DD` format.                |
| `website`      | Yes      | Text, up to 255 characters.                            |
| `phone_number` | Yes      | Text, up to 15 characters, for example `+14165550100`. |
| `location`     | Yes      | Text, up to 120 characters.                            |

**Profile Update Notes**

- **Clearing fields.** Send `null` to clear a field.
- **Account identifiers.** `user_id` is permanent. `username` and `email` are read-only after registration. Sending any of these fields or an unknown field returns `422`.
- **Password changes.** Use the Authentication endpoint to change a password.

**Response**

- `200 OK` with the updated profile.

```json
{
  "user_id": 42,
  "username": "alex",
  "email": "alex@example.com",
  "first_name": "Alex",
  "last_name": "Chen",
  "birthday": null,
  "nationality": null,
  "bio": "I collect useful links.",
  "phone_number": null,
  "website": null,
  "location": null
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the account is missing.
- `422` for a missing, unknown, or read-only field, or a value that fails validation.

---

### 3. Short URLs

#### 3.1. Create or reuse a short URL

**Purpose** — Create a short URL or associate an existing matching link with the signed-in account.

**Endpoint** — `/short-urls/create`

**Method** — `POST`

**Authentication** — LoafLink account access token. App access through `short_urls:create` is planned.

**Request body**

```json
{
  "original_url": "https://example.com/about",
  "title": "About Us",
  "path_style": "custom",
  "custom_path": "about-us",
  "copy_format": "title-link",
  "domain": null
}
```

**Validation rules**

| Field          | Required         | Nullable              | Validation                                                                                               |
| -------------- | ---------------- | --------------------- | -------------------------------------------------------------------------------------------------------- |
| `original_url` | Yes              | No                    | Absolute HTTP or HTTPS URL with a host and no embedded credentials.                                      |
| `title`        | No               | Yes                   | Up to 64 characters on creation. Defaults to `null`.                                                     |
| `path_style`   | No               | No                    | `automatic` (default), `title`, `destination`, or `custom`.                                              |
| `custom_path`  | In `custom` mode | Outside `custom` mode | In `custom` mode, supply a non-blank ending up to 64 characters. In other modes, omit it or send `null`. |
| `copy_format`  | No               | No                    | `link` (default) or `title-link`.                                                                        |
| `domain`       | No               | Yes                   | Optional custom hostname up to 253 characters. Omit it to use `https://loaflinks.ca`.                   |

Reject unknown fields. A request containing only `original_url` uses automatic mode.

**How LoafLink creates the link**

1. Trim the destination and look for an active link. Automatic links match by exact destination and automatic style across all accounts. Other styles also require the same domain, style, custom path, title and copy format.
2. For a new link, choose the code ending and save only that value in both `short_urls.short_code` and `short_code_registry.short_code`. Build `short_urls.short_url` as an absolute URL on `https://loaflinks.ca`, or on the supplied custom domain.
3. For both creation and reuse, ensure the caller has a row in `short_url_users`. Accounts that share a link also share its click history.

| Path style | How to choose the ending |
|---|---|
| `automatic` | Generate seven lowercase letters or digits. |
| `title` | Derive a slug from the submitted title, for example `About Us` becomes `about-us`. |
| `destination` | Use the first hostname label after removing `www.`. |
| `custom` | Use the trimmed `custom_path`. |

Title and destination styles fall back to a random ending if the slug is empty. The code is limited to 64 characters.

**Planned page title lookup**

The current route uses the submitted title. The following rules apply to a future lookup when a title is omitted.

- Fetch only public HTTP(S) destinations on standard ports. Reject embedded credentials for fetching. Check all resolved IPv4 and IPv6 addresses and connect only to a validated public address. Block internal, loopback, link-local and cloud metadata addresses.
- Disable automatic redirects. Follow at most three redirects manually, repeating the same checks before each connection. Never forward user credentials or cookies.
- Allow three seconds total and read at most 256 KiB of decoded HTML. Do not run JavaScript or follow links on the page.
- On a successful HTML response, prefer `og:title`, then HTML `<title>`. Collapse whitespace and store at most 80 characters as plain text.
- If fetching is blocked, times out, fails or yields no title, save `title: null` and continue. For `title-link`, copy just the link when no title is available.

**Response**

- `201 Created` for both new and reused links. `created_by_user_id` identifies the account that originally created the shared link.

```json
{
  "short_url_id": 42,
  "upload_type": "single",
  "created_by_user_id": 3,
  "original_url": "https://example.com/about",
  "short_url": "https://loaflinks.ca/about-us",
  "short_code": "about-us",
  "domain": null,
  "title": "About Us",
  "path_style": "custom",
  "custom_path": "about-us",
  "copy_format": "title-link",
  "created_at": "2026-11-29T14:30:00Z"
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `409` if the reused link has no current code, or if the requested short code or link configuration is already in use.
- `422` for missing or invalid fields, or incompatible options.

**Short URL Creation Notes**

- Without a custom domain, `short_url` uses the canonical public origin, `https://loaflinks.ca`, regardless of which host sent the API request. With `domain = "go.example.com"`, it is `https://go.example.com/about-us`. New codes contain only the ending; older URLs with `/loaflink/` remain supported for compatibility.
- Short-URL settings are not updated in place. To use different settings, create a separate short URL; a different available custom ending can point to the same destination.

**Read a saved short URL**

Use the `short_url_id` from the creation response with authenticated `GET /short-urls/{short_url_id}/detail`. For example, `GET /short-urls/42/detail`. The response contains the saved settings and current click count. Reading a link does not record a click.

#### 3.2. Redirect from a short URL

**Purpose** — Record a click and send the visitor to the saved destination.

**Endpoint** — `/{short_code}`

**Method** — `GET`

**Authentication** — None.

**Path parameter** — Enter `about-us` in Swagger’s `short_code` field. In a browser, open `http://127.0.0.1:8000/about-us` for this example.

**Response**

- `302 Found` with the destination in `Location`.

**Example response header** — `Location: https://example.com/about`

**Errors**

- `404` when no current code matches, including retired codes.
- `410` for an inactive or expired link.

**Redirect Notes**

- The route accepts slashes in `short_code` and looks up the current reservation in `short_code_registry`. It also accepts older URLs that include the `/loaflink/` prefix.
- Insert one analytics event for the successful redirect.

#### 3.3. Delete a short URL

**Purpose** — Permanently delete a custom short URL created by the signed-in user and its click history.

**Endpoint** — `/short-urls/{short_url_id}/delete`

**Method** — `DELETE`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — Enter only the positive `short_url_id` from the create or detail response. For example, `DELETE /short-urls/42/delete`. Only the original creator can delete a custom link; automatically generated links cannot be deleted.

**Response** — `200 OK` with a confirmation message.

```json
{
  "message": "Custom short URL 42 was successfully deleted by creator 3."
}
```

**Errors**

- `401` for invalid or expired credentials.
- `404` with `Custom short URL not found or not deletable by this user.` if the link is missing, is not custom, or belongs to another creator.
- `422` for an invalid `short_url_id`.

**Delete Notes**

- A custom short URL can be shared by several accounts, but only its original creator can delete it. Deleting it removes the public redirect for every associated account and deletes its click analytics.
- The current short code is marked retired and remains reserved, so it cannot be assigned to another destination.

---

#### List short URL history

**Purpose** — Return the short URLs associated with the signed-in account.

**Endpoint** — `/short-urls/all/detail`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Query parameters and validation**

| Parameter | Default      | Validation                                               |
| --------- | ------------ | -------------------------------------------------------- |
| `page`  | `1`  | Positive integer. |
| `limit` | `20` | Integer from 1 to 100. |

**Response**

- `200 OK`. Results are ordered newest first. An empty page has `items: []`.

```json
{
  "page": 1,
  "limit": 20,
  "total": 1,
  "items": [
    {
      "short_url_id": 42,
      "upload_type": "single",
      "created_by_user_id": 3,
      "original_url": "https://example.com/about",
      "short_url": "https://loaflinks.ca/about-us",
      "short_code": "about-us",
      "domain": null,
      "title": "About Us",
      "path_style": "custom",
      "custom_path": "about-us",
      "copy_format": "title-link",
      "clicks": 0,
      "is_active": true,
      "expires_at": null,
      "created_at": "2026-11-29T14:30:00Z"
    }
  ]
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `422` for a page below 1 or a limit outside 1–100.

**List Notes**

- The response includes `page`, `limit`, `total`, and `items`.
- Use `short_url_id` as a tie-breaker when records have the same creation time.

### 4. QR Code Endpoints

#### 4.1. Create a QR code

**Purpose** — Create a saved QR code and assign its tracking address.

For an existing database, apply the [QR path migration](./fastapi/migrations/2026_12_23_add_qr_code_url.sql) before using the QR routes. The paths below work directly on the local FastAPI server without an `/api` prefix.

**Endpoint** — `/qr-codes/create`

**Method** — `POST`

**Authentication** — The current FastAPI route uses the signed-in LoafLink account. App tokens with `qr_codes:create` are planned.

**Request body**

```json
{
  "original_url": "https://example.com/about",
  "title": "About Us",
  "pattern": "dot",
  "corners": "round",
  "color": "#007c70",
  "frame": "border",
  "caption": "pill"
}
```

**Validation rules**

| Field          | Required | Nullable | Validation                                                                                |
| -------------- | -------- | -------- | ----------------------------------------------------------------------------------------- |
| `original_url` | Yes      | No       | Absolute HTTP or HTTPS URL with a host.                                                   |
| `title`        | No       | Yes      | Text up to 80 characters.                                                                 |
| `pattern`      | No       | No       | `square` (default), `round`, or `dot`.                                                    |
| `corners`      | No       | No       | `square` (default) or `round`.                                                            |
| `color`        | No       | No       | Six-digit hex color from the designer palette, with a leading `#`. Defaults to `#6b321d`. |
| `frame`        | No       | No       | `none` (default) or `border`.                                                             |
| `caption`      | No       | No       | `none` (default), `text`, `pill`, or `arrow`.                                             |

Omit optional fields to use their defaults or leave nullable fields unset. Reject unknown fields.

**Response**

- `201 Created`

```json
{
  "qrcode_id": 57,
  "upload_type": "single",
  "user_id": 3,
  "original_url": "https://example.com/about",
  "qr_code_url": "/q/qr123",
  "tracking_code": "qr123",
  "title": "About Us",
  "pattern": "dot",
  "corners": "round",
  "color": "#007c70",
  "frame": "border",
  "caption": "pill",
  "scans": 0,
  "is_active": true,
  "expires_at": null,
  "created_at": "2026-11-29T14:30:00Z"
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the account is missing.
- `422` for missing or invalid fields or unsupported design values.
- `503` if the server cannot allocate a unique tracking code after ten attempts.

**QR Code Creation Notes**

- Creation saves `qr_code_url` with its leading slash and route prefix, for example `/q/qr123`. Reusing a matching QR code or reading its detail returns that same path. Use it directly for the redirect in section 4.3.
- Reuse the newest active, unexpired record with the same owner, destination, title and design settings. A different design can share the same destination. The current route returns `201` for both creation and reuse.
- QR code settings are not updated in place. Create a separate QR code to save different settings.

**Read one saved QR code**

Send an authenticated `GET /qr-codes/{qrcode_id}/detail` with a positive integer ID, for example `GET /qr-codes/57/detail`. The response is `200 OK` with the same fields shown above and the current scan total. Missing records and records owned by someone else return `404`. Reading the record does not register a scan.

**Read all saved QR codes**

**Purpose** — Return every QR code saved by the signed-in user with its current scan total.

**Endpoint** — `/qr-codes/all/detail`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Query parameters**

| Parameter | Default | Validation |
| --- | --- | --- |
| `page` | `1` | Positive integer. |
| `limit` | `20` | Integer from 1 to 100. |

**Response** — `200 OK` with a paginated list ordered newest first. Reading the list does not register scans.

```json
{
  "page": 1,
  "limit": 20,
  "total": 1,
  "items": [
    {
      "qrcode_id": 57,
      "upload_type": "single",
      "user_id": 3,
      "original_url": "https://example.com/about",
      "qr_code_url": "/q/qr123",
      "tracking_code": "qr123",
      "title": "About Us",
      "pattern": "dot",
      "corners": "round",
      "color": "#007c70",
      "frame": "border",
      "caption": "pill",
      "scans": 2,
      "is_active": true,
      "expires_at": null,
      "created_at": "2026-11-29T14:30:00Z"
    }
  ]
}
```

Return `items: []` when the requested page has no results. `total` is the total number of QR codes saved by the signed-in user.

**Errors** — `401` for invalid or expired credentials; `422` for a page below 1 or a limit outside 1–100.

#### 4.2. Get a QR code image

**Status** — Planned. The current API returns the saved tracking path and design settings. Image rendering is pending.

**Purpose** — Render the saved QR code with its current style for viewing or download.

**Endpoint** — `/qr-codes/{qrcode_id}/image`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Parameters and validation**

| Parameter   | In    | Required | Validation                  |
| ----------- | ----- | -------- | --------------------------- |
| `qrcode_id` | Path  | Yes      | Internal integer record ID. |
| `format`    | Query | No       | `svg` (default) or `png`.   |

**Response**

- `200 OK` with the rendered image.

**Response media types** — `image/svg+xml` for SVG and `image/png` for PNG.

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the record is missing or belongs to another account.
- `422` for an invalid record ID format or unsupported image format.

**Image Rendering Notes**

- Resolve the saved `qr_code_url` against the public origin. For the record in section 4.1, encode `https://loaf.example/q/qr123` in the image.
- Viewing or downloading the image does not count as a scan.

#### 4.3. Redirect from a QR code

**Purpose** — Record a scan and send the visitor to the saved destination.

**Endpoint** — `/q/{tracking_code}`. Use the saved `qr_code_url` as the entire request path, for example `/q/qr123`.

**Method** — `GET`

**Authentication** — None.

**Example request** — The QR code in section 4.1 opens the following address.

```http
GET /q/qr123 HTTP/1.1
Host: loaf.example
```

**Response**

- `302 Found` with the destination in `Location`.

**Example response header** — `Location: https://example.com/about`

**Errors**

- `404` if no QR code matches the requested `qr_code_url`.
- `410` for an inactive or expired resource.

**Redirect Notes**

- The server looks up the full path in `qrcodes.qr_code_url`. The saved value already includes `/q/`. Host and query parameters are excluded from the lookup.
- For an active, unexpired record, insert one `scan` event in `analytics` with its `qrcode_id` and redirect to `original_url`. Failed lookups and inactive or expired records do not count as scans.

**Local usage**

Use values from the same creation response. The following examples assume `tracking_code` is `qr123`.

| Where | Value |
| --- | --- |
| Swagger UI, `tracking_code` field | `qr123` |
| Saved `qr_code_url` | `/q/qr123` |
| Local browser address | `http://127.0.0.1:8000/q/qr123` |

To inspect the first response without following the redirect, substitute the actual saved path in this command. A successful request records one scan.

```bash
curl -i http://127.0.0.1:8000/q/qr123
```

#### Delete a QR code

**Purpose** — Permanently delete a QR code owned by the signed-in user and its scan history.

**Endpoint** — `/qr-codes/{qrcode_id}/delete`

**Method** — `DELETE`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — Enter only the positive `qrcode_id` from the create or detail response. For example, `DELETE /qr-codes/57/delete`.

**Response** — `200 OK` with a confirmation message.

```json
{
  "message": "QR code 57 was successfully deleted by owner 3."
}
```

**Errors**

- `401` for invalid or expired credentials.
- `404` if the QR code does not exist or belongs to another user.
- `422` for an invalid `qrcode_id`.

Deletion removes the QR code and its associated scan analytics.

### 5. Barcode Endpoints

Barcode creation, detail reads, deletion, and the public redirect in section 5.3 are implemented. Barcode image rendering is planned. For an existing database, apply the [barcode path migration](./fastapi/migrations/2026_12_23_add_barcode_url.sql) to add and populate `barcodes.barcode_url`. The [caption migration](./fastapi/migrations/2026_12_23_drop_barcode_custom_caption.sql) moves existing barcode text into `caption`.

#### 5.1. Create a barcode

**Purpose** — Create a saved Code 128 barcode and assign its tracking address.

**Endpoint** — `/barcode/create`

**Method** — `POST`

**Authentication** — LoafLink account access token or an app access token with `barcodes:create`. Resolve the resource owner from the credential.

**Request body**

```json
{
  "original_url": "https://example.com/about",
  "title": "About Us",
  "height": "standard",
  "color": "#000000",
  "frame": "none",
  "caption": "Scan for menu"
}
```

**Validation rules**

| Field            | Required | Nullable | Validation                                                                                |
| ---------------- | -------- | -------- | ----------------------------------------------------------------------------------------- |
| `original_url`   | Yes      | No       | Absolute HTTP or HTTPS URL with a host and no embedded credentials.                       |
| `title`          | No       | Yes      | Text up to 80 characters.                                                                 |
| `height`         | No       | No       | `standard` (default), `short`, or `tall`.                                                 |
| `color`          | No       | No       | Six-digit hex color from the designer palette, with a leading `#`. Defaults to `#000000`. |
| `frame`          | No       | No       | `none` (default) or `border`.                                                             |
| `caption`        | No       | Yes      | Up to 200 characters. Omit or send `null` to hide the caption.                            |

Omit optional fields to use their defaults or leave nullable fields unset. Reject unknown fields.

**Response**

- `201 Created`

```json
{
  "barcode_id": 68,
  "upload_type": "single",
  "user_id": 3,
  "original_url": "https://example.com/about",
  "barcode_url": "/b/bar456",
  "barcode_image": null,
  "tracking_code": "bar456",
  "title": "About Us",
  "height": "standard",
  "color": "#000000",
  "frame": "none",
  "caption": "Scan for menu",
  "scans": 0,
  "is_active": true,
  "expires_at": null,
  "created_at": "2026-11-29T14:30:00Z"
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `403` if the app lacks the creation scope.
- `422` for missing or invalid fields, unsupported design values, or a tracking address too long for Code 128.

**Barcode Creation Notes**

- The authenticated account supplies `user_id`. The optional `barcode_image` reference is `null` until a rendered image is stored. Use `barcode_url` for scans.
- Save `caption` as the exact text to display with the barcode. For example, `"Scan for menu"` appears as written.
- Barcode settings are not updated in place. Create a separate barcode to save different settings.
- Save `barcode_url` as the scan path including the leading slash and prefix, for example `/b/bar456`. Return the stored path and keep the destination in `original_url`.
- Different barcode records may share the same destination.

**Read one saved barcode**

**Purpose** — Read a saved barcode's settings, public URL, and current scan total.

**Endpoint** — `/barcode/{barcode_id}/detail`

**Method** — `GET`

**Authentication** — LoafLink account access token.

**Response** — `200 OK` with the barcode fields shown in section 5.1, plus its current `scans` count.

**Errors** — `401` for invalid credentials; `404` if the barcode is missing or belongs to another account; `422` for an invalid ID.

**Read all saved barcodes**

**Purpose** — Return every barcode saved by the signed-in user with its current scan total.

**Endpoint** — `/barcode/all/detail`

**Method** — `GET`

**Authentication** — LoafLink account access token.

**Query parameters**

| Parameter | Default | Validation |
| --- | --- | --- |
| `page` | `1` | Positive integer. |
| `limit` | `20` | Integer from 1 to 100. |

**Response** — `200 OK` with a paginated list ordered newest first. Reading the list does not register scans.

```json
{
  "page": 1,
  "limit": 20,
  "total": 1,
  "items": [
    {
      "barcode_id": 68,
      "upload_type": "single",
      "user_id": 3,
      "original_url": "https://example.com/about",
      "barcode_url": "/b/bar456",
      "barcode_image": null,
      "tracking_code": "bar456",
      "title": "About Us",
      "height": "standard",
      "color": "#000000",
      "frame": "none",
      "caption": "Scan for menu",
      "scans": 1,
      "is_active": true,
      "expires_at": null,
      "created_at": "2026-11-29T14:30:00Z",
      "updated_at": "2026-11-29T14:30:00Z"
    }
  ]
}
```

Return `items: []` when the requested page has no results. `total` is the total number of barcodes saved by the signed-in user.

**Errors** — `401` for invalid or expired credentials; `422` for a page below 1 or a limit outside 1–100.

#### 5.2. Get a barcode image

**Purpose** — Render the saved barcode with its current style for viewing or download.

**Endpoint** — `/barcode/{barcode_id}/image`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Parameters and validation**

| Parameter    | In    | Required | Validation                  |
| ------------ | ----- | -------- | --------------------------- |
| `barcode_id` | Path  | Yes      | Internal integer record ID. |
| `format`     | Query | No       | `svg` (default) or `png`.   |

**Response**

- `200 OK` with the rendered image.

**Response media types** — `image/svg+xml` for SVG and `image/png` for PNG.

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the record is missing or belongs to another account.
- `422` for an invalid record ID format or unsupported image format.

**Image Rendering Notes**

- Resolve the saved `barcode_url` against the public host and encode the absolute URL in the image, for example `https://loaf.example/b/bar456`.
- A scan is recorded when the public tracking address is opened and the redirect succeeds.

#### 5.3. Redirect from a barcode

**Purpose** — Record a scan and send the visitor to the saved destination.

**Endpoint** — `/b/{tracking_code}`. Use the saved `barcode_url` as the entire request path, for example `/b/bar456`.

This public redirect is implemented in `fastapi/loaflink_api/routers/barcode.py`.

**Method** — `GET`

**Authentication** — None.

**Path parameter** — For the saved `barcode_url` of `/b/bar456`, enter only `bar456` in Swagger's `tracking_code` field.

**Response**

- `302 Found` with the saved `original_url` in the `Location` header.

**Example response header** — `Location: https://example.com/about`

**Errors**

- `404` for an unknown code.
- `410` for an inactive or expired resource.

**Redirect Notes**

- Match the request path `/b/bar456` against `barcodes.barcode_url`, excluding the host and query parameters. Redirect to the saved `original_url`, here `https://example.com/about`.
- Record one `scan` event in `analytics` with the matching `barcode_id` for each successful redirect. Missing, inactive and expired records add no event.

#### Delete a barcode

**Purpose** — Permanently delete a barcode owned by the signed-in user and its scan history.

**Endpoint** — `/barcode/{barcode_id}/delete`

**Method** — `DELETE`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — Enter only the positive `barcode_id` from the create or detail response. For example, `DELETE /barcode/68/delete`.

**Response** — `200 OK` with a confirmation message.

```json
{
  "message": "Barcode 68 was successfully deleted by owner 3."
}
```

**Errors**

- `401` for invalid or expired credentials.
- `404` if the barcode does not exist or belongs to another user.
- `422` for an invalid `barcode_id`.

Deletion removes the barcode and its associated scan analytics.

### 6. Analytics

#### 6.1. Get the analytics overview

**Purpose** — Return totals, daily activity, and top resources across resources owned by the signed-in account.

**Endpoint** — `/analytics/summary/{start_date}-to-{end_date}`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameters and validation**

| Parameter    | Required | Validation                                                             |
| ------------ | -------- | ---------------------------------------------------------------------- |
| `start_date` | Yes      | First included day, as a valid calendar date in `YYYY-MM-DD` format.   |
| `end_date`   | Yes      | Last included day, as a valid date on or after `start_date`.           |

Example: `/analytics/summary/2026-11-28-to-2026-12-04`. Dates use the `America/Toronto` time zone. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "America/Toronto",
  "total_short_urls": 1,
  "total_qr_codes": 1,
  "total_barcodes": 1,
  "total_clicks": 7,
  "total_qr_scans": 2,
  "total_barcode_scans": 1,
  "daily_activity": [
    {
      "date": "2026-11-28",
      "clicks": 0,
      "qr_scans": 0,
      "barcode_scans": 0
    },
    {
      "date": "2026-11-29",
      "clicks": 7,
      "qr_scans": 2,
      "barcode_scans": 1
    }
  ],
  "top_short_urls": [
    {
      "short_url_id": 42,
      "original_url": "https://example.com/about",
      "title": "About Us",
      "clicks": 7
    }
  ],
  "top_qr_codes": [
    {
      "qrcode_id": 57,
      "original_url": "https://example.com/about",
      "title": "About Us",
      "scans": 2
    }
  ],
  "top_barcodes": [
    {
      "barcode_id": 68,
      "original_url": "https://example.com/about",
      "title": "About Us",
      "scans": 1
    }
  ]
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `422` if only one date is supplied, a date is invalid, or the end precedes the start.

#### Reporting Notes

- **Date range.** Interpret `start_date` and `end_date` as calendar dates in `America/Toronto`. Include events from the start of `start_date` up to, but excluding, the start of the day after `end_date`. Convert those local boundaries to UTC when comparing with stored event timestamps. The response reports `timezone: "America/Toronto"`.
- **Resource counts.** `total_short_urls`, `total_qr_codes`, and `total_barcodes` count currently owned resources, including inactive items, independently of the selected date range.
- **Activity counts.** Clicks and scans count recorded redirect events for the selected period. The same visitor may generate multiple events. Outside Analytics reports, resource response fields `clicks` and `scans` show all-time totals derived from the event table. Image views and downloads are excluded. Daily series include every selected date, with zero counts on days without activity.
- **Rankings and comparison.** Rank each resource type by its event count in the selected period. To compare periods, request the immediately preceding range with the same number of calendar days.
- **Deactivation and deletion.** Deactivation preserves past events. Permanent deletion removes the item and its events from subsequent reports.
- **Visitor breakdowns.** Group events by source, browser, and device when available. Group missing attributes separately as unknown.

#### 6.2. Get short URL analytics

**Purpose** — Inspect clicks and visitor breakdowns for one owned short URL.

**Endpoint** — `/analytics/short-urls/{short_url_id}`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — `short_url_id` must be a positive internal integer ID for this resource type.

**Query parameters and validation**

| Parameter    | Required          | Validation                                                             |
| ------------ | ----------------- | ---------------------------------------------------------------------- |
| `start_date` | With `end_date`   | First included day. Use a valid calendar date in `YYYY-MM-DD` format.  |
| `end_date`   | With `start_date` | Last included day. Use a valid calendar date on or after `start_date`. |

Omit both dates to use the seven calendar days ending today in `America/Toronto`. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "short_url_id": 42,
  "title": "About Us",
  "original_url": "https://example.com/about",
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "America/Toronto",
  "clicks": 7,
  "click_data": {
    "daily": [
      {
        "date": "2026-11-28",
        "clicks": 0
      },
      {
        "date": "2026-11-29",
        "clicks": 7
      }
    ],
    "referrers": [
      {
        "source": "example.com",
        "count": 7
      }
    ],
    "browsers": [
      {
        "name": "Chrome",
        "count": 7
      }
    ],
    "devices": [
      {
        "type": "mobile",
        "count": 7
      }
    ]
  }
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the record is missing or belongs to another account.
- `422` for an invalid ID or date range, including a range with only one date.

#### 6.3. Get QR code analytics

**Purpose** — Inspect scans and visitor breakdowns for one owned QR code.

**Endpoint** — `/analytics/qr-codes/{qrcode_id}`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — `qrcode_id` must be a positive internal integer ID for this resource type.

**Query parameters and validation**

| Parameter    | Required          | Validation                                                             |
| ------------ | ----------------- | ---------------------------------------------------------------------- |
| `start_date` | With `end_date`   | First included day. Use a valid calendar date in `YYYY-MM-DD` format.  |
| `end_date`   | With `start_date` | Last included day. Use a valid calendar date on or after `start_date`. |

Omit both dates to use the seven calendar days ending today in `America/Toronto`. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "qrcode_id": 57,
  "title": "About Us",
  "original_url": "https://example.com/about",
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "America/Toronto",
  "scans": 2,
  "scan_data": {
    "daily": [
      {
        "date": "2026-11-28",
        "scans": 0
      },
      {
        "date": "2026-11-29",
        "scans": 2
      }
    ],
    "referrers": [
      {
        "source": "example.com",
        "count": 2
      }
    ],
    "browsers": [
      {
        "name": "Chrome",
        "count": 2
      }
    ],
    "devices": [
      {
        "type": "mobile",
        "count": 2
      }
    ]
  }
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the record is missing or belongs to another account.
- `422` for an invalid ID or date range, including a range with only one date.

#### 6.4. Get barcode analytics

**Purpose** — Inspect scans and visitor breakdowns for one owned barcode.

**Endpoint** — `/analytics/barcodes/{barcode_id}`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — `barcode_id` must be a positive internal integer ID for this resource type.

**Query parameters and validation**

| Parameter    | Required          | Validation                                                             |
| ------------ | ----------------- | ---------------------------------------------------------------------- |
| `start_date` | With `end_date`   | First included day. Use a valid calendar date in `YYYY-MM-DD` format.  |
| `end_date`   | With `start_date` | Last included day. Use a valid calendar date on or after `start_date`. |

Omit both dates to use the seven calendar days ending today in `America/Toronto`. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "barcode_id": 68,
  "title": "About Us",
  "original_url": "https://example.com/about",
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "America/Toronto",
  "scans": 1,
  "scan_data": {
    "daily": [
      {
        "date": "2026-11-28",
        "scans": 0
      },
      {
        "date": "2026-11-29",
        "scans": 1
      }
    ],
    "referrers": [
      {
        "source": "example.com",
        "count": 1
      }
    ],
    "browsers": [
      {
        "name": "Chrome",
        "count": 1
      }
    ],
    "devices": [
      {
        "type": "mobile",
        "count": 1
      }
    ]
  }
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the record is missing or belongs to another account.
- `422` for an invalid ID or date range, including a range with only one date.

---

### 7. Bulk Upload

Bulk upload has two stages: review input, then submit the reviewed rows for processing. File bytes are used only by the review endpoint; the job endpoint receives normalized JSON rows.

#### 7.1. Review an uploaded file

Each resource type has its own multipart endpoint. Every endpoint accepts its own file and settings; there is no separate shared upload request.

| Endpoint | Form fields |
| --- | --- |
| `POST /bulk/review/short-urls` | `file`, `title`, `path_style`, `custom_path`, `copy_format`, `domain` |
| `POST /bulk/review/qr-codes` | `file`, `title`, `pattern`, `corners`, `color`, `frame`, `caption` |
| `POST /bulk/review/barcodes` | `file`, `title`, `height`, `color`, `frame`, `caption` |

All three accept one CSV or XLSX file up to 10 MiB. The header row must contain `original_url`. Resource-specific columns may also be included in the file. Form settings are batch defaults; a nonblank row value overrides its default. Each endpoint uses the matching request rules and defaults from sections 3.1, 4.1, or 5.1. For example, short URLs use `path_style=automatic` and `copy_format=link` by default, while QR codes and barcodes use their own design settings.

The response includes `total`, `ready`, `invalid`, and `rows`. Ready rows contain normalized `values`; invalid rows contain the field and validation message. Review does not create resources.

**Errors** — `401` for invalid or expired credentials; `400` if a file cannot be read; `413` if it exceeds 10 MiB; `415` for a non-CSV/XLSX file; `422` for a missing `original_url` header or invalid settings.

#### 7.3. Submit a bulk job

**Purpose** — Save a confirmed batch and its source rows so a worker can process them.

**Endpoint** — `/bulk/jobs`

**Method** — `POST`

**Authentication** — LoafLink account access token in the Authorization header.

**Request header** — Send an `Idempotency-Key` for each submission. Reuse the same key only when retrying the same payload.

**Request body** — JSON containing the selected output type, batch defaults, and reviewed ready rows. Copy each ready result's `row` and `values`; omit invalid rows. Do not send the original file again.

```json
{
  "output_type": "short-urls",
  "batch_defaults": {"path_style": "automatic"},
  "rows": [
    {"row": 2, "values": {"original_url": "https://example.com/about", "title": "About Us"}},
    {"row": 3, "values": {"original_url": "https://example.com/contact"}}
  ]
}
```

Rows must be nonempty, use unique positive source row numbers, and contain values valid for the selected resource type. The server revalidates each row with the same request model used by its review endpoint.

**Saved fields**

- Insert one `bulk_jobs` row with a generated UUID `job_id`, authenticated `user_id`, idempotency key, canonical `request_hash`, `output_type`, `batch_defaults`, and database-generated `created_at`.
- Insert one `bulk_upload_rows` row per submitted item, using its source row number and values as `row_input`. New rows start with status `queued`.
- Schedule row processing after the job and input rows are committed. The processor uses the matching resource creation rules to find an existing resource or create one, then records `created`, `reused`, or `failed` plus the output ID/URL on the row.
- Set job status to `completed` and `completed_at` after every row reaches a final status.

The API stores normalized row inputs, not the original CSV/XLSX file. Each successful resource is stored in its Short URLs, QR Codes, or Barcodes table. Reusing an idempotency key with the same request returns the existing job ID; using that key with a different request returns `409`.

Resources first created through a single-resource create endpoint return `upload_type: "single"`. New resource rows created by the bulk worker return `upload_type: "batch"`. If processing reuses an existing resource, its saved `upload_type` is preserved. The resource create and detail responses include this field.

**Response**

- `202 Accepted` with a job ID and a `Location` header pointing to the progress endpoint. A retry with the same key and payload returns the same job ID.

```json
{
  "job_id": "d7cf6d84-4f6b-4d91-bbc2-9456348fc746"
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `409` if the same account used the idempotency key with a different payload.
- `422` for a missing idempotency key or invalid job envelope.

#### 7.4. Get batch progress

**Endpoint** — `/bulk/jobs/{job_id}`

**Method** — `GET`

**Authentication** — LoafLink account access token for the job owner.

**Path parameter** — `job_id` must be a valid UUID.

**Response**

- `200 OK` with the current status and row counts.

```json
{
  "job_id": "d7cf6d84-4f6b-4d91-bbc2-9456348fc746",
  "output_type": "short-urls",
  "status": "queued",
  "total": 2,
  "processed": 0,
  "created": 0,
  "reused": 0,
  "failed": 0
}
```

**Errors**

- `401` for invalid or expired credentials.
- `404` if the job is missing or belongs to another account.
- `422` for an invalid job ID.

**Progress notes**

- Job status is `queued`, `processing`, or `completed`. A job is completed when every row has a final outcome, even if some or all rows failed.
- `processed` is the sum of `created`, `reused`, and `failed` rows. Poll while the job is active, then stop after completion. Keep `job_id` in the progress page URL so a reload can resume tracking.
- Row processing currently runs in a FastAPI background task in the API process; durable worker recovery across process restarts is planned.

#### 7.5. List batch rows

**Endpoint** — `/bulk/jobs/{job_id}/rows`

**Method** — `GET`

**Authentication** — LoafLink account access token for the job owner.

**Parameters**

| Parameter | In | Validation |
| --- | --- | --- |
| `job_id` | Path | A valid UUID for the batch job. |
| `page` | Query | Positive integer. Defaults to `1`. |
| `limit` | Query | Integer from 1 to 100. Defaults to `20`. |
| `status` | Query | Optional: `queued`, `processing`, `created`, `reused`, or `failed`. |

**Response**

- `200 OK` with rows ordered by source row number. `values` contains the submitted row input; created and reused rows include the resource ID and share URL. Queued, processing and failed rows have null output fields.

```json
{
  "page": 1,
  "limit": 20,
  "total": 2,
  "items": [
    {
      "row": 2,
      "values": {"original_url": "https://example.com/about", "title": "About Us"},
      "status": "created",
      "output_item_id": 42,
      "output_url": "https://loaflinks.ca/ab12cd3",
      "error": null
    },
    {
      "row": 3,
      "values": {"original_url": "https://example.com/contact"},
      "status": "queued",
      "output_item_id": null,
      "output_url": null,
      "error": null
    }
  ]
}
```

**Errors**

- `401` for invalid or expired credentials.
- `404` if the job is missing or belongs to another account.
- `422` for an invalid job ID, pagination value, or status filter.

**Batch processing notes**

- A job has one `bulk_jobs` row and one `bulk_upload_rows` row per submitted input. Use `job_id` and `row` to match each result to the reviewed input.
- Each successful row stores the matching short URL, QR code, or barcode foreign key. The rows API returns it as `output_item_id` and reads the current `output_url` from the resource. QR and barcode scan paths use the public origin `https://loaflinks.ca`. If the resource is deleted, both result fields are null while the row status remains unchanged.
- Store generated resources in their Short URLs, QR Codes, or Barcodes tables. The resource creation function commits the resource before the worker saves its row result. One failed row does not roll back other rows.
- To retry failures, submit only failed inputs as a new job with a new idempotency key.

---

### 8. Integrations

#### 8.1. List supported integrations

**Purpose** — Show the app catalog on the Integrations page.

**Endpoint** — `/integrations`

**Method** — `GET`

**Authentication** — None.

**Response**

- `200 OK`

```json
{
  "items": [
    {
      "app_key": "browser_extension",
      "name": "Browser extension",
      "scopes": ["short_urls:create", "qr_codes:create", "barcodes:create"]
    },
    {
      "app_key": "zapier",
      "name": "Zapier",
      "scopes": ["short_urls:create", "qr_codes:create", "barcodes:create"]
    }
  ]
}
```

The catalog lists each app’s available scopes. A connected app can use the subset approved by the user.

#### 8.2. List active app grants

**Purpose** — Show which applications the user connected and the access they granted.

**Endpoint** — `/integrations/grants`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Response**

- `200 OK`

```json
{
  "items": [
    {
      "grant_id": 14,
      "app_key": "zapier",
      "scopes": ["short_urls:create", "qr_codes:create", "barcodes:create"],
      "created_at": "2026-11-29T14:30:00Z",
      "revoked_at": null
    }
  ]
}
```

**Errors**

- `401` if credentials are invalid or expired.

Return grants with `revoked_at = null`. Do not include token values or token digests.

#### 8.3. Start app authorization

**Purpose** — Present the requested permissions and begin the app connection.

**Endpoint** — `/oauth/authorize`

**Method** — `GET`

**Authentication** — LoafLink account session in the browser. Prompt for sign-in if needed.

**Query parameters**

| Name                                      | Rule                                                                                                                                                    |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `client_id`                               | Registered application identifier                                                                                                                       |
| `redirect_uri`                            | Exact registered callback URL                                                                                                                           |
| `response_type`                           | `code`                                                                                                                                                  |
| `scope`                                   | Space-separated scopes supported by the registered app: `short_urls:create`, `qr_codes:create`, and `barcodes:create`. Request only the scopes needed. |
| `state`                                   | Value returned to the app to match the response to its request                                                                                          |
| `code_challenge`, `code_challenge_method` | PKCE challenge and method for the browser extension                                                                                                     |

**Response**

- `302 Found` to the registered redirect URI after consent.

**Callback values** — On approval, return an authorization `code` and `state`. If the user declines, return `error=access_denied` and `state` to a validated callback.

**Example approval redirect** — `Location: https://client.example/callback?code=example_code&state=example_state`

**Errors**

- Reject unregistered callback URLs locally. An invalid callback URL must not receive a redirect.

**Authorization Code Storage**

- Use one active PostgreSQL grant per user and app. Store the short-lived authorization code in Redis by its digest. Bind it to the approved grant, registered app, callback, scopes, and any PKCE challenge.
- If the authorization code store is unavailable, return `503` and ask the user to retry authorization.

#### 8.4. Issue or refresh an app token

**Purpose** — Exchange an authorization code or refresh an active integration connection.

**Endpoint** — `/oauth/token`

**Method** — `POST`

**Authentication** — Registered client. Authenticate confidential clients and validate the PKCE verifier for the public browser client.

**Request fields** (`application/x-www-form-urlencoded`)

| Grant type           | Fields                                                                                    |
| -------------------- | ----------------------------------------------------------------------------------------- |
| `authorization_code` | `grant_type`, `code`, `client_id`, `redirect_uri`, and `code_verifier` when PKCE was used |
| `refresh_token`      | `grant_type`, `refresh_token`, and `client_id`                                            |

**Example refresh request body**

```text
grant_type=refresh_token&client_id=zapier&refresh_token=example_app_refresh_token
```

**Response**

- `200 OK`

```json
{
  "access_token": "example_app_access_token",
  "refresh_token": "example_app_refresh_token",
  "token_type": "Bearer",
  "expires_in": 3600,
  "scope": "short_urls:create qr_codes:create barcodes:create"
}
```

**Errors**

- `400` with an OAuth error for an invalid, expired, or reused code or refresh token.
- `401` for failed confidential-client authentication.
- `503` if the authorization code store is temporarily unavailable during a code exchange.

**Token Exchange Notes**

- Check the authorization code’s bindings and atomically consume it in Redis before issuing tokens. Recheck the active grant and approved scopes in the PostgreSQL transaction that issues tokens. If an exchange fails after consuming the code, start a new authorization.
- A missing, expired, or consumed code returns `400` with `invalid_grant`. App tokens and their digests are managed in PostgreSQL. Refresh checks the active grant and rotates the refresh token in one transaction.

#### 8.5. Disconnect an app

**Purpose** — Revoke one connected application and block its existing tokens.

**Endpoint** — `/integrations/grants/{grant_id}`

**Method** — `DELETE`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — `grant_id` is the grant’s internal integer ID.

**Response**

- `204 No Content`.

**Errors**

- `401` if credentials are invalid or expired.
- `404` for an unknown grant or a grant belonging to another user.

Record the revocation time. A later request for the same owned, already revoked grant also returns `204`. Links and codes already created by that app keep their own expiration and activation settings.

## Redis and PostgreSQL

- Redirect routing data and Analytics results can use Redis. On a cache miss or cache outage, read from PostgreSQL. Redirects still enforce current resource status and record activity in PostgreSQL. Analytics cache entries are scoped to the account and report parameters.
- Website sessions, app grants and tokens, and batch progress use PostgreSQL. Short-lived OAuth authorization codes use Redis, with the exchange rules in section 9.

## Environment Variables

| Variable                       | Purpose                                                                    |
| ------------------------------ | -------------------------------------------------------------------------- |
| `DATABASE_URL`                 | PostgreSQL connection string                                               |
| `REDIS_URL`                    | Redis connection string for caches and temporary OAuth authorization codes |
| `APP_ACCESS_TOKEN_TTL`         | Lifetime of an integration access token                                    |
| `APP_REFRESH_TOKEN_TTL`        | Lifetime of an integration refresh token                                   |
| `GOOGLE_CLIENT_ID`             | Google ID token audience                                                   |
| `GOOGLE_CLIENT_SECRET`         | OAuth client secret for the browser redirect flow                         |
| `GOOGLE_REDIRECT_URI`          | Exact Google callback URL; defaults to `http://localhost:8000/auth/google/callback` |
| `LOAFLINK_TOKEN_SECRET`        | Key used to sign LoafLink tokens and the short-lived Google OAuth session cookie |

## Title Handling

Use a supplied title when present. A blank title may stay blank. Automatic website title extraction from SmartURL is optional and is outside this first contract.
