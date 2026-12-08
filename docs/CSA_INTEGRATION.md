# csa.mq.edu.au → Cyber Skills Academy app: free-simulation data integration

**For:** the csa.mq.edu.au web team
**Purpose:** send everyone who signs up for the free Macronis simulation to the Virtual Cyber Range Monitoring board in the Cyber Skills Academy app. The board shows growth (daily, weekly, monthly), who the people are, where they come from, and how far they get in the simulation.

There are two channels. **Please build both:**

| Channel | Direction | When | Why |
|---|---|---|---|
| **A. Webhook (push)** | csa.mq.edu.au → app | Immediately on every sign-up and progress event | Real-time numbers |
| **B. Export API (pull)** | app → csa.mq.edu.au | Every 15 minutes (configurable) | Safety net: catches anything a webhook missed and back-fills history |

Until either exists, the team can upload a CSV export with the same columns (section 5).

---

## 1. Data fields

One record = one person who submitted the free-simulation form. Field names are case-insensitive. camelCase is accepted too.

### Required
| Field | Type | Example | Notes |
|---|---|---|---|
| `id` | string | `"u_8f3a2c"` | Stable CSA user/registration id. It lets progress events update the right person. |
| `email` | string | `"ana@uni.edu.au"` | Required on the sign-up event. Lower-cased by the app. |
| `first_name` | string | `"Ana"` | |
| `registered_at` | ISO 8601 with time zone | `"2026-12-08T03:52:10Z"` | When the form was submitted. Use UTC (`Z`) or an offset. |
| `role` | string | `"student"` | The "I am a…" answer: `student`, `industry_professional`, `educator` or `other`. The display labels ("Industry professional") are also accepted. |

### Strongly recommended (needed for the audience charts)
| Field | Type | Example | Notes |
|---|---|---|---|
| `last_name` | string | `"Lopez"` | Optional on the form; send it when given. |
| `marketing_opt_in` | boolean | `true` | The "Send me occasional updates…" checkbox. |
| `utm_source` | string | `"linkedin"` | From the landing URL `?utm_source=`. **This drives the "Where they come from" chart.** |
| `utm_medium` | string | `"social"` | |
| `utm_campaign` | string | `"macronis_launch"` | |
| `referrer` | string (URL) | `"https://www.google.com/"` | `document.referrer` at the time of the visit. Used when there is no UTM source. |
| `country` | ISO 3166-1 alpha-2 | `"AU"` | From IP geolocation on your server (Cloudflare `CF-IPCountry`, or a GeoIP lookup). **Send only the country, never the IP address.** |

Tip for the web team: save the UTM parameters and the referrer in a first-party cookie or `sessionStorage` on the person's first page view. Without that, they are lost when the visitor browses a few pages before opening the form.

### Simulation progress (drives the funnel chart)
| Field | Type | Example |
|---|---|---|
| `simulation_started_at` | ISO 8601 | `"2026-12-08T03:55:00Z"` |
| `facilities_secured` | integer 0–6 | `4` |
| `facilities_total` | integer | `6` |
| `simulation_completed_at` | ISO 8601 | `"2026-12-09T10:20:00Z"` (all six facilities secured) |
| `badge_sent_at` | ISO 8601 | `"2026-12-09T10:21:00Z"` (Foundation Simulation badge emailed) |
| `updated_at` | ISO 8601 | Last change to this record. **Required for the export API** (section 3). |

These may also be sent nested as `"simulation": {"started_at", "completed_at", "facilities_secured", "facilities_total", "badge_sent_at"}` and `"utm": {"source", "medium", "campaign"}`.

Unknown fields are ignored. A field that is missing or `null` never overwrites a value the app already has.

---

## 2. Channel A: webhook

**URL:** `https://<app-domain>/api/vcr/webhook`. It is shown on *Virtual Cyber Range → CSA connection* in the app.
**Method:** `POST`, `Content-Type: application/json`, body ≤ 2 MB.

### Events
Send one event per sign-up or progress change:

```json
{
  "event": "registration.created",
  "data": {
    "id": "u_8f3a2c",
    "first_name": "Ana",
    "last_name": "Lopez",
    "email": "ana@uni.edu.au",
    "role": "student",
    "marketing_opt_in": true,
    "utm_source": "linkedin",
    "utm_medium": "social",
    "utm_campaign": "macronis_launch",
    "referrer": "https://www.linkedin.com/",
    "country": "AU",
    "registered_at": "2026-12-08T03:52:10Z"
  }
}
```

Suggested event names (informational; the app treats them all as "upsert this person"): `registration.created`, `simulation.started`, `simulation.progress`, `simulation.completed`, `badge.sent`, `registration.updated`.

A progress event only needs `id` plus the changed fields:
```json
{ "event": "simulation.completed", "data": { "id": "u_8f3a2c", "facilities_secured": 6, "facilities_total": 6, "simulation_completed_at": "2026-12-09T10:20:00Z" } }
```

Batches are allowed: `{"events": [ {...}, {...} ]}`.

### Signing (required)
Both sides hold the same secret, `CSA_WEBHOOK_SECRET`: a random string of at least 32 characters, exchanged privately (not by email in plain text).

Send two headers:
- `X-CSA-Timestamp`: current Unix time in seconds, e.g. `1796702201`
- `X-CSA-Signature`: `sha256=` + hex HMAC-SHA256 of `"<timestamp>.<raw request body>"` using the secret

Requests with a wrong signature, or a timestamp more than 5 minutes off, are rejected with `401`.

