# LoafLink API Documentation

## Overview

This document defines the proposed FastAPI contract for the current LoafLink UI. It covers accounts, short links, QR codes, barcodes, My Loaves, Analytics, Bulk upload, and Integrations. The frontend currently runs in preview mode. The endpoints below are proposed.

The [database schema](./loaflink-database-schema.md) describes the underlying tables.

### HTTP Methods

| Method   | Use in LoafLink                                                                    | Example                          |
| -------- | ---------------------------------------------------------------------------------- | -------------------------------- |
| `GET`    | Read data or open a public redirect                                                | `GET /api/users/my-profile`      |
| `POST`   | Create a resource or submit an operation such as signing in or processing a batch  | `POST /api/short-links`          |
| `PUT`    | Replace the complete writable representation of an existing resource or its status | `PUT /api/short-links/42/status` |
| `DELETE` | Permanently delete an item or disconnect an integration                            | `DELETE /api/short-links/42`     |

### Request and Response Conventions

- **Paths.** Prefix application endpoints with `/api`. Public redirects use the same origin and sit outside that prefix, for example `https://loaf.example/abc123`. Management routes use internal record IDs and public redirects use public codes.
- **Authentication.** Follow each endpoint’s **Authentication** field. Send tokens as `Authorization: Bearer <token>`. App tokens work on endpoints that explicitly accept them and require the listed scopes. The credential identifies the account. Public redirects are open to visitors.
- **Request format.** Each endpoint specifies its path parameters, query parameters, and body. Use `application/json` for JSON, `multipart/form-data` for files, and `application/x-www-form-urlencoded` for OAuth token forms.
- **Dates and times.** Analytics date filters use `YYYY-MM-DD` in UTC. Timestamps include a time zone.
- **Responses.** See the status code reference below. A `204` has an empty body. A public `302` sends the destination in the `Location` header. Most application errors include `error.code` and `error.message`. OAuth and per-row bulk errors are documented on their endpoints.

### Status Codes

| Status                       | Meaning                                                                  |
| ---------------------------- | ------------------------------------------------------------------------ |
| `200 OK`                     | Read, update, reuse, or batch processing completed                       |
| `201 Created`                | A new account or resource was created                                    |
| `202 Accepted`               | A password-reset request was accepted for processing                     |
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

If a short-link request contains an invalid `original_url`, the response identifies the field and tells the caller how to fix it.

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

**Current response**

```json
{
  "access_token": "example_account_access_token",
  "token_type": "bearer"
}
```

**Planned response with session management**

```json
{
  "access_token": "example_account_access_token",
  "token_type": "Bearer",
  "expires_in": 3600,
  "idle_expires_at": "2026-11-29T15:00:00Z",
  "user": {
    "user_id": 42,
    "username": "alex",
    "email": "alex@example.com",
    "is_verified": false,
    "created_at": "2026-11-29T14:30:00Z"
  }
}
```

**Errors**

- `401` for incorrect credentials or an inactive account.
- `422` for missing or invalid fields, with field-level details in `error.fields`.

**Token Expiry and Session Timeout**

`expires_in` is the access token lifetime in seconds. In this example, `3600` means one hour from issuance. The account session also has a 30-minute inactivity deadline, shown in `idle_expires_at`. The user must sign in again when either deadline is reached. Token strings in examples are placeholders.

#### 1.2. Sign in with Google

**Purpose** — Sign in with a verified Google identity or register a new LoafLink account.

**Endpoint** — `/auth/google`

**Method** — `POST`

**Authentication** — None.

**Request body**

```json
{
  "id_token": "example_google_id_token",
  "username": "alex-google"
}
```

**Validation rules**

| Field      | Rule                                                                                                                                  |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `id_token` | Always required. Send a non-empty string. FastAPI verifies the Google token before using its identity claims.                         |
| `username` | Required only for first-time registration. Follow the same username rules as local registration. Returning users can omit this field. |

**Response**

- `200 OK` after sign-in.
- `201 Created` for a new account.

