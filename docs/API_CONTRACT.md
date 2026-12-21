# LimkoBot — API Contract (Phase 1)

Definitive contract for all LimkoBot endpoints: method, auth requirement, request fields, and response fields.
Field names match the implemented schema (see [`docs/SYSTEM_SPECS.md`](./SYSTEM_SPECS.md) Section 3):
`students`, `student_otps`, `users`, `documents`, `conversation_logs`, `document_requests`,
`sentiment_flags`.

- Base URL (dev): `http://localhost:8000` · (prod): `$BACKEND_URL`
- All endpoints return JSON unless stated otherwise.
- Auth: `Authorization: Bearer <access_token>` for endpoints marked **Yes**.
- OTP is 6 digits; phone numbers are E.164 (`+260...`).

## Endpoint overview

| # | Method | Path                 | Auth | Description                                                  |
|---|--------|----------------------|------|--------------------------------------------------------------|
| 1 | GET    | `/webhook/whatsapp`  | No   | Meta verification challenge                                   |
| 2 | POST   | `/webhook/whatsapp`  | No   | Incoming messages, Meta WhatsApp Cloud API (JSON body)       |
| 3 | POST   | `/auth/otp/request`  | No   | Request 6-digit OTP by phone                                  |
| 4 | POST   | `/auth/otp/verify`   | No   | Verify OTP → JWT access token                                 |
| 5 | POST   | `/chat/ask`          | Yes  | Answer a question (routes to rule-based or RAG)               |
| 6 | POST   | `/documents/request` | Yes  | Student requests a document                                   |
| 7 | GET    | `/documents/status`  | Yes  | List a student's document requests + status                   |
| 8 | POST   | `/admin/knowledge-base` | Yes | Admin uploads a knowledge-base document (RAG ingest)        |
| 9 | GET    | `/admin/flags`       | Yes  | List sentiment flags raised on messages                       |
| 10 | POST  | `/auth/staff/login`  | No   | Dashboard staff login (email + password) -> JWT              |
| 11 | GET   | `/auth/me`           | Yes  | Current account (accepts a staff JWT or a student JWT)       |
| 12 | GET   | `/documents`         | Yes  | Admin: list knowledge-base documents (CRUD is admin-only)    |
| 13 | POST  | `/auth/staff/unlock` | Yes  | Admin: clear staff login throttling for an email (and optional IP) |
| 14 | GET/POST/PATCH/DELETE | `/admin/media[/{media_id}]` | Yes | Admin: list, upload, update or delete private media assets |

**Yes** = `Authorization: Bearer <token>`. Admin routes (`/admin/*`, `/documents` CRUD,
`/auth/staff/unlock`) require a staff token whose `role` is `admin` (**403** otherwise).
`/chat/ask`, `/documents/request` and `/documents/status` require a **student** JWT
(24-hour token from `/auth/otp/verify`) and only accept the caller's own `phone_number`
(**403** when the payload names another number).

**Client IP behind the proxy:** authentication limits read `X-Forwarded-For` (Render's
proxy sets it) and trust the Nth entry from the right, where `N` is
`TRUSTED_PROXY_COUNT` (default `1`). Set `TRUSTED_PROXY_COUNT=0` to ignore the header and
use the socket peer; raise it (e.g. to `2`) when another proxy such as Cloudflare is added
in front of Render. Left-most entries are client-controlled and ignored. Production startup
also requires `JWT_SECRET_KEY` to be at least 32 characters and non-default
(alongside `WHATSAPP_APP_SECRET`).

---

## 1. `GET /webhook/whatsapp` — Meta verification

Meta `GET`s this URL when you click **Verify and save** in the app dashboard. Echo the challenge to prove the endpoint is ours.

Auth: **No**

Query params:

| Field            | Type   | Required | Description                          |
|------------------|--------|----------|--------------------------------------|
| `hub.mode`       | string | Yes      | Must be `subscribe`                  |
| `hub.verify_token` | string | Yes    | Must equal `WEBHOOK_VERIFY_TOKEN` (env) |
| `hub.challenge`  | string | Yes      | Opaque value echoed back              |