Node.js example:
```js
const crypto = require('crypto');
const body = JSON.stringify(event);
const ts = Math.floor(Date.now() / 1000).toString();
const sig = 'sha256=' + crypto.createHmac('sha256', process.env.CSA_WEBHOOK_SECRET).update(`${ts}.${body}`).digest('hex');
await fetch(WEBHOOK_URL, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSA-Timestamp': ts, 'X-CSA-Signature': sig }, body });
```

PHP example:
```php
$body = json_encode($event);
$ts = (string) time();
$sig = 'sha256=' . hash_hmac('sha256', $ts . '.' . $body, getenv('CSA_WEBHOOK_SECRET'));
// POST $body with headers X-CSA-Timestamp: $ts and X-CSA-Signature: $sig
```

### Responses
| Status | Meaning | What to do |
|---|---|---|
| `200` `{"ok": true, "created": 1, "updated": 0, "rejected": 0}` | Stored | Nothing |
| `401` | Bad signature or timestamp | Check the secret and the server clock |
| `422` | Every record was invalid (e.g. no email and no id) | Fix the payload; the response lists the errors |
| `413` | Body too large | Send smaller batches |
| `503` | Webhook not configured on the app | Ask the app admin to set `CSA_WEBHOOK_SECRET` |
| `5xx` / timeout | Temporary | Retry with back-off (e.g. 1 min, 5 min, 30 min). Re-sending is safe: the app matches people by `id`, then email. |

Do not block the visitor's form submission on the webhook. Send it asynchronously (queue or background job).

---

## 3. Channel B: export API on csa.mq.edu.au

The app calls this every `CSA_SYNC_MINUTES` (default 15) and on *Sync now*.

**Request**
```
GET https://csa.mq.edu.au/api/v1/simulation-registrations?updated_since=2026-12-08T03:00:00Z&limit=500&cursor=<opaque>
Authorization: Bearer <CSA_API_TOKEN>
Accept: application/json
```
- `updated_since`: return records **created or changed** at or after this time (ISO 8601, UTC). Omitted on the very first call and on a full re-sync, which means "everything".
- `limit`: page size. The app asks for 500.
- `cursor`: the `next_cursor` from the previous page.

**Response**
```json
{
  "data": [ { "id": "u_8f3a2c", "email": "...", "first_name": "...", "role": "student", "registered_at": "...", "updated_at": "...", "...": "..." } ],
  "next_cursor": "eyJpZCI6MTIzNH0"
}
```
`next_cursor` is `null` on the last page. Each item uses the fields from section 1 and **must include `updated_at`**. The app stores the largest `updated_at` it received and sends it as `updated_since` next time.

**Security for this endpoint:**
- A dedicated read-only token, created for this app only and revocable.
- HTTPS only.
- Optionally, an IP allow-list for the app's Railway egress.
- Rate limit of at least 10 requests per minute.

---

## 4. What the two teams exchange

| From | To | Item | How |
|---|---|---|---|
| App admin | CSA web team | Webhook URL `https://<app-domain>/api/vcr/webhook` | Shown on *CSA connection* |
| Either side generates | Both | `CSA_WEBHOOK_SECRET` (≥ 32 random chars) | Password manager or other secure channel; set in Railway Variables and on the CSA server |
| CSA web team | App admin | Export API URL, e.g. `https://csa.mq.edu.au/api/v1/simulation-registrations` | Set as `CSA_API_URL` in Railway |
| CSA web team | App admin | Read-only API token | Set as `CSA_API_TOKEN` in Railway (secure channel) |
| App admin | CSA web team | App's outbound IP (optional, for allow-listing) | Railway → service → Settings → Networking |
| Both | Both | Privacy review | The CSA form's privacy notice already says the details are used "to understand who uses our programs". Confirm that internal reporting is covered and how long data is kept |

App settings (Railway → web service → Variables):

| Variable | Example | Purpose |
|---|---|---|
| `CSA_WEBHOOK_SECRET` | `k3J…` | Verifies webhook signatures (webhook is off until set) |
| `CSA_API_URL` | `https://csa.mq.edu.au/api/v1/simulation-registrations` | Pull endpoint (pull is off until set) |
| `CSA_API_TOKEN` | `csa_ro_…` | Bearer token for the pull |
| `CSA_SYNC_MINUTES` | `15` | Pull interval, minimum 5 |

---

## 5. CSV fallback (before the API exists)

*Virtual Cyber Range → Import CSV* accepts a CSV or Excel export with a header row using the field names from section 1, for example:

```
id,first_name,last_name,email,role,marketing_opt_in,utm_source,utm_medium,utm_campaign,referrer,country,registered_at,simulation_started_at,simulation_completed_at,facilities_secured,badge_sent_at
u_8f3a2c,Ana,Lopez,ana@uni.edu.au,Student,yes,linkedin,social,macronis_launch,,AU,2026-12-08 03:52:10,2026-12-08 03:55:00,,4,
```
Dates without a time zone are read as UTC. Re-importing is safe: people are matched by `id`, then email, and updated rather than duplicated.

---

## 6. How the app uses the data

- **Growth:** sign-ups per day, week (Monday start) or month, in the viewer's time zone, for any period. Each period is compared with the previous one.
- **Audience:** pie charts by role ("I am a…"), source (UTM source, else referring site), country, and email type (education, government, personal, company; derived from the email domain).
- **Funnel:** signed up → started → secured all six facilities → badge emailed.
- **Users list:** search, filters, CSV export (restricted to accounts with the download right).
- Access is controlled per person in *Accounts & permissions*. Staff accounts have no access by default.
- A person can be removed from the app, for example for a privacy request. If they still exist on csa.mq.edu.au, a full re-sync adds them again, so delete them at the source too.