```json
{
  "access_token": "example_account_access_token",
  "token_type": "Bearer",
  "expires_in": 3600,
  "idle_expires_at": "2026-11-29T15:00:00Z",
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

**Token Expiry and Session Timeout**

`expires_in: 3600` gives the access token a one-hour lifetime. Google sign-in uses the same LoafLink account-session storage and 30-minute inactivity timer as password sign-in. `idle_expires_at` shows when the session will end if the user takes no action. The user must sign in again when the access token expires or the idle deadline is reached.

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

- `401` for a missing or invalid token, or `401` with `detail.code = session_idle_timeout` when the session has reached its inactivity deadline.

**Client behavior** — After sign-out, clear the stored account credentials and return to the sign-in screen. When the idle deadline is reached, clear the credentials in every tab using the session and show “You were signed out after 30 minutes of inactivity.”

**Session revocation** — The server revokes the account session identified by the access token. Further requests using any token for that session are rejected. The client must still clear its locally stored credentials and navigate to sign-in after the `204` response. On an idle timeout response, every tab using the session should clear credentials, show the inactivity message, and navigate to sign-in.

#### 1.4. Record account activity

**Purpose** — Extend the current account session after a user action on any LoafLink page.

**Endpoint** — `/auth/activity`

**Method** — `POST`

**Authentication** — LoafLink account access token in the Authorization header.

**Request body** — None. The server timestamps the activity when it receives the request.

**Response**

- `200 OK` with the updated idle deadline.

```json
{
  "idle_expires_at": "2026-11-29T15:20:00Z"
}
```

**Errors**

- `401` for a missing or invalid token, or `401` with `error.code = session_idle_timeout` once the session has reached its idle deadline. A timed-out session requires a new sign-in.

**Inactivity rules**

- **Reset the timer.** Signing in starts a 30-minute timer. Clicking, typing, or navigating on any LoafLink page resets it once the server confirms the activity. Background requests leave the timer unchanged. Recording activity extends the idle deadline only.
- **Warn at 25 minutes.** Show a five-minute countdown. **Stay signed in** records activity and resets the timer after server confirmation. Dismissing the reminder leaves the countdown running.
- **Sign out at 30 minutes.** Return to sign-in in every tab using the session. The server rejects the account access token, and the user must sign in again. App integrations have separate expiry rules.

#### 1.5. Change my password

**Purpose** — Let a signed-in user replace their LoafLink password from Account settings.

**Endpoint** — `/auth/password/change`

**Method** — `POST`

**Authentication** — LoafLink account access token in the Authorization header.

**Request body**

```json
{
  "current_password": "example-current-password",
  "new_password": "example-new-password"
}
```

**Validation rules**

| Field              | Rule                                                                                                                 |
| ------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `current_password` | Require a non-empty string and verify it against the account's current password.                                     |
| `new_password`     | Require a string of at least 8 characters, matching the registration rule. Preserve any spaces exactly as submitted. |

**Response**

- `204 No Content`. Sign in again with the new password.

**Errors**

- `401` for an invalid session.
- `422` if a required field is missing or invalid, the current password is incorrect, or the account uses Google only.
- `429` for too many attempts.

After a successful change, clear any outstanding password reset credential and invalidate the user's website sessions, including the current one.

#### 1.6. Request a password reset

**Purpose** — Let a signed-out user request a reset link from the sign-in screen.

**Endpoint** — `/auth/password/reset/request`

**Method** — `POST`

**Authentication** — None.

**Request body**

```json
{
  "email": "alex@example.com"
}
```

**Validation rules**

| Field   | Rule                                                                                         |
| ------- | -------------------------------------------------------------------------------------------- |
| `email` | Require a valid email address with a local part and domain, following the registration rule. |

**Response**

- `202 Accepted` for any well-formed email address.

```json
{
  "message": "If the account is eligible, you'll receive a password reset link."
}
```

**Errors**

- `422` for a missing email or an invalid email format.
- `429` for too many attempts.

Send the link only to the verified email on an eligible password account. Accounts without an email cannot use email-based password reset. Return the same message for unknown emails and Google-only accounts. Google-only users recover access through Google. An eligible account has one current reset link. Issuing a new link invalidates the previous one.

#### 1.7. Reset my password

**Purpose** — Set a new password after opening the reset link.

**Endpoint** — `/auth/password/reset`

**Method** — `POST`

**Authentication** — The reset token from the emailed link.

**Request body**

```json
{
  "reset_token": "example_password_reset_token",
  "new_password": "example-new-password"
}
```

**Validation rules**

| Field          | Rule                                                                                                             |
| -------------- | ---------------------------------------------------------------------------------------------------------------- |
| `reset_token`  | Require a non-empty string from the emailed reset link. Verify that the token is valid, unexpired, and unused.   |
| `new_password` | Require a string of at least 8 characters, matching the registration rule. Preserve spaces exactly as submitted. |

**Response**

- `204 No Content`. Sign in with the new password.

**Errors**

- `422` for a missing or invalid field, or an expired or previously used reset token.
- `429` for too many attempts.

**Password Reset Notes**

- Store the current token digest and expiry on the account in PostgreSQL. Lock the account row and recheck both values when redeeming the link.
- Update the password, clear both reset fields, and revoke existing website sessions in the same transaction.

---

### 2. Users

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

Username and password are required.

| Field      | Rule                                                                                                                                                   |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `username` | Reject empty values, values made up entirely of whitespace, and leading or trailing whitespace. For example, `alex` is valid and `" alex"` is invalid. |
| `password` | Require at least 8 characters.                                                                                                                         |

**Response**

- `201 Created` with an empty response body.

**Errors**

- `409` for an existing username.
- `422` for missing or invalid fields, with field-level details in `error.fields`.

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
  "is_verified": false,
  "created_at": "2026-11-29T14:30:00Z",
  "display_name": "Alex Chen",
  "profile_picture": "https://example.com/avatar.png",
  "pronouns": null,
  "first_name": "Alex",
  "last_name": "Chen",
  "birthday": null,
  "nationality": null,
  "bio": null,
  "phone_number": null,
  "website": null,
  "location": null,
  "updated_at": "2026-11-29T14:30:00Z"
}
```

**Errors**

- `401` if credentials are invalid or expired.

#### 2.3. Update my profile

**Purpose** — Replace the editable profile and preference fields for the signed-in account.

**Endpoint** — `/users/my-profile`

**Method** — `PUT`

**Authentication** — LoafLink account access token in the Authorization header.

**Request body**

```json
{
  "display_name": "Alex Chen",
  "first_name": "Alex",
  "last_name": "Chen",
  "pronouns": null,
  "nationality": null,
  "bio": "I collect useful links.",
  "birthday": null,
  "profile_picture": "https://example.com/avatar.png",
  "website": null,
  "phone_number": null,
  "location": null
}
```

**Validation rules**

Send all fields in the table. Each field is required in the JSON object and accepts `null`. Send the current value for each field you want to keep, or `null` to clear it. A complete request with every field set to `null` clears the editable profile. If the submitted values match the saved profile, return `200 OK` with the current profile and keep `updated_at` as is.

| Field             | Nullable | Validation when a value is provided                                                                                |
| ----------------- | -------- | ------------------------------------------------------------------------------------------------------------------ |
| `display_name`    | Yes      | Text, up to 80 characters.                                                                                         |
| `first_name`      | Yes      | Text, up to 50 characters.                                                                                         |
| `last_name`       | Yes      | Text, up to 50 characters.                                                                                         |
| `pronouns`        | Yes      | Text, up to 40 characters.                                                                                         |
| `nationality`     | Yes      | Text, up to 80 characters.                                                                                         |
| `bio`             | Yes      | Text, up to 500 characters.                                                                                        |
| `birthday`        | Yes      | A real calendar date in `YYYY-MM-DD` format, on or before today.                                                   |
| `profile_picture` | Yes      | An absolute HTTP or HTTPS URL with a host.                                                                         |
| `website`         | Yes      | An absolute HTTP or HTTPS URL with a host, up to 255 characters.                                                   |
| `phone_number`    | Yes      | A phone number string of up to 15 characters, for example `+14165550100`. Use digits with an optional leading `+`. |
| `location`        | Yes      | Text, up to 120 characters.                                                                                        |