Response — **200** `text/plain`: the challenge value verbatim. **403** on mismatch.

---

## 2. `POST /webhook/whatsapp` — incoming message

Meta `POST`s a **JSON** payload (not form-encoded) per event. Returns `200` immediately; processing is asynchronous.

Auth: **No** — Meta's `X-Hub-Signature-256` HMAC is verified whenever `WHATSAPP_APP_SECRET` is set (production requires it).

Representative request body (only fields we read):

| Field (path)                                    | Type   | Description                          |
|-------------------------------------------------|--------|--------------------------------------|
| `entry[0].id`                                    | string | Business account ID                  |
| `entry[0].changes[0].value.messaging_product`    | string | `whatsapp`                           |
| `entry[0].changes[0].value.metadata.display_phone_number` | string | Sender display number        |
| `entry[0].changes[0].value.metadata.phone_number_id`      | string | Our phone number ID        |
| `entry[0].changes[0].value.contacts[0].profile.name`      | string | Sender profile name        |
| `entry[0].changes[0].value.contacts[0].wa_id`             | string | Sender WhatsApp ID         |
| `entry[0].changes[0].value.messages[0].from`              | string | Sender number (E.164)      |
| `entry[0].changes[0].value.messages[0].id`                | string | Message ID (`wamid...`)    |
| `entry[0].changes[0].value.messages[0].timestamp`         | string | Unix timestamp             |
| `entry[0].changes[0].value.messages[0].type`              | string | `text` (only type handled) |
| `entry[0].changes[0].value.messages[0].text.body`         | string | Message text               |

The `statuses[]` variant has **no** `messages[]` — webhook must return `200` and do nothing.

Response — **200** `text/plain` `OK`. Never error to Meta (retries).

Side effects (schema): upsert `students` on `phone_number`; each turn logged to `conversation_logs`
(`message_text`, `intent_type`, `sentiment_score`); route to `process_message(from, body)`.

### Conversation navigation (whole-message commands)

Matching ignores surrounding whitespace, case and trailing punctuation. Commands are handled after
onboarding and before personal/structured replies, and on the in-memory fallback path.

| Command | Accepted text | Behavior |
|---------|---------------|----------|
| Back    | `back`, `go back`, `previous` | Pop the top frame and re-render the previous frame; popping the last non-menu frame renders the main menu; at the root reply `You're at the start of the menu. Type *menu* for options.` |
| Cancel  | `cancel`, `stop`, `never mind` | Only when a flow is active: clear the navigation stack, clear `pending_intent`, and invalidate pending OTPs and WhatsApp verifications. Otherwise falls through to normal replies. Replies `Cancelled. Nothing was changed.` |
| Resume  | `resume`, `continue` | Within the 24-hour state TTL, re-render the top frame or resume `pending_intent` (identity/registration re-checked); with nothing to resume it falls through to normal replies. |

Frames are stored as keys-only entries (`screen`, `flow`, `key`) in `conversation_states.data.nav_stack`
(depth limit 8), persisted through `state_store.mutate` with optimistic version CAS on
`conversation_states.version`. Menu frames render from `reply_engine.WELCOME_TEXT`; content frames
re-render via `menu_service.item_for_key` and the existing reply engine. Message handling is
idempotent per WhatsApp message ID (`data.last_nav_message_id` / `data.last_nav_reply`); a duplicate
delivery returns the cached reply without changing the stack.

---

## 3. `POST /auth/otp/request` — request OTP

Auth: **No**

Request body (schema `OTPRequest`):

| Field         | Type   | Required | Constraint                | Persists to              |
|---------------|--------|----------|---------------------------|--------------------------|
| `phone_number`| string | Yes      | E.164 (`^\+\d{10,15}$`)  | `students.phone_number`  |

Response — **200** (schema `OTPRequestSent`):

| Field                | Type | Example                 |
|----------------------|------|-------------------------|
| `status`             | string | `"sent"`              |
| `expires_in_minutes` | int  | `5`                     |

