# csa.mq.edu.au → Cyber Skills Academy Monitoring

How the **Virtual Cyber Range** module gets its data from csa.mq.edu.au. This document is for the CSA web team and for whoever runs the Railway app.

> **The API key is a secret.** It never goes into this repository, code, documents, tickets or chat. It lives only in Railway → Variables as `CSA_API_TOKEN`. If a key has been shared in plain text anywhere, ask the CSA team to revoke it and issue a new one. A read-only key is enough for this app.

## 1. What the app uses today: the Tracking API

Base URL `https://csa.mq.edu.au/api/v1`, header `Authorization: Bearer <key>`, `GET` only.

| Endpoint | What the app does with it |
|---|---|
| `GET /admin/visitors?limit=100` then `?limit=100&before=<nextBefore>` until `nextBefore` is `null` | Everyone who filled in the free Foundation (Macronis) simulation form. Stored as one person per email (CSA visitor id kept). |
| `GET /admin/course-interest` | "Register Interest" on the course pages: click counts per course and the details people left. |

The app reads both every `CSA_SYNC_MINUTES` (default 15, minimum 5), first ~20 seconds after start-up, and on **Virtual Cyber Range → CSA connection → Sync now**. Because the API has no "changed since" filter, every sync reads all visitors (100 per request). Re-reading is harmless: people are matched by CSA visitor id, then by email, and nobody is duplicated.

### Fields used

`/admin/visitors` → `visitors[]`:

| API field | Stored as | Shown as |
|---|---|---|
| `id` | `external_id` | – (matching only) |
| `createdAt` | `registered_at` | Signed up; growth charts |
| `savedAt` (null until saved) | `saved_at` | "Saved their progress" KPI, funnel, filter |
| `lastSeenAt` | `last_seen_at` | Last seen |
| `profile.firstName`, `profile.lastName`, `profile.email` | names, email (lower-cased) | Users list |
| `profile.audience` | `audience` (raw) and `role` (student / industry_professional / educator / other) | "Who they are" pie, filter |
| `profile.institution`, `profile.studyLevel` | `institution`, `study_level` | Pies, filter |
| `profile.industrySector`, `profile.organisation` | `industry_sector`, `organisation` | Pies, search |
| `profile.marketingConsent` | `marketing_opt_in` | "Agreed to marketing" |
| `profile.privacyNoticeVersion` | `privacy_version` | – (kept for audit) |
| `coursesClicked[].courseId` | `courses_clicked` (JSON list of ids) | "Courses they clicked" pie, course filter |

A visitor without a profile (no email) is skipped. `linkedUserId` is not used.

`/admin/course-interest`:

- `counts[]` (`courseId`, `count` = distinct browser sessions that clicked *Register Interest*). The app saves a new point only when a course's number changes, which gives the *Clicks over time* chart and the *Change* column.
- `notifications[]` (`courseId`, `email`, `createdAt`, names, `audience`, `institution`, `studyLevel`, `industrySector`, `organisation`, `marketingConsent`, `privacyNoticeVersion`). Stored once per course + email.

Course ids become readable names automatically (`iam` → "IAM", `security-ai` → "Security AI"). Editors can correct them on the *Register interest* page.

### Railway variables

| Variable | Value |
|---|---|
| `CSA_API_URL` | `https://csa.mq.edu.au/api/v1` |
| `CSA_API_TOKEN` | the key from the CSA team (read-only) |
| `CSA_SYNC_MINUTES` | optional, default `15` |

If the key is refused the *CSA connection* page shows "HTTP 401 … check CSA_API_TOKEN" in *Recent activity*.

## 2. Requests to the CSA web team

The dashboard already has panels for these; they appear by themselves once the fields are in the API:

1. **A read-only key** for this app (separate from any admin key), and confirmation of any rate limit.
2. **The list of `audience` values** the form can send, so they map correctly.
3. **Course names** for each `courseId` (or a field with the name), instead of guessing from the id.
4. **Simulation progress** per visitor: `simulation.startedAt`, `simulation.completedAt`, `simulation.facilitiesSecured` (0–6), `simulation.badgeSentAt`. This fills the funnel (*Started → Secured all six facilities → Badge emailed*).
5. **Where people came from**: `utm.source`, `utm.medium`, `utm.campaign` and `referrer` captured on the first visit. This fills the *Where they come from* pie.
6. **Country** (ISO code from the form or from IP at sign-up).
7. Optional: `updatedSince=<ISO time>` on `/admin/visitors`, so the app only fetches changes.

Field names may be camelCase or snake_case, at the top level or inside `profile`, `utm` or `simulation`; the app accepts both.

## 3. Optional: real-time push (webhook)

Not needed while the scheduled sync runs. If CSA later wants instant updates, they can `POST` to `https://<app>/api/vcr/webhook` (the exact URL is on *CSA connection*).

- Body: one record, `{"event": "...", "data": {...}}`, or `{"events": [{...}, ...]}`. A record can be in the same shape as a `/admin/visitors` item.
- Headers: `X-CSA-Timestamp: <unix seconds>` and `X-CSA-Signature: sha256=<hex HMAC-SHA256 of "<timestamp>.<raw body>" with the shared secret>`.
- Requests older than 5 minutes or with a wrong signature are refused (401). The shared secret is `CSA_WEBHOOK_SECRET` in Railway; give the same value to CSA through a secure channel.
- Answer: `{"ok": true, "received": n, "created": n, "updated": n, "rejected": n}`.

## 4. CSV import (fallback)

*Virtual Cyber Range → Import CSV* accepts a CSV or Excel export with one row per person. Required: `email`. Recognised columns: `id`, `firstName`/`first_name`, `lastName`, `audience`, `institution`, `studyLevel`, `industrySector`, `organisation`, `marketingConsent`, `createdAt`, `savedAt`, `lastSeenAt`, `coursesClicked` (ids separated by `;`), and optionally `utm_source`, `referrer`, `country`, `simulation_completed_at`, `facilities_secured`, `badge_sent_at`. A dry run shows what would change before anything is saved.

## 5. Privacy

- Names and emails are visible only to accounts with Virtual Cyber Range access (off for staff by default); CSV export needs the download right.
- Removing a person in the app does not remove them on csa.mq.edu.au; the next sync brings them back unless they are deleted there too.
- No data from csa.mq.edu.au is stored in the repository or in demos.