**Profile Update Notes**

- **Clearing fields.** Empty and whitespace-only strings are rejected. Send `null` to clear a field.
- **Account identifiers.** `user_id` is permanent. `username` and `email` are read-only after registration in this version. Sending any of these fields or an unknown field returns `422`. To change the name shown on the profile, update `display_name`.
- **Password changes.** Use the Authentication endpoints to change or reset a password.
- **Profile history.** When a value changes, the API saves the latest profile and updates `updated_at`. It stores only the current values.

**Response**

- `200 OK` with the updated profile.

```json
{
  "user_id": 42,
  "username": "alex",
  "email": "alex@example.com",
  "is_verified": false,
  "created_at": "2026-11-29T14:30:00Z",
  "display_name": "Alex Chen",
  "profile_picture": "https://example.com/avatar.png",
  "pronouns": null,
  "first_name": "Alex",
  "last_name": "Chen",
  "birthday": null,
  "nationality": null,
  "bio": "I collect useful links.",
  "phone_number": null,
  "website": null,
  "location": null,
  "updated_at": "2026-11-30T15:00:00Z"
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `422` for a missing, unknown, or read-only field, or a value that fails validation. Field-level errors appear in `error.fields`.

---

### 3. Short Links

#### 3.1. Create or reuse a short link

**Purpose** — Create a short link or reuse the owner’s existing automatic link. For a new link without a title, try to read the destination page’s title.

**Design assumption** — The crawler reads one public page for its title. It does not certify that a URL is safe or reachable. LoafLink generates and reserves the short code.

**Endpoint** — `/short-links`

**Method** — `POST`

**Authentication** — LoafLink account access token or an app access token with `short_links:create`. Resolve the resource owner from the credential.

**Request body** — Example using the destination page’s title.

```json
{
  "original_url": "https://example.com/about",
  "path_style": "title",
  "copy_format": "title-link"
}
```

**Validation rules**

| Field          | Required         | Nullable              | Validation                                                                                               |
| -------------- | ---------------- | --------------------- | -------------------------------------------------------------------------------------------------------- |
| `original_url` | Yes              | No                    | Absolute HTTP or HTTPS URL with a host.                                                                  |
| `title`        | No               | Yes                   | Supply 1–80 characters after trimming, or omit the field or send `null` to request a page title.         |
| `path_style`   | No               | No                    | `automatic` (default), `title`, `destination`, or `custom`.                                              |
| `custom_path`  | In `custom` mode | Outside `custom` mode | In `custom` mode, supply a non-blank ending up to 64 characters. In other modes, omit it or send `null`. |
| `copy_format`  | No               | No                    | `link` (default) or `title-link`.                                                                        |
| `domain`       | No               | Yes                   | Hostname up to 253 characters. The public URL uses the configured origin.                                |

Reject unknown fields. A request containing only `original_url` uses automatic mode.

**How LoafLink creates the link**

1. Trim surrounding whitespace from `original_url`. In automatic mode, look up the exact trimmed URL globally. If found, associate the current user with that saved link and return it without fetching the page or changing its settings.
2. For a new link, keep the user’s title if supplied. Otherwise, try the page title lookup below. Keep the original destination URL unchanged.
3. Choose an ending using the table below. Save the link and reserve its code together in one database transaction.

| Path style    | How to choose the ending                                                                                                                                                              |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `automatic`   | Generate a unique short code, even when a page title is available.                                                                                                                    |
| `title`       | Turn the saved title into a URL-friendly ending. For example, `About Us` becomes `about-us`. If no usable title is available, generate a short code and keep `path_style` as `title`. |
| `destination` | Derive the ending from the original URL’s host or path.                                                                                                                               |
| `custom`      | Use the exact requested ending. Return `409` if it is reserved, active or retired.                                                                                                    |

Retry generated endings on collision. Never reassign a retired code.

**Shared links** — Automatic links are shared globally by exact `original_url`. Customized links are reused globally only when `original_url`, `domain`, `path_style`, `custom_path`, `title`, and `copy_format` all match. Every account that creates or reuses a link is associated with it in `short_url_users`, so the link appears in that account’s My Loaves list. Analytics remain attached to the shared link and therefore show combined clicks.

**Page title lookup**

- Fetch only public HTTP(S) destinations on standard ports. Reject embedded credentials for fetching. Check all resolved IPv4 and IPv6 addresses and connect only to a validated public address. Block internal, loopback, link-local and cloud metadata addresses.
- Disable automatic redirects. Follow at most three redirects manually, repeating the same checks before each connection. Never forward user credentials or cookies.
- Allow three seconds total and read at most 256 KiB of decoded HTML. Do not run JavaScript or follow links on the page.
- On a successful HTML response, prefer `og:title`, then HTML `<title>`. Collapse whitespace and store at most 80 characters as plain text.
- If fetching is blocked, times out, fails or yields no title, save `title: null` and continue. For `title-link`, copy just the link when no title is available.

**Example** — Suppose the page contains `<title>About Us</title>` and the ending `about-us` is available.

**Response**

- `201 Created` for a new link.
- `200 OK` with `reused: true` when an automatic link is reused.

```json
{
  "shortlink_id": 42,
  "original_url": "https://example.com/about",
  "short_link_url": "https://loaf.example/about-us",
  "short_code": "about-us",
  "title": "About Us",
  "path_style": "title",
  "custom_path": null,
  "copy_format": "title-link",
  "clicks": 0,
  "is_active": true,
  "expires_at": null,
  "created_at": "2026-11-29T14:30:00Z",
  "reused": false
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `403` if the app lacks the creation scope.
- `409` if the requested ending is already in use.
- `422` for missing or invalid fields, or incompatible options.

**Short Link Creation Notes**

- If two automatic requests race for the same owner and URL, return the winning record with its original settings and click count. The second request returns `200` with `reused: true`.
- Read the current `short_code` from the short code registry and combine it with the configured origin to build `short_link_url`.
- Creating custom links with different available endings gives each link its own `shortlink_id`, even for the same `original_url`. A current or retired ending already in the registry returns `409`.
- To change the ending of an existing link, use the update endpoint in section 3.3. It keeps the same `shortlink_id` and click history, and retires the previous code.

**Read a saved short link**

Use the `shortlink_id` from the creation response with authenticated `GET /short-links/{shortlink_id}`. See [section 6.4](#64-get-a-saved-resource) for the response. Reading a link does not record a click.

#### 3.2. Redirect from a short link

**Purpose** — Record a click and send the visitor to the saved destination.

**Endpoint** — `/{short_code}`

**Method** — `GET`

**Authentication** — None.

**Path parameter** — `short_code` is the public code in the address.

**Response**

- `302 Found` with the destination in `Location`.

**Example response header** — `Location: https://example.com/about`

**Errors**

- `404` for an unknown code.
- `410` for a retired short code or an inactive or expired resource.

**Redirect Notes**

- The route uses the public origin. Reserve system paths when assigning short codes.
- Insert one analytics event for the successful redirect.

#### 3.3. Update a custom short link

**Purpose** — Replace an existing custom short link’s editable settings and keep its click history.

**Endpoint** — `/short-links/{shortlink_id}`

**Method** — `PUT`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — `shortlink_id` is the internal ID of the user's active custom link.

**Request body**

```json
{
  "title": "About Us",
  "copy_format": "title-link",
  "custom_path": "efg"
}
```

**Validation rules**

Send all three fields in the table. Submit the current value for each setting you want to keep. Fields outside the table, including `original_url`, are read-only or unsupported for this request.

| Field         | Nullable | Validation                                         |
| ------------- | -------- | -------------------------------------------------- |
| `title`       | Yes      | Text up to 80 characters. Send `null` to clear it. |
| `copy_format` | No       | `link` or `title-link`.                            |
| `custom_path` | No       | Non-blank ending up to 64 characters.              |

**Response**

- `200 OK` with the updated link and the same `shortlink_id`.

```json
{
  "shortlink_id": 42,
  "original_url": "https://example.com/about",
  "short_link_url": "https://loaf.example/efg",
  "short_code": "efg",
  "title": "About Us",
  "copy_format": "title-link",
  "path_style": "custom",
  "custom_path": "efg",
  "is_active": true,
  "clicks": 7
}
```

**Errors**

- `401` for an invalid session.
- `404` if the link is missing or belongs to another user.
- `409` if the link is inactive or expired, or the requested ending is in use or reserved.
- `422` for a non-custom link or a missing, invalid, or unsupported field.

**Short Link Update Notes**

- In My Loaves, load the current settings before editing and show a confirmation when the address changes. If the submitted ending matches the current ending, keep that code. If all three settings match, return the existing record without writing a change.
- In one transaction, retire the previous code, assign the new code, and update the same short link record. Lock the link record and compare the submitted ending to the current one before applying the change. If the new code is unavailable, roll back the transaction and preserve the existing address.
- The old address returns `410 Gone`. The new address uses the same resource ID, so past and future clicks appear in the same Analytics history.
- Use the schema’s `short_codes` registry to reserve current and retired codes. Creation and updates both check these reservations.

---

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
| `corners`      | No       | No       | `square` (default), `round`, or `cat`.                                                    |
| `color`        | No       | No       | Six-digit hex color from the designer palette, with a leading `#`. Defaults to `#6b321d`. |
| `frame`        | No       | No       | `none` (default), `border`, or `cat`.                                                     |
| `caption`      | No       | No       | `none` (default), `text`, `pill`, or `arrow`.                                             |

Omit optional fields to use their defaults or leave nullable fields unset. Reject unknown fields.

**Response**

- `201 Created`

```json
{
  "qrcode_id": 57,
  "user_id": 42,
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
- `422` for missing or invalid fields or unsupported design values.
- `503` if the server cannot allocate a unique tracking code after ten attempts.

**QR Code Creation Notes**

- Creation saves `qr_code_url` with its leading slash and route prefix, for example `/q/qr123`. Reusing a matching QR code or calling `GET /qr-codes/{qrcode_id}` returns that same path. Use it directly for the redirect in section 4.3.
- Reuse the newest active, unexpired record with the same owner, destination, title and design settings. A different design can share the same destination. The current route returns `201` for both creation and reuse.

**Read a saved QR code**

Send an authenticated `GET /qr-codes/{qrcode_id}` with a positive integer ID, for example `GET /qr-codes/57`. The response is `200 OK` with the same fields shown above and the current scan total. Missing records and records owned by someone else return `404`. Reading the record does not register a scan.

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

---

### 5. Barcode Endpoints

#### 5.1. Create a barcode

**Purpose** — Create a saved Code 128 barcode and assign its tracking address.

**Endpoint** — `/barcodes`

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
  "caption": "text",
  "custom_caption": "Visit our site"
}
```

**Validation rules**

| Field            | Required | Nullable | Validation                                                                                |
| ---------------- | -------- | -------- | ----------------------------------------------------------------------------------------- |
| `original_url`   | Yes      | No       | Absolute HTTP or HTTPS URL with a host.                                                   |
| `title`          | No       | Yes      | Text up to 80 characters.                                                                 |
| `height`         | No       | No       | `standard` (default), `short`, or `tall`.                                                 |
| `color`          | No       | No       | Six-digit hex color from the designer palette, with a leading `#`. Defaults to `#000000`. |
| `frame`          | No       | No       | `none` (default), `border`, or `cat`.                                                     |
| `caption`        | No       | No       | `none` (default), `text`, `pill`, or `arrow`.                                             |
| `custom_caption` | No       | Yes      | Text up to 20 characters. A visible caption without custom text uses “Scan me.”           |

Omit optional fields to use their defaults or leave nullable fields unset. Reject unknown fields.

**Response**

- `201 Created`

```json
{
  "barcode_id": 68,
  "original_url": "https://example.com/about",
  "barcode_url": "https://loaf.example/b/bar456",
  "tracking_code": "bar456",
  "title": "About Us",
  "height": "standard",
  "color": "#000000",
  "frame": "none",
  "caption": "text",
  "custom_caption": "Visit our site",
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

- The server encodes the public tracking address (`barcode_url`) in the image and saves the destination as `original_url`.
- Different barcode records may share the same destination.

#### 5.2. Get a barcode image

**Purpose** — Render the saved barcode with its current style for viewing or download.

**Endpoint** — `/barcodes/{barcode_id}/image`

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

- A scan is recorded when the public tracking address is opened and the redirect succeeds.

#### 5.3. Redirect from a barcode

**Purpose** — Record a scan and send the visitor to the saved destination.

**Endpoint** — `/b/{tracking_code}`

**Method** — `GET`

**Authentication** — None.

**Path parameter** — `tracking_code` is the public code in the barcode address. For example, scanning the barcode from section 5.1 opens `https://loaf.example/b/bar456`, where `bar456` identifies the saved record.

**Response**

- `302 Found` with the saved `original_url` in the `Location` header.

**Example response header** — `Location: https://example.com/about`

**Errors**

- `404` for an unknown code.
- `410` for an inactive or expired resource.

**Redirect Notes**

- The public `/b/` route looks up the barcode by `tracking_code` and redirects to the `original_url` saved in section 5.1. In the example, the visitor lands at `https://example.com/about`.
- Insert one analytics event for the successful redirect.

---

### 6. My Loaves

#### 6.1. List saved short links

**Purpose** — Return the signed-in user’s short links for My Loaves.

**Endpoint** — `/short-links`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Query parameters and validation**

| Parameter | Default      | Validation                                               |
| --------- | ------------ | -------------------------------------------------------- |
| `page`    | `1`          | Positive integer.                                        |
| `limit`   | `20`         | Positive integer indicating the number of rows per page. |
| `sort`    | `created_at` | `created_at` or `clicks`.                                |
| `order`   | `desc`       | `asc` (ascending) or `desc` (descending).                |

**Response**

- `200 OK`. An empty page has an empty `items` array.

```json
{
  "page": 1,
  "limit": 20,
  "total": 1,
  "items": [
    {
      "shortlink_id": 42,
      "original_url": "https://example.com/about",
      "short_link_url": "https://loaf.example/about-us",
      "short_code": "about-us",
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
- `422` for an invalid page, limit, sort field, or sort order.

**List Notes**

- Use the internal record ID as a tie-breaker for stable pagination.

#### 6.2. List saved QR codes

**Purpose** — Return the signed-in user’s QR codes for My Loaves.

**Endpoint** — `/qr-codes`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Query parameters and validation**

| Parameter | Default      | Validation                                               |
| --------- | ------------ | -------------------------------------------------------- |
| `page`    | `1`          | Positive integer.                                        |
| `limit`   | `20`         | Positive integer indicating the number of rows per page. |
| `sort`    | `created_at` | `created_at` or `scans`.                                 |
| `order`   | `desc`       | `asc` (ascending) or `desc` (descending).                |

**Response**

- `200 OK`. An empty page has an empty `items` array.

```json
{
  "page": 1,
  "limit": 20,
  "total": 1,
  "items": [
    {
      "qrcode_id": 57,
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
  ]
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `422` for an invalid page, limit, sort field, or sort order.

**List Notes**

- Use the internal record ID as a tie-breaker for stable pagination.
- `qr_code_url` is the saved path `/q/{tracking_code}`. Its tracking code is unique among QR codes.

#### 6.3. List saved barcodes

**Purpose** — Return the signed-in user’s barcodes for My Loaves.

**Endpoint** — `/barcodes`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Query parameters and validation**

| Parameter | Default      | Validation                                               |
| --------- | ------------ | -------------------------------------------------------- |
| `page`    | `1`          | Positive integer.                                        |
| `limit`   | `20`         | Positive integer indicating the number of rows per page. |
| `sort`    | `created_at` | `created_at` or `scans`.                                 |
| `order`   | `desc`       | `asc` (ascending) or `desc` (descending).                |

**Response**

- `200 OK`. An empty page has an empty `items` array.

```json
{
  "page": 1,
  "limit": 20,
  "total": 1,
  "items": [
    {
      "barcode_id": 68,
      "original_url": "https://example.com/about",
      "barcode_url": "https://loaf.example/b/bar456",
      "tracking_code": "bar456",
      "title": "About Us",
      "height": "standard",
      "color": "#000000",
      "frame": "none",
      "caption": "text",
      "custom_caption": "Visit our site",
      "scans": 0,
      "is_active": true,
      "expires_at": null,
      "created_at": "2026-11-29T14:30:00Z"
    }
  ]
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `422` for an invalid page, limit, sort field, or sort order.

**List Notes**

- Use the internal record ID as a tie-breaker for stable pagination.
- `barcode_url` is the public address under `/b/{tracking_code}`. Its tracking code is unique among barcodes. The UI labels `title` as **Barcode name**.

#### 6.4. Get a saved resource

**Purpose** — Read one saved item, including its design or sharing settings.

**Endpoint** — `/{resource_type}/{resource_id}`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameters and validation**

| Parameter       | Validation                                                          |
| --------------- | ------------------------------------------------------------------- |
| `resource_type` | `short-links`, `qr-codes`, or `barcodes`.                           |
| `resource_id`   | Positive internal integer record ID for the selected resource type. |

**Response**

- `200 OK` with the saved resource. For example, `GET /short-links/42` returns the settings, current status and all-time click count shared across accounts. The `user_id` identifies the caller. The caller must have a matching row in `short_url_users`, including when the link is inactive or expired.

```json
{
  "shortlink_id": 42,
  "user_id": "3",
  "original_url": "https://example.com/about",
  "short_link": "/loaflink/about-us",
  "short_code": "loaflink/about-us",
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
```

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the record is missing or the caller has no access to it.
- `409` if a saved short link is missing its public code or URL.
- `422` for invalid path parameters.

#### 6.5. Change a resource's status

**Purpose** — Set the desired active status of an existing short link, QR code, or barcode.

**Endpoint** — `/{resource_type}/{resource_id}/status`

**Method** — `PUT`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameters and validation**

| Parameter       | Validation                                                          |
| --------------- | ------------------------------------------------------------------- |
| `resource_type` | `short-links`, `qr-codes`, or `barcodes`.                           |
| `resource_id`   | Positive internal integer record ID for the selected resource type. |

**Request body**

```json
{
  "is_active": false
}
```

**Validation rules**

| Field       | Required | Nullable | Validation                                                                      |
| ----------- | -------- | -------- | ------------------------------------------------------------------------------- |
| `is_active` | Yes      | No       | Boolean. Send `true` to enable the item or `false` to suspend public redirects. |

Send exactly one field, `is_active`. Missing or extra fields and non-boolean values return `422`.

**Response**

- `200 OK` with the updated resource.

**Errors**

- `401` for an invalid session.
- `404` if the resource is missing or belongs to another account.
- `422` for invalid path parameters or a missing, invalid, or unsupported request field.

**Status Change Notes**

- Changing `is_active` preserves the resource ID, expiry, and analytics events.
- A repeat request with the saved value returns the current resource without changing its timestamps. Enabling an expired item leaves its expiry in place.

#### 6.6. Permanently delete a resource

**Purpose** — Permanently remove an owned item and its associated analytics events.

**Endpoint** — `/{resource_type}/{resource_id}`

**Method** — `DELETE`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameters and validation**

| Parameter       | Validation                                                          |
| --------------- | ------------------------------------------------------------------- |
| `resource_type` | `short-links`, `qr-codes`, or `barcodes`.                           |
| `resource_id`   | Positive internal integer record ID for the selected resource type. |

**Response**

- `204 No Content`.

**Errors**

- `401` if credentials are invalid or expired.
- `404` if the record is missing or belongs to another account.
- `422` for invalid path parameters.

**Permanent Deletion Notes**

- My Loaves asks for explicit confirmation before calling this endpoint.
- Deletion removes the item and its associated analytics events.
- The former public address returns `404`, or `410` if the code is separately reserved as retired.

---

### 7. Analytics

#### 7.1. Get the analytics overview

**Purpose** — Return totals, daily activity, and top resources across resources owned by the signed-in account.

**Endpoint** — `/analytics/summary`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Query parameters and validation**

| Parameter    | Required          | Validation                                                             |
| ------------ | ----------------- | ---------------------------------------------------------------------- |
| `start_date` | With `end_date`   | First included day. Use a valid calendar date in `YYYY-MM-DD` format.  |
| `end_date`   | With `start_date` | Last included day. Use a valid calendar date on or after `start_date`. |

Omit both dates to use the seven calendar days ending today in UTC. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "UTC",
  "total_short_links": 1,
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
  "top_short_links": [
    {
      "shortlink_id": 42,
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

- **Date range.** Use UTC. Include events from midnight UTC on `start_date` up to, but excluding, midnight UTC on the day after `end_date`. The response reports the date range and `timezone: "UTC"`.
- **Resource counts.** `total_short_links`, `total_qr_codes`, and `total_barcodes` count currently owned resources, including inactive items, independently of the selected date range.
- **Activity counts.** Clicks and scans count recorded redirect events for the selected period. The same visitor may generate multiple events. Outside Analytics reports, resource response fields `clicks` and `scans` show all-time totals derived from the event table. Image views and downloads are excluded. Daily series include every selected date, with zero counts on days without activity.
- **Rankings and comparison.** Rank each resource type by its event count in the selected period. To compare periods, request the immediately preceding range with the same number of calendar days.
- **Deactivation and deletion.** Deactivation preserves past events. Permanent deletion removes the item and its events from subsequent reports.
- **Visitor breakdowns.** Group events by source, browser, and device when available. Group missing attributes separately as unknown.

#### 7.2. Get short link analytics

**Purpose** — Inspect clicks and visitor breakdowns for one owned short link.

**Endpoint** — `/analytics/short-links/{shortlink_id}`

**Method** — `GET`

**Authentication** — LoafLink account access token in the Authorization header.

**Path parameter** — `shortlink_id` must be a positive internal integer ID for this resource type.

**Query parameters and validation**

| Parameter    | Required          | Validation                                                             |
| ------------ | ----------------- | ---------------------------------------------------------------------- |
| `start_date` | With `end_date`   | First included day. Use a valid calendar date in `YYYY-MM-DD` format.  |
| `end_date`   | With `start_date` | Last included day. Use a valid calendar date on or after `start_date`. |

Omit both dates to use the seven calendar days ending today in UTC. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "shortlink_id": 42,
  "title": "About Us",
  "original_url": "https://example.com/about",
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "UTC",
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

#### 7.3. Get QR code analytics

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

Omit both dates to use the seven calendar days ending today in UTC. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "qrcode_id": 57,
  "title": "About Us",
  "original_url": "https://example.com/about",
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "UTC",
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

#### 7.4. Get barcode analytics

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

Omit both dates to use the seven calendar days ending today in UTC. See [Reporting Notes](#reporting-notes) for how dates and counts are calculated.

**Response**

- `200 OK`

```json
{
  "barcode_id": 68,
  "title": "About Us",
  "original_url": "https://example.com/about",
  "start_date": "2026-11-28",
  "end_date": "2026-11-29",
  "timezone": "UTC",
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

### 8. Bulk Upload

#### 8.1. Review a batch

**Purpose** — Validate upload or paste input and identify which rows can be processed.

**Endpoint** — `/bulk/review`

**Method** — `POST`

**Authentication** — LoafLink account access token in the Authorization header.

**Request formats**

| Source             | Content type          | Fields                                                            |
| ------------------ | --------------------- | ----------------------------------------------------------------- |
| Upload CSV or XLSX | `multipart/form-data` | `file`, `output_type`, optional `batch_defaults` as a JSON string |
| Paste URLs         | `application/json`    | `output_type`, optional `batch_defaults`, and `rows`              |

**Request body**

```json
{
  "output_type": "short-links",
  "batch_defaults": {
    "path_style": "automatic"
  },
  "rows": [
    {
      "row": 2,
      "original_url": "https://example.com/about",
      "title": "About Us"
    },
    {
      "row": 3,
      "original_url": "example.com/contact"
    }
  ]
}
```

**Validation rules**

| Field            | Required         | Nullable | Validation                                                                                                                                          |
| ---------------- | ---------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `output_type`    | Yes              | No       | `short-links`, `qr-codes`, or `barcodes`.                                                                                                           |
| `file`           | File upload only | No       | One CSV or XLSX file within the configured size limit. The header row must include `original_url`.                                                  |
| `rows`           | Paste only       | No       | Nonempty array of objects. Each object must include a unique positive source row number in `row`.                                                   |
| `batch_defaults` | No               | No       | Output settings that fill blank fields across the batch. Send a JSON object for paste input or a JSON-encoded object in the form field for uploads. |

- **File layout.** Read the first worksheet for XLSX. Use the first row as headers. Accept bare field names and the template headers with parenthetical guidance. Keep original source row numbers.
- **Row values.** Each row requires an absolute HTTP or HTTPS `original_url`. Apply the field rules from the selected resource’s creation endpoint in sections 3.1, 4.1, or 5.1. A nonblank row value overrides the batch default. Otherwise use the batch default or the resource default.
- **Validation results.** Invalid row values appear as `invalid` rows in the `200` review response. Invalid request fields, missing required headers, or invalid batch defaults return `422`.

**Response**

- `200 OK` with normalized rows, issue details, and counts.

```json
{
  "total": 2,
  "ready": 1,
  "invalid": 1,
  "rows": [
    {
      "row": 2,
      "status": "ready",
      "values": {
        "original_url": "https://example.com/about",
        "title": "About Us",
        "path_style": "automatic"
      }
    },
    {
      "row": 3,
      "status": "invalid",
      "error": {
        "code": "invalid_url",
        "field": "original_url",
        "message": "Enter a complete HTTP or HTTPS URL."
      }
    }
  ]
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `400` if the file cannot be read.
- `413` if it exceeds the configured size.
- `415` for an unsupported file type.
- `422` for an invalid request, a missing required header, or invalid batch defaults.

**Review Notes**

- The frontend splits pasted URLs on commas and sends one object per input entry.
- Review validates input and returns feedback before any resources are created.

#### 8.2. Start batch processing

**Purpose** — Queue a reviewed batch and return a job ID for progress tracking.

**Endpoint** — `/bulk/jobs`

**Method** — `POST`

**Authentication** — LoafLink account access token in the Authorization header.

**Request header** — Send an `Idempotency-Key` for each submission. Reuse the key when retrying the same request.

**Request body**

```json
{
  "output_type": "short-links",
  "batch_defaults": { "path_style": "automatic" },
  "rows": [
    {
      "row": 2,
      "original_url": "https://example.com/about",
      "title": "About Us"
    },
    { "row": 3, "original_url": "https://example.com/contact" }
  ]
}
```

**Validation rules**

| Field            | Required | Nullable | Validation                                                                                                                             |
| ---------------- | -------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `output_type`    | Yes      | No       | `short-links`, `qr-codes`, or `barcodes`.                                                                                              |
| `batch_defaults` | No       | No       | Object with output settings that fill blank fields, using the same rules as batch review. Omit it when no shared overrides are needed. |
| `rows`           | Yes      | No       | Nonempty array of objects. Each object must include a unique positive source row number in `row`.                                      |

Validate the request envelope before queuing the job. During processing, revalidate each row using the same field and default rules as batch review. Report individual row failures in section 8.4.

**Response**

- `202 Accepted` with a job ID and a `Location` header pointing to its status endpoint. A retry with the same key and payload returns the same job ID.

```json
{
  "job_id": "d7cf6d84-4f6b-4d91-bbc2-9456348fc746"
}
```

**Errors**

- `401` if credentials are invalid or expired.
- `409` if the key was already used for a different payload by the same account.
- `422` for a missing key or invalid batch envelope.

#### 8.3. Get batch progress

**Endpoint** — `/bulk/jobs/{job_id}`

**Method** — `GET`

**Authentication** — LoafLink account access token for the job owner.

**Path parameter** — `job_id` must be a valid Universally Unique Identifier (UUID).

**Response**

- `200 OK` with the current status and row counts.

```json
{
  "job_id": "d7cf6d84-4f6b-4d91-bbc2-9456348fc746",
  "output_type": "short-links",
  "status": "processing",
  "total": 2,
  "processed": 1,
  "created": 1,
  "reused": 0,
  "failed": 0
}
```

**Errors**

- `401` for invalid or expired credentials.
- `404` if the job is missing or belongs to another account.
- `422` for an invalid job ID.

**Progress Notes**

- Job status applies to the whole batch. It is `queued` before processing starts, `processing` while the batch is underway, and `completed` when every row has a final outcome, including when some or all rows fail. Query section 8.4 for individual row statuses.
- The progress bar uses `processed / total`. The processed count is the sum of created, reused, and failed rows.
- Poll progress and visible row results about every two seconds while the batch is active. Fetch the final rows when the job completes, then stop polling. Keep the job ID in the progress page URL so a reload can resume tracking.

#### 8.4. List batch rows

**Endpoint** — `/bulk/jobs/{job_id}/rows`

**Method** — `GET`

**Authentication** — LoafLink account access token for the job owner.

**Parameters and validation**

| Parameter | In    | Validation                                                                         |
| --------- | ----- | ---------------------------------------------------------------------------------- |
| `job_id`  | Path  | A valid Universally Unique Identifier (UUID) for the batch job.                    |
| `page`    | Query | Positive integer. Defaults to `1`.                                                 |
| `limit`   | Query | Integer from 1 to 100. Defaults to `20`.                                           |
| `status`  | Query | Optional filter. Accepts `queued`, `processing`, `created`, `reused`, or `failed`. |

**Response**

- `200 OK` with rows ordered by source row number. Successful rows provide `output_item_id` and `output_url`. Failed rows provide `error` with a code and message.

```json
{
  "page": 1,
  "limit": 20,
  "total": 2,
  "items": [
    {
      "row": 2,
      "original_url": "https://example.com/about",
      "status": "created",
      "output_item_id": 42,
      "output_url": "https://loaf.example/abc123"
    },
    {
      "row": 3,
      "original_url": "https://example.com/contact",
      "status": "processing"
    }
  ]
}
```

**Errors**

- `401` for invalid or expired credentials.
- `404` if the job is missing or belongs to another account.
- `422` for an invalid job ID, pagination value, or status filter.

**Batch Processing Notes**

- A submitted batch has one job record and one row record per input entry. Use `job_id` to list its rows and the returned `row` number to match each result to its input.
- The database keeps the original URL and per-row settings together in `row_input`. The row list returns `original_url` directly for display.
- A row’s `output_item_id` identifies the created or reused item. Read it as a `shortlink_id`, `qrcode_id`, or `barcode_id` according to the job’s `output_type`. The row also stores the public URL returned at processing time.

- Store the job and row state in the existing database using `bulk_jobs` and `bulk_upload_rows`. Store generated resources in the Short Links, QR Codes, and Barcodes tables.
- Process rows using the single-resource creation rules. Commit each successful resource and its row result together so a worker retry cannot create a duplicate for the same job row. A failed row leaves other results intact.
- Use the row results for the results CSV. To retry failures, submit only those rows in a new job with a new idempotency key.

---

### 9. Integrations

#### 9.1. List supported integrations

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
      "scopes": ["short_links:create", "qr_codes:create", "barcodes:create"]
    },
    {
      "app_key": "zapier",
      "name": "Zapier",
      "scopes": ["short_links:create", "qr_codes:create", "barcodes:create"]
    }
  ]
}
```

The catalog lists each app’s available scopes. A connected app can use the subset approved by the user.

#### 9.2. List active app grants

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
      "scopes": ["short_links:create", "qr_codes:create", "barcodes:create"],
      "created_at": "2026-11-29T14:30:00Z",
      "revoked_at": null
    }
  ]
}
```

**Errors**

- `401` if credentials are invalid or expired.

Return grants with `revoked_at = null`. Do not include token values or token digests.

#### 9.3. Start app authorization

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
| `scope`                                   | Space-separated scopes supported by the registered app: `short_links:create`, `qr_codes:create`, and `barcodes:create`. Request only the scopes needed. |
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

#### 9.4. Issue or refresh an app token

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
  "scope": "short_links:create qr_codes:create barcodes:create"
}
```

**Errors**

- `400` with an OAuth error for an invalid, expired, or reused code or refresh token.
- `401` for failed confidential-client authentication.
- `503` if the authorization code store is temporarily unavailable during a code exchange.

**Token Exchange Notes**

- Check the authorization code’s bindings and atomically consume it in Redis before issuing tokens. Recheck the active grant and approved scopes in the PostgreSQL transaction that issues tokens. If an exchange fails after consuming the code, start a new authorization.
- A missing, expired, or consumed code returns `400` with `invalid_grant`. App tokens and their digests are managed in PostgreSQL. Refresh checks the active grant and rotates the refresh token in one transaction.

#### 9.5. Disconnect an app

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
- Website sessions, password reset state, app grants and tokens, and batch progress use PostgreSQL. Short-lived OAuth authorization codes use Redis, with the exchange rules in section 9.

## Environment Variables

| Variable                       | Purpose                                                                    |
| ------------------------------ | -------------------------------------------------------------------------- |
| `DATABASE_URL`                 | PostgreSQL connection string                                               |
| `REDIS_URL`                    | Redis connection string for caches and temporary OAuth authorization codes |
| `PUBLIC_ORIGIN`                | Origin used to construct public links                                      |
| `APP_ACCESS_TOKEN_TTL`         | Lifetime of an integration access token                                    |
| `APP_REFRESH_TOKEN_TTL`        | Lifetime of an integration refresh token                                   |
| `GOOGLE_CLIENT_ID`             | Google ID token audience                                                   |
| `SESSION_SIGNING_SECRET`       | Key used to sign LoafLink session tokens                                   |
| `ACCOUNT_IDLE_TIMEOUT_SECONDS` | Website inactivity limit, set to `1800`                                    |

## Title Handling

Use a supplied title when present. A blank title may stay blank. Automatic website title extraction from SmartURL is optional and is outside this first contract.