Server-side: the response is identical for every valid E.164 number so it does not reveal
whether a number is registered. Rate limits are applied first:
per-phone 3/minute and 10/hour, per-IP 10/10 minutes. Over a limit returns **429**
`{"detail": "Too many verification requests. Please try again later."}`.

For a **registered** number (`students.registered_phone == phone_number`) a background task
upserts the `students` row (new rows start `otp_verified=false`), generates a 6-digit code,
stores it in `student_otps` (`code_hash`, `expires_at` 5 min, `used=false`) and sends the code
**over WhatsApp** via `send_message()` (never email). Unregistered numbers get the same **200**
response but no student row, OTP, or WhatsApp message is created.

---

## 4. `POST /auth/otp/verify` — verify OTP → JWT

Auth: **No**

Request body (schema `OTPVerify`):

| Field         | Type   | Required | Constraint                  |
|---------------|--------|----------|-----------------------------|
| `phone_number`| string | Yes      | E.164                       |
| `code`        | string | Yes      | Exactly 6 digits            |

Response — **200** (schema `OTPVerified`):

| Field          | Type   | Description                                     |
|----------------|--------|-------------------------------------------------|
| `status`       | string | `"verified"`                                    |
| `token`        | string | JWT (HS256, 24-hour, payload `student_id`)      |
| `expires_in`   | int    | Seconds (86,400)                                |

Server-side: match an unexpired, **unused** code in `student_otps` for that student → mark it `used`,
set `students.otp_verified=true`, issue the JWT (protect endpoints via `get_current_student()`).
Rate limits apply before verification: per-IP 20/15 minutes and per-phone 10/15 minutes; over a
limit returns **429** `{"detail": "Too many verification attempts. Please try again later."}`.
On success the phone's verification-attempt counter is cleared (the IP cap remains).
Errors: **401** invalid/expired/used code, unknown phone, malformed/missing JWT.

---

## 5. `POST /chat/ask` — ask a question

Routes to rule-based answering (greetings, FAQ keywords), the numbered menu
(a single digit `1`–`5` → fees / exam schedule / registration / programmes / help),
or RAG retrieval. Both turns are logged to
`conversation_logs` (one row per message; there is **no** session table in the schema).

Auth: **Yes** - student JWT (`Authorization: Bearer <token>`); `phone_number` must match the
token owner. The WhatsApp webhook calls the routing service directly, so it needs no token.

Request body:

| Field          | Type   | Required | Description                            |
|----------------|--------|----------|----------------------------------------|
| `phone_number` | string | Yes      | E.164 sender (looked up in `students`) |
| `message_text` | string | Yes      | Question text (1–4000 chars)           |

Response — **200**:

| Field          | Type     | Description                                       |
|----------------|----------|---------------------------------------------------|
| `user_message` | object   | Logged user turn (see `ChatMessage` below)        |
| `bot_message`  | object   | Logged bot turn (same shape)                      |
| `sources`      | array    | RAG citations `{id, title, category, source_url, score}` (empty for rule-based) |
| `routing`      | string   | `rule` \| `rag` \| `menu`             |

`ChatMessage` (per `conversation_logs` row):

| Field            | Type    | Description                              |
|------------------|---------|------------------------------------------|
| `log_id`         | string  | `conversation_logs.log_id`               |
| `student_id`     | string  | `students.student_id`                    |
| `sender`         | string  | `user` \| `bot` — client-facing only; **not a column** (both directions are rows in `conversation_logs`) |
| `message_text`   | string  | `conversation_logs.message_text`         |
| `intent_type`    | string  | `conversation_logs.intent_type` (null if unknown) |
| `sentiment_score`| number  | `conversation_logs.sentiment_score` (e.g. `-0.8` for flagged); null otherwise |
| `timestamp`      | string  | `conversation_logs.timestamp`            |

`intent_type` + negative scoring come from the rule classifier; RAG routing falls through to retrieval (Phase 3).

---

## 6. `POST /documents/request` — request a document

Student asks the university for a document (prospectus, fee schedule, transcript, handbook). Creates a row in `document_requests`.

Auth: **Yes** - student JWT; `phone_number` must match the token owner.

Request body:

| Field          | Type   | Required | Description                            |
|----------------|--------|----------|----------------------------------------|
| `phone_number` | string | Yes      | E.164 requester (`students.phone_number`) |
| `doc_type`     | string | Yes      | `prospectus` \| `fee_schedule` \| `transcript` \| `student_handbook` \| `academic_calendar` \| `other` |

Response — **201** (`document_requests` row):

| Field         | Type    | Description                                |
|---------------|---------|--------------------------------------------|
| `request_id`  | string  | `document_requests.request_id`             |
| `student_id`  | string  | `document_requests.student_id`             |
| `doc_type`    | string  | requested type                             |
| `status`      | string  | `pending` (initial)                        |
| `generated_at`| string  | `null` until fulfilled                     |

---

## 7. `GET /documents/status` — check document requests

Auth: **Yes** - student JWT; `phone_number` must match the token owner.

Query params:

| Field          | Type   | Required | Description                            |
|----------------|--------|----------|----------------------------------------|
| `phone_number` | string | Yes      | E.164; resolved to `students.student_id` |

Response — **200**: array of `document_requests` rows (empty `[]` if none):

| Field          | Type    | Description                             |
|----------------|---------|-----------------------------------------|
| `request_id`   | string  | Request ID                              |
| `student_id`   | string  | Owning student                          |
| `doc_type`     | string  | `prospectus`, …                          |
| `status`       | string  | `pending` \| `fulfilled` \| `rejected`  |
| `generated_at` | string  | `null` while pending                     |

---

## 8. `POST /admin/knowledge-base` — upload knowledge-base doc

Admin drops a document into the KB. Creates a `documents` row (the same table returned by
`GET /documents`) holding the extracted text; run `POST /documents/{id}/rechunk` (or the
document ingest path) to split it into `chunks` (embeddings are filled only when Track B is enabled).

Auth: **Yes** — Bearer, **role must be `admin`** (`admin_users.role`).

Request — multipart `form-data`:

| Field      | Type              | Required | Description                                  |
|------------|-------------------|----------|----------------------------------------------|
| `file`     | file              | Yes      | PDF / .txt / .md / .html (max 10 MB)         |
| `title`    | string            | Yes      | `documents.title`                            |
| `category` | string            | No       | e.g. `admissions`, `fees`, `programmes`      |

Response — **201** (`documents` row):

| Field         | Type    | Description                               |
|---------------|---------|-------------------------------------------|
| `doc_id`      | string  | `documents.id`                            |
| `title`       | string  |                                           |
| `category`    | string  | nullable                                  |
| `embedded`    | boolean | `true` once the document has been chunked (`chunked`) |
| `updated_at`  | string  | ISO-8601                                  |

Errors: **401** no/invalid token, **403** non-admin, **413** file too large,
**422** unsupported file type or no readable text.

---

## 9. `GET /admin/flags` — list sentiment flags

Flags raised on `conversation_logs` by rule or model (negative/escalation content), for the dashboard moderation queue.

Auth: **Yes** — Bearer, role `admin`.

Query params:

| Field        | Type   | Required | Description                          |
|--------------|--------|----------|--------------------------------------|
| `resolved`   | bool   | No       | Filter `true`/`false`; default all   |
| `severity`   | string | No       | Filter `low` \| `medium` \| `high`   |

Response — **200**: array of flags (empty `[]`). `message_text`/`timestamp` are **joined from** the referenced `conversation_logs` row:

| Field          | Type    | Description                                   |
|----------------|---------|-----------------------------------------------|
| `flag_id`      | string  | `sentiment_flags.flag_id`                     |
| `log_id`       | string  | `sentiment_flags.log_id` (FK → `conversation_logs`) |
| `severity`     | string  | `low` \| `medium` \| `high`                   |
| `reviewed_by`  | string  | `admin_users.admin_id` or `null`              |
| `resolved`     | boolean | `false` until admin action                    |
| `message_text` | string  | joined from `conversation_logs.message_text`  |
| `timestamp`    | string  | joined from `conversation_logs.timestamp`     |

---

## 10. `POST /auth/staff/login` - dashboard login

Auth: **No**

Request body (`StaffLogin`):

| Field      | Type   | Required | Constraint        |
|------------|--------|----------|-------------------|
| `email`    | string | Yes      | 3-120 chars, case-insensitive |
| `password` | string | Yes      | 8-72 chars        |

Response **200** (`StaffLoginResponse`):

| Field        | Type   | Description                                                    |
|--------------|--------|----------------------------------------------------------------|
| `token`      | string | JWT (`sub` = user id, `phone`, `role`); lifetime from `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` (default 60 min) |
| `token_type` | string | `bearer`                                                        |
| `expires_in` | int    | Seconds                                                         |
| `user`       | object | `UserOut` (see `/auth/me`)                                      |

The first administrator is seeded at startup from `ADMIN_EMAIL` / `ADMIN_PASSWORD`
(optional `ADMIN_PHONE`, `ADMIN_NAME`) whenever `DATABASE_URL` is set; tables are created then too.
Login is throttled before the password check: per-email 5 attempts / 15 minutes and per-IP 10
attempts / 15 minutes. Over a limit returns **429**
`{"detail": "Too many login attempts. Please try again later."}` (same for unknown accounts).
A successful login clears that email's failure counter.
Errors: **401** unknown email or wrong password, **429** throttled, **503** database not configured.

Login succeeds for any staff role; each admin route then enforces `role == "admin"` itself.

---

## 12. `POST /auth/staff/unlock` - clear staff login throttling

Auth: **Yes** (admin token)

Request body (`StaffUnlock`):

| Field   | Type   | Required | Constraint                     |
|---------|--------|----------|--------------------------------|
| `email` | string | Yes      | 3-120 chars, case-insensitive  |
| `ip`    | string | No       | Up to 64 chars (trusted proxy entry or socket peer) |

Response **200**: `{"status": "unlocked"}`. Clears the email's login attempt windows and,
when `ip` is supplied, that IP's login attempt window. Errors: **401** missing/invalid token,
**403** non-admin token, **503** database not configured while resolving the staff token.

---

## 13. `GET /auth/me` - current account

Auth: **Yes**

Accepts either token type and returns `UserOut`:

| Field         | Type    | Description                                             |
|---------------|---------|---------------------------------------------------------|
| `id`          | string  | `users.id` (staff) or the WhatsApp student id (student) |
| `phone`       | string  | E.164                                                   |
| `full_name`   | string  | nullable                                                |
| `student_id`  | string  | nullable                                                |
| `email`       | string  | nullable                                                |
| `role`        | string  | `student` \| `admin`                                    |
| `is_verified` | boolean | OTP-verified (student) / seeded account (staff)         |

A student token (`student_id` claim) resolves to `role: "student"` from the WhatsApp session store;
a staff token (`sub` claim) is resolved against `users`.
Errors: **401** missing/invalid token or account not found, **503** database not configured while
resolving a staff token.

---

## 14. `/admin/media` - private media library

Stores images and PDFs in a private Supabase Storage bucket (`SUPABASE_STORAGE_BUCKET`, default
`limkobot-media`) and tracks them in `media_assets`. Requires a staff token with `role: "admin"`
(**401** missing/invalid token, **403** non-admin). All routes return **503** on upload when
Supabase Storage is not configured (`SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY`), and production
logs a startup warning in that case.

Endpoints:

| Method | Path                     | Purpose                                              |
|--------|--------------------------|------------------------------------------------------|
| POST   | `/admin/media`           | Upload one file (`multipart/form-data`) → **201**    |
| GET    | `/admin/media`           | List assets; optional `owner_type`, `owner_id` filters |
| GET    | `/admin/media/{media_id}`| Fetch one asset (**404** if missing)                 |
| PATCH  | `/admin/media/{media_id}`| Update `attachable` and/or `visibility`              |
| DELETE | `/admin/media/{media_id}`| Delete stored object and row → **204**               |

`POST /admin/media` form fields:

| Field        | Type    | Required | Description                                              |
|--------------|---------|----------|----------------------------------------------------------|
| `file`       | file    | Yes      | Image (`image/jpeg`, `image/png`, `image/webp`, max 5 MB) or PDF (`application/pdf`, max 16 MB) |
| `owner_type` | string  | Yes      | `menu_item` or `document`                                |
| `owner_id`   | string  | Yes      | Menu key (e.g. `menu_fees`) or document UUID, ≤120 chars |
| `attachable` | boolean | No       | Default `true`; may be sent to students with an answer   |
| `visibility` | string  | No       | `student` (default) or `internal`                        |

`PATCH /admin/media/{media_id}` body (`MediaAssetUpdate`): optional `attachable` (boolean) and
`visibility` (`student` | `internal`).

`MediaAssetOut` fields: `id`, `owner_type`, `owner_id`, `kind` (`image` | `document`), `mime_type`,
`filename`, `size_bytes`, `sha256`, `attachable`, `visibility`, `created_at`, `updated_at`.

Uploads are content-addressed by `sha256` under `{owner_type}/{owner_id}/{sha256}{ext}`; re-uploading
identical bytes for the same owner returns the existing row. Errors: **422** unsupported type, empty
file, oversize file, or invalid owner/visibility; **502** storage upload failure.

Delivery rules (see also the WhatsApp webhook): menu answers attach their `menu_item` assets in
order; RAG answers attach only PDFs belonging to documents cited by chunks scoring at least
`MEDIA_ATTACH_MIN_SCORE` (default `RAG_MIN_SCORE`), limited to `MEDIA_MAX_ATTACHMENTS` (1–3, default
1). WhatsApp media ids are cached on the row for `MEDIA_ID_MAX_AGE_DAYS` (default 25); a failed send
is retried once with a fresh upload, then falls back to the text answer. `POST /documents/pdf` keeps
the original PDF under the `document` owner when storage is configured, and `DELETE /documents/{id}`
removes those stored originals.

---

## Error reference

| Code | Body shape (`{"detail": "..."}`)                        | When                                  |
|------|---------------------------------------------------------|---------------------------------------|
| 400  | Bad payload                                             | `otp/verify` (phone E.164 / code format) |
| 401  | Invalid/expired/used OTP, unknown phone, missing/invalid JWT | `otp/verify`, `admin/*`          |
| 403  | Wrong verify token, non-admin on an admin route, or `phone_number` not owned by the token | webhook GET, `admin/*`, `auth/staff/unlock`, `chat/ask`, `documents/request\|status` |
| 404  | Phone/user/conversation/message unknown                 | `chat/ask`, `messages`                |
| 413  | Uploaded knowledge-base file too large                  | `admin/knowledge-base`                |
| 429  | Throttled: generic "too many ..." detail                | `auth/otp/request`, `auth/otp/verify`, `auth/staff/login` |
| 503  | Database is not configured (no `DATABASE_URL`); `/admin/media` upload also returns this when Supabase Storage is not configured | `auth/staff/login`, `admin/*`, `documents` CRUD, `admin/media` |
| 422  | Pydantic validation failure (field/type/pattern)        | Any JSON body                         |

## Mapping to SYSTEM_SPECS tables

| Endpoint(s)                                    | Table(s) touched                       |
|------------------------------------------------|----------------------------------------|
| `GET/POST /webhook/whatsapp`                   | `students`, `conversation_logs`        |
| `POST /auth/otp/request`, `/auth/otp/verify`   | `students`, `student_otps`, `rate_limit_hits` |
| `POST /chat/ask`                               | `conversation_logs`, `sentiment_flags` |
| `POST /documents/request`, `GET /documents/status` | `document_requests`               |
| `POST /admin/knowledge-base`                   | `documents`, `chunks`                  |
| `GET /admin/flags`                             | `sentiment_flags`, `conversation_logs` |
| `POST /auth/staff/login`, `POST /auth/staff/unlock`, `GET /auth/me` | `users` (staff) / `students` (student token), `rate_limit_hits` |
| `GET/POST/PATCH/DELETE /admin/media`, `POST /documents/pdf`, `DELETE /documents/{id}` | `media_assets`, `documents` |