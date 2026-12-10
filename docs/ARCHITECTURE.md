# Cyber Skills Academy – Architecture Guide

This guide is for whoever maintains Cyber Skills Academy. It explains how the system fits together, the rules the code relies on, and how to change it without breaking it. Keep it current: when you change behaviour, update the matching section in the same commit.

Contents

1. Purpose and scope
2. System overview
3. Repository layout
4. Runtime and deployment
5. Backend
6. Data model
7. Coursera Monitoring – rules and calculations
8. Permissions
9. API reference
10. Frontend
11. Security
12. Operations
13. Testing
14. How to extend
15. Conventions that keep the system stable
16. Known limitations

---

## 1. Purpose and scope

Cyber Skills Academy is an internal tool for the Cyber Skills Academy team, with four modules:

| Module | What it does |
|---|---|
| **Coursera Monitoring** | Turns weekly Coursera exports (CSV/XLSX) and Specialization Overview Dashboard PDFs into running totals, a Weekly Stats table, an End-of-Week Growth table and insights, and produces the Executive report in Word and PDF. |
| **ProLearn Monitoring** (purple) | Per course, combines two Moodle exports (participants list + completion report) into enrolled students, growth since the previous upload, and who has completed, is in progress or has not started. Staff and managers are not counted. |
| **Virtual Cyber Range** (teal) | Sign-ups for the free Foundation (Macronis) simulation and "Register Interest" clicks on csa.mq.edu.au, read from the csa.mq.edu.au Tracking API on a schedule (webhook and CSV import as alternatives). Growth by day/week/month, audience pie charts, saved progress, user list, register-interest per course. |
| **Accounts & Permissions** (admins only) | Create accounts (name, username, generated password, required email), roles, per-person permissions (view / edit / download), password resets, sign-out everywhere, audit log. |

Out of scope: public access, self sign-up, email notifications, general file storage. These are deliberate omissions that keep the system small.

Earlier versions also had a Project Management Board, a Knowledge Base and *My tasks*. They were removed in schema version 3 (§12.4).

---

## 2. System overview

```
            Browser (any device)
   ┌───────────────────────────────────────┐
   │ index.html + ES modules (no build)     │
   │ hash router  #/coursera/specs/3 ...    │
   │ fetch('/api/...')  Bearer <JWT>        │
   └───────────────────┬───────────────────┘
                       │ HTTPS (Railway edge)
   ┌───────────────────▼───────────────────┐
   │ uvicorn (1 worker) → Starlette app     │
   │  /api/*  → handlers (people, coursera, │
   │            report, admin)              │
   │  /*      → static files from frontend/ │
   └───────────┬────────────────┬──────────┘
               │ SQL            │ HTTPS (optional)
   ┌───────────▼──────┐   ┌─────▼─────────────────┐
   │ PostgreSQL        │   │ Claude API            │
   │ (Railway)         │   │ PDF reading,          │
   └───────────────────┘   │ written insights      │
                           └───────────────────────┘
```

- **One process serves everything.** No separate frontend server, no CORS, no build step.
- **Database:** PostgreSQL in production. When `DATABASE_URL` is not set, SQLite is used (local development only).
- **AI is optional.** Without `ANTHROPIC_API_KEY`, every feature still works with non-AI fallbacks.

---

## 3. Repository layout

```
csa-hub/
├── Dockerfile               build used by Railway
├── railway.json             Railway build + health-check settings
├── .env.example             every environment variable, documented
├── DEPLOY.md                step-by-step deployment
├── README.md                feature overview
├── docs/ARCHITECTURE.md     this file
├── docs/CSA_INTEGRATION.md  data contract for the csa.mq.edu.au web team (webhook + export API)
├── backend/
│   ├── requirements.txt     pinned Python dependencies
│   └── app/
│       ├── main.py          app factory, first-run bootstrap, admin endpoints, security headers
│       ├── db.py            schema, migrations, DB layer (PostgreSQL / SQLite)
│       ├── core.py          request wrapper, auth guard, validation helpers
│       ├── auth.py          password hashing, JWT, login throttling
│       ├── people.py        sign-in, account & permission management, audit log
│       ├── permissions.py   modules, access levels, role defaults, effective permissions
│       ├── coursera.py      Coursera data, uploads, specialisation PDFs, insights
│       ├── report.py        executive report: figures, Word + PDF, stored files
│       ├── prolearn.py      ProLearn Monitoring (Moodle participants + completion exports)
│       ├── vcr.py           Virtual Cyber Range Monitoring (csa.mq.edu.au Tracking API, webhook, CSV)
│       ├── ai.py            Claude API calls (optional)
│       ├── assets/logo.png  logo used in the Word/PDF report
│       └── seed.py          starting data (bundled Coursera files, specialisation names)
├── frontend/
│   ├── index.html           shell: loads css/app.css and js/main.js
│   ├── img/                 logo and favicon
│   ├── css/app.css          all styles (design tokens at the top, brand theme at the end)
│   └── js/
│       ├── main.js          router, app shell, session handling
│       ├── api.js           fetch wrapper (adds token, handles 401)
│       ├── ui.js            DOM helper h(), table, modal, forms, badges, avatars
│       ├── charts.js        SVG charts (line, bar, sparkline...)
│       ├── metrics.js       Coursera table calculations (pure functions)
│       └── pages/           home, login, coursera, prolearn, vcr, accounts, admin
├── seed_data/               Coursera exports filtered to the 18 CSA courses
└── tests/
    ├── smoke.py             end-to-end API test (run against a live server)
    ├── fixtures/            a real Specialization Overview Dashboard PDF
    └── run_pg_cli.py        test-only harness (see §13)
```

---

## 4. Runtime and deployment

| Item | Value |
|---|---|
| Language | Python 3.12 (Docker image `python:3.12-slim`) |
| Web framework | Starlette 1.7 on uvicorn 0.54 |
| DB driver | psycopg2-binary 2.9 (connection pool, max `DB_POOL_MAX`, default 10) |
| Other libs | PyJWT, python-multipart, openpyxl (Excel), pypdf (PDF text), python-docx (Word report), reportlab (PDF report) |
| Frontend | Plain ES2020 modules, no framework, no bundler, no CDN |
| Process model | **1 uvicorn worker** (see below) |
| Health check | `GET /api/health` → `{"status":"ok"}` (also checks the DB) |

**Why one worker:** on start-up the app creates tables, runs migrations and loads the starting data once. Several workers starting together could race. One async worker with a thread pool comfortably serves an internal team. To scale up, first move bootstrap into a separate release command, then raise the worker count (see §12.7).

**Environment variables** – see `.env.example`:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL URL. Missing → SQLite file `backend/data/csa_hub.db` |
| `SECRET_KEY` | Signs sign-in tokens. Missing → generated once and stored in `settings` |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` / `ADMIN_EMAIL` | First admin; only used while no admin exists |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Optional AI features |
| `CSA_WEBHOOK_SECRET` | Shared secret for the csa.mq.edu.au webhook (webhook is off until set) |
| `CSA_API_URL`, `CSA_API_TOKEN`, `CSA_SYNC_MINUTES` | Scheduled read of the csa.mq.edu.au Tracking API (`https://csa.mq.edu.au/api/v1`; off until URL and key are set; default every 15 min, minimum 5). The key lives only in Railway Variables |
| `FRONTEND_DIR`, `SEED_DATA_DIR` | Override paths (rarely needed) |

---

## 5. Backend

### 5.1 Request lifecycle

Every API route is created with `core.api(handler, roles=None, public=False, module=None)`:

1. Parse the body: JSON for normal requests, `multipart/form-data` for uploads (files go to `ctx.files` / `ctx.file_lists`).
2. Unless `public=True`: read `Authorization: Bearer <jwt>`, verify it, and load the user from `staff`. The account must be `active`, still have a sign-in, and the token's `ep` must equal `staff.session_epoch` (see §11). Effective permissions are attached as `user["perms"]`.
3. If `roles` is given, check the global role; if `module` is given (`api(fn, module="coursera")`), require at least *view* on that module.
4. Run the **synchronous** handler in a worker thread (`run_in_threadpool`), so blocking DB calls never block the event loop.
5. Convert the return value to JSON (a returned `Response` is passed through, e.g. file downloads). Raise `ApiError(message, status)` for expected errors; the client shows `message` in a toast.

Handlers receive a `Ctx` with `body`, `files` (first file per field), `file_lists` (all files per field), `params` (path), `query`, `user`, `db`, plus helpers `need(*roles)`, `can(module, level)`, `need_perm(module, level)`, `can_download(module)`, `need_download(module)`, `actor`.

### 5.2 Database layer (`db.py`)

- `DB.tx()` is a context manager for **one transaction**. It commits on success and rolls back on any exception. Always group related writes in one `with db.tx() as c:` block.
- Inside a transaction the `Conn` methods are `q` (rows as dicts), `one`, `ex`, `insert` (returns the new id), `insert_many`, `upsert`, `upsert_many`. `DB.table_exists(c, name)` checks for a table on either engine.
- **Portable SQL only.** Write `?` placeholders (converted to `%s` for PostgreSQL), and use `ON CONFLICT ... DO UPDATE`, `RETURNING id`, `COALESCE`, `LOWER`. Avoid engine-specific functions.
- **Dates are stored as ISO text** (`YYYY-MM-DD`, timestamps `YYYY-MM-DDTHH:MM:SSZ`). This keeps comparisons and sorting identical on both engines, and is why the code compares dates as strings.
- `{PK}`, `{REAL}` and `{BLOB}` in schema SQL become `SERIAL PRIMARY KEY` / `DOUBLE PRECISION` / `BYTEA` on PostgreSQL and `INTEGER PRIMARY KEY AUTOINCREMENT` / `REAL` / `BLOB` on SQLite.

### 5.3 Start-up (`main.bootstrap`)

1. `init_schema()`: create missing tables and indexes, then apply pending migrations (§12.3).
2. Get or create the JWT secret.
3. Create the first admin if none exists.
4. Once (`reports_moved` flag): copy executive reports generated by earlier versions out of the old Knowledge Base tables (`report.move_legacy_reports`). Does nothing on new installs.
5. Once (`specs_seeded` flag): create the nine specialisation names (`seed.SPECIALISATIONS`, no figures) and delete any old `is_demo` specialisations from earlier versions.
6. Once (`courses_seeded` flag): import the bundled Coursera files.

Each step is idempotent and runs only once per database.

### 5.4 Modules

| Module | Responsibility |
|---|---|
| `people.py` | Login (throttling + audit), `me`, change password (also confirms email; returns a fresh token), people list, admin-only account management (create with generated password, edit role/permissions/status, reset password, remove sign-in, sign out everywhere, delete), audit log. Guarantees at least one active admin. |
| `permissions.py` | Module catalogue, access levels, role defaults, validation of stored overrides, `effective(row)`. Stored overrides for modules that no longer exist are ignored. |
| `coursera.py` | Builds the Coursera **matrix** for courses and specialisations, CSV/XLSX parsing and import planning, specialisation PDF analyse/import (`heuristic_dashboard` + AI), insights (rules + AI, cached), course/spec management, CSV export. |
| `report.py` | Executive report: `build()` computes the figures and narrative for the chosen dates (shared by preview and files), `to_docx()` (python-docx) and `to_pdf()` (reportlab) render them, `save_file()` stores them in `cs_report_files` (same name overwrites), `history()`, download and delete. |
| `ai.py` | Thin HTTP client for the Claude Messages API (`anthropic-version: 2023-06-01`), with JSON-only prompts and parsing. |
| `prolearn.py` | ProLearn Monitoring: Moodle file parsers, the student/staff classification, per-snapshot summaries, upload check/import, courses, people & roles, CSV export (§7.6). |
| `vcr.py` | Virtual Cyber Range: record normalisation (camelCase, nested `profile`), Tracking API sync (background thread started from the app's lifespan), register interest, course names, webhook (HMAC), CSV import, stats, users, export (§7.7). |
| `seed.py` | Starting data. Coursera course data is **real** (from `seed_data/`); specialisations are the real names without figures. |

---

## 6. Data model

All tables are created in `db.py`. Foreign keys use `ON DELETE CASCADE` for children.

### 6.1 Shared

| Table | Key columns | Notes |
|---|---|---|
| `settings` | `k`, `v` | jwt secret, schema version, start-up flags, Coursera keywords |
| `staff` | `username` (unique), `name`, `email`, `role` (`admin`/`manager`/`member` = "Staff"), `status`, `password_hash`, `must_change_password`, `permissions` (JSON overrides), `session_epoch` | Accounts. `password_hash` NULL = sign-in removed. `weekly_capacity_hrs`, `hourly_rate`, `skills` are unused leftovers from the project board |
| `audit_log` | `actor`, `action`, `target`, `detail`, `ip`, `created_at` | Sign-ins, failed/locked sign-ins, every account and permission change |

### 6.2 Coursera

| Table | Key columns | Notes |
|---|---|---|
| `cs_courses` | `course_id` (Coursera ID, unique), `name`, `subdomain`, `launch_date`, `is_tracked` | Only `is_tracked=1` courses appear on dashboards |
| `cs_weekly` | `course_pk`, `week_start` (Monday), `visitors`, `enrollments`, `starters`, `completions`, `rating`, `domain_*` | **Weekly** counts exactly as exported. Unique `(course_pk, week_start)`; a later upload overwrites the week |
| `cs_specs` | `name` (unique), `spec_id`, `is_demo` | Specialisations (`is_demo` is legacy, always 0) |
| `cs_spec_snapshots` | `spec_pk`, `snapshot_date`, 4 counts | **Cumulative** values. Unique `(spec_pk, snapshot_date)` |
| `cs_pdf_uploads` | `filename`, `method` (`ai`/`text`), `status` (`analysed`/`imported`), `extracted` (JSON incl. `spec_pk`), `text_preview` | History of PDF uploads |
| `cs_insights` | `kind`, `data_version`, `content` | Cache of AI insights per data version |
| `cs_reports` | `course_date`, `prev_date`, `spec_date`, `spec_prev_date`, `docx_file_id`, `pdf_file_id`, `totals`, who, when | One row per generation; the history shows the latest per report date |
| `cs_report_files` | `name` (unique), `ext`, `mime`, `size`, `data` (BYTEA/BLOB) | Word and PDF files of the reports |
| `cs_import_log` | rows imported or skipped, weeks covered, who, when | Upload history |

### 6.3 ProLearn
| Table | Key columns | Notes |
|---|---|---|
| `pl_courses` | `name` (unique), `moodle_id`, `short_name`, `launch_date` | One per practical-extension course |
| `pl_snapshots` | `course_pk`, `snapshot_date` (unique together), file names, `has_roles`, `has_access`, `modules` (JSON) | One upload = participants list + completion report of the same day |
| `pl_snapshot_people` | `snapshot_pk`, `email`, names, `roles`, `in_participants`, `in_completion`, `modules_done/total`, `module_status` (JSON), `course_complete`, `completed_at` | Raw facts only; who counts as a student is decided when reading |
| `pl_person_roles` | `email` (unique), `role` (student/staff/exclude), `note` | Manual exceptions; apply to every course and snapshot |

### 6.4 Virtual Cyber Range
| Table | Key columns | Notes |
|---|---|---|
| `vcr_users` | `external_id` (CSA visitor id, unique), `email` (unique), names, `role` + raw `audience`, `institution`, `study_level`, `industry_sector`, `organisation`, `courses_clicked` (JSON list), `marketing_opt_in`, `privacy_version`, `registered_at`, `saved_at`, `last_seen_at`, `source`/`medium`/`campaign`/`referrer`, `country`, `email_type`, simulation progress, `first_via`/`last_via` | One row per person; upserted by CSA id, then email; the first CSA id is kept |
| `vcr_interest` | `course_id` + `email` (unique together), names, `audience`/`role`, institution/study level/sector/organisation, `marketing_opt_in`, `created_at` | Register Interest details |
| `vcr_interest_counts` | `course_id`, `count`, `taken_at` | One point per sync where a course's click count changed |
| `vcr_courses` | `course_id` (unique), `name`, `updated_by` | Readable names; auto-created from the id, editable |
| `vcr_sync_log` | `kind` (webhook/pull/csv), `status`, counts, `error` | Shown on *CSA connection* |
| `settings` | `vcr_last_pull`, `vcr_last_webhook` | Shown as "last synced" |

---

## 7. Coursera Monitoring – rules and calculations

### 7.1 Courses (weekly export)
- **Matching:** rows are matched to courses by **Course ID**. A Course ID seen for the first time is *suggested* when its name or subdomain contains a configured keyword (default `cyber, security`). The admin confirms the list before anything is saved.
- **Weeks:** `Cal Dt Week` can be a date or a week number with `Cal Dt Year`. It is normalised to the Monday of that week.
- **Overlap:** re-uploading a week overwrites it (upsert), so uploads are idempotent. Bundled files load 2025 first, then 2026, so the 2026 file wins for the shared week of 29 Dec 2025.
- **Percentages:** a value with `%` is taken as a percentage; when every bare number in a column is ≤ 1, the column is treated as fractions and multiplied by 100. Domain benchmarks are stored as provided, not recalculated.
- **Cumulative values:** the running sum of weekly counts from the course's first week of data (`course_matrix`).
- **Unique visitors:** the sum of weekly unique visitors. This overcounts people who visit in several weeks, so it is higher than Coursera's all-time unique-visitor figure. The UI labels it accordingly.

### 7.2 Specialisations (PDF snapshots)
Source: Coursera's *Specialization Overview Dashboard* PDF. It shows four headline tiles but **not the specialisation's name**.
- **Flow:** the admin adds one or more PDFs → chooses the specialisation for each from the existing list (each once per batch) → `POST /api/coursera/pdf/analyze` → reviews an editable grid → `POST /api/coursera/pdf/import`.
- **Extraction:** `heuristic_dashboard()` always runs on the pypdf text. pypdf splits words ("Enr olled"), so it removes all whitespace and matches `<n>uniquevisitors<n>enrolledinspecialization<n>completed1+courses<n>completedspecialization`, plus `lastupdated:Oct20,2026`. With `ANTHROPIC_API_KEY`, Claude reads the PDF and its values override the text match; if the AI call fails the text values are kept and a warning is shown.
- **Storage mapping** (same columns as courses): `visitors` = Unique Visitors, `enrollments` = Enrolled In Specialization, `starters` = Completed 1+ Courses, `completions` = Completed Specialization. All values are cumulative.
- **Date:** the snapshot date defaults to the upload date (today), which places the figures on the All Specialisations timeline. The PDF's "Last updated" date is offered as a one-click alternative. Same specialisation + date overwrites.
- **Rates for specialisations:** 1+ course % = completed 1+ ÷ enrolled, Completion % = completed specialisation ÷ enrolled, Conversion % = enrolled ÷ unique visitors. Enrolled-in-specialisation figures are Coursera's own and may differ slightly from the sum of course enrolments.
- Snapshots can also be typed in by hand (Manage & settings → Specialisations).

### 7.3 Executive report
- An editor picks the course report date and comparison date (any two real weeks) and, optionally, a specialisation snapshot date and comparison snapshot. `POST /report/preview` returns the same structure the files use.
- Sections: Executive Summary (generated wording), KPI table, Portfolio Highlights, Top 5 fastest growing (new enrolments between the dates), Top 5 highest completion (min. 100 enrolments), New Course Launch (first data within 182 days), one section per specialisation with data (four tiles + conversion and completion rate, with pp change).
- `POST /report/generate` stores `Cyber Skills Academy Coursera Report YYYY-MM-DD.docx` and `.pdf` in `cs_report_files`. Regenerating the same date replaces both files (same file ids). The page lists generated reports with Word/PDF download buttons (download right) and a delete button (edit).

### 7.4 Shared matrix and tables
`/api/coursera/data?kind=courses|specs` returns `{dates, entities[{cum:{metric:[...]}, has:[...], domain}]}`. The browser computes everything else in `metrics.js`:
- **Last updated** = the last date with real data on or before the chosen date.
- **This week** = the change since that entity's previous real data point.
- **Rates:** Started % = starters ÷ enrolments, Completed % = completions ÷ enrolments, Conversion % = enrolments ÷ visitors. Rate changes are in percentage points (pp). Specialisations relabel these (§7.2).
- **End-of-Week Growth:** the cumulative value at each date column, with % change against the previous column.

### 7.5 Insights
- Rule-based insights are always available. They are computed from `summarise()`: top driver, acceleration and slowdown (last 4 vs previous 4 periods), conversion against domain (4-week window, pp), lowest completion, start rate below 60 % (courses only), new launches, stale data.
- AI insights are generated on request by an editor from the same statistics, and cached in `cs_insights` under a hash of the data (`data_version`). New data invalidates the cache automatically.

### 7.6 ProLearn Monitoring
- **Upload:** pick the course, add the Moodle *participants list* (Participants › Download table data) and the *completion report* (Reports › Activity completion › Download), both from the same day. `POST /prolearn/upload/check` returns the cross-check; `/upload/import` stores it. The snapshot date comes from the form, else from the completion file name (`completion-<short>-YYYYMMDD_hhmm`), else today. Same course + date replaces the earlier upload.
- **Who counts as a student** (`prolearn.classify`, decided on every read): (1) a rule in People & roles; (2) the participants file's Roles column, if present ("Student" → student); (3) otherwise a participant who is also in the completion report is a student (Moodle lists only learners there) and everyone else is staff/manager. People only in the completion report are flagged and not counted as enrolled.
- **Guards:** a participants file named `courseid_<n>` for another Moodle course id is refused; no overlap between the two files is refused (different courses); a different completion short name is a warning. Empty Moodle id / short name are filled in from the file names on the first import.
- **Status per student:** completed (course complete, or every module done), in progress (some modules), not started (none). Module values starting with "Completed" count as done (except "fail grade"); dates like "Monday, 8 December 2026, 3:52 PM" are parsed. "Completed for" = days since the completion date. The export has no last-access column, so "not started" means "no module completed"; if the participants file has *Last access to course*, it is shown.
- **Growth:** enrolled at each upload, change since the previous upload, new / left / newly completed students (by email). The overview carries each course's last value forward to compute the all-courses total.

### 7.7 Virtual Cyber Range
- **Ingest** (details: `docs/CSA_INTEGRATION.md`): `normalise()` snake-cases keys, lifts nested `profile` / `utm` / `simulation` objects and maps field-name variants; `upsert_people()` matches by CSA id then email, keeps the first CSA id, merges `courses_clicked`, and a missing field never overwrites a stored value. Sync (`pull`): `GET /admin/visitors?limit=100` following `nextBefore` until null (full read every time; the API has no "changed since"), then `GET /admin/course-interest` (`upsert_interest`: a count point only when a course's number changes, details upserted by course + email, course names auto-created). A lock lets only one sync run at a time; each run is logged. Webhook: HMAC-SHA256 over `"<ts>.<body>"`, 5-minute window. CSV: dry run first.
- **Panels follow the data:** source, country and simulation-completion panels show only when some stored record has those fields; otherwise a note lists what CSA does not send yet. Without completion data the funnel is *Signed up → Saved their progress*.
- **Derived at ingest:** `source` = UTM source, else referrer host (without www), else "Direct / unknown"; `email_type` = education / government / personal / organisation from the domain; role normalised to student / industry_professional / educator / other.
- **Dashboard:** `/vcr/stats` returns compact rows; the browser groups them by day, week (Monday) or month in the viewer's time zone and computes period-vs-previous-period, this week/month vs the same days of the last week/month, donuts (top 6 + "Other"), and the funnel.

---

## 8. Permissions

Each person has an access level per module (**Coursera Monitoring**, **ProLearn Monitoring**, **Virtual Cyber Range**: `none` < `view` < `edit`) plus a separate **download** right per module (`permissions.py`). ProLearn edit = create courses, upload files, set people roles; download = student CSV. VCR edit = import CSV, sync, remove people, see the connection page; download = user CSV.

| Level | Allows |
|---|---|
| view | dashboards, tables, insights |
| edit | also upload data and PDFs, manage courses/specialisations/settings, AI insights, preview/generate/delete executive reports |
| download | CSV exports and downloading executive reports |

- **Admin** role: always full access, plus Accounts and Administration.
- **Manager** default: view + download in all three modules. **Staff** (`member`) default: Coursera view only. ProLearn and Virtual Cyber Range contain personal data (names, emails), so staff get them only when an admin grants it.
- An admin can override these per person. Overrides are stored as JSON in `staff.permissions`; `effective()` = role defaults overlaid with the overrides. Overrides for removed modules (`pm`, `kb`) are ignored when read and rejected when saved.
- At `none` the module disappears from that person's navigation and home page, and its API returns 403.

The server checks every rule (`ctx.need_perm`, `ctx.need_download`). Hiding controls in the UI is cosmetic.

---

## 9. API reference

All endpoints are JSON and need `Authorization: Bearer <token>`, except login and health. Errors return `{"error": "<message>"}` with 400, 401, 403, 404, 409, 413 or 429.

### Auth and people
| Method | Path | Notes |
|---|---|---|
| POST | `/api/auth/login` | `{username or email, password}` → `{token, user}` (10 h token) |
| GET | `/api/auth/me` | current user with effective permissions |
| POST | `/api/auth/change-password` | `{current, new, email}` → new token |
| GET | `/api/staff` | people list (any signed-in user) |

### Coursera
| Method | Path | Notes |
|---|---|---|
| GET | `/api/coursera/data?kind=courses\|specs` | matrix (§7.4) |
| GET | `/api/coursera/insights?kind=` | rule-based, or cached AI |
| POST | `/api/coursera/insights/generate?kind=` | edit, needs API key |
| GET/POST, PUT/DELETE | `/api/coursera/courses`, `/api/coursera/courses/{pk}` | course management (edit) |
| GET/POST, PUT/DELETE | `/api/coursera/specs`, `/api/coursera/specs/{pk}` | specialisations (edit) |
| POST | `/api/coursera/specs/{pk}/snapshots` | manual snapshot |
| DELETE | `/api/coursera/snapshots/{id}` | |
| POST | `/api/coursera/import` | multipart `file`, `dry_run`, `include_courses` (JSON list) |
| POST | `/api/coursera/pdf/analyze` | multipart `files` (1+ PDFs) + `assign` (JSON list of specialisation ids, same order) → rows to review; nothing saved |
| POST | `/api/coursera/pdf/import` | `{rows:[{upload_id, spec_pk, snapshot_date, visitors, enrollments, starters, completions}]}` |
| GET | `/api/coursera/pdf/uploads` | history |
| GET / PUT | `/api/coursera/settings` | keywords, AI status, import log |
| GET | `/api/coursera/export.csv` | weekly data with cumulative enrolments (download right) |
| GET | `/api/coursera/report/options` | report dates, defaults, history |
| POST | `/api/coursera/report/preview` | `{course_date, prev_date, spec_date?, spec_prev_date?}` (edit) |
| POST | `/api/coursera/report/generate` | same body → Word + PDF stored (edit) |
| GET | `/api/coursera/report/files/{id}` | Word or PDF file as attachment (download right) |
| DELETE | `/api/coursera/report/{id}` | delete that report date and its files (edit) |

### ProLearn (module `prolearn`)
| Method | Path | Notes |
|---|---|---|
| GET | `/api/prolearn/overview` | courses with per-upload series, all-courses totals, dates |
| POST, PUT, DELETE | `/api/prolearn/courses`, `/api/prolearn/courses/{id}` | course management (edit) |
| GET | `/api/prolearn/courses/{id}?snapshot=` | one course: series, uploads, current snapshot with students, not counted, changes, module counts |
| GET | `/api/prolearn/courses/{id}/export.csv?snapshot=&list=all\|completed\|in_progress\|not_started` | download right |
| POST | `/api/prolearn/upload/check`, `/api/prolearn/upload/import` | multipart `course_pk`, `participants`, `completion`, optional `snapshot_date` (edit) |
| DELETE | `/api/prolearn/snapshots/{id}` | edit |
| GET, PUT | `/api/prolearn/roles` | list; `{email, role: student\|staff\|exclude\|auto, note}` (edit) |

### Virtual Cyber Range (module `vcr`)
| Method | Path | Notes |
|---|---|---|
| POST | `/api/vcr/webhook` | **public**, signed with `CSA_WEBHOOK_SECRET` (see docs/CSA_INTEGRATION.md) |
| GET | `/api/vcr/stats` | compact rows for the dashboard |
| GET | `/api/vcr/users?q=&role=&source=&country=&email_type=&institution=&study_level=&industry_sector=&course=&status=(saved/not_saved/completed/not_completed)&from=&to=&sort=&dir=&limit=&offset=` | paged list |
| GET | `/api/vcr/interest` | register interest: per-course clicks and change, count history, people, course names |
| GET | `/api/vcr/interest/export.csv?course=` | download right |
| PUT | `/api/vcr/courses` `{course_id, name}` | rename a course (edit) |
| GET | `/api/vcr/users/export.csv` | same filters, download right |
| DELETE | `/api/vcr/users/{id}` | edit |
| POST | `/api/vcr/import` | multipart `file`, `dry_run` 1/0 (edit) |
| GET, POST | `/api/vcr/integration`, `/api/vcr/sync` | connection status and sync now (edit) |

### Accounts (admin role)
| Method | Path | Notes |
|---|---|---|
| GET | `/api/accounts` | accounts with effective permissions, module catalogue, role defaults |
| POST | `/api/accounts` | `{name, email*, username?, role, title, department, can_sign_in, password?, permissions?}` → `{id, username, temp_password}` |
| PUT / DELETE | `/api/accounts/{id}` | edit (role, status, permissions, profile) / delete |
| POST | `/api/accounts/{id}/reset-password` · `/sign-out` · `/remove-login` | security actions (all end open sessions) |
| GET | `/api/accounts/audit?limit=`, `/api/accounts/username-hint?name=` | audit log; suggested username |

### Admin
`GET /api/health` (public), `GET /api/admin/system`, `POST /api/admin/demo` `{scope: "coursera", action: clear|load, confirm: "CONFIRM"}`.

---

## 10. Frontend

### 10.1 Principles
- **No build step, no framework, no external CDN.** The browser loads `js/main.js` as an ES module and it imports the rest. To change the UI, edit a file and reload.
- **All DOM is created with `h(tag, attrs, ...children)`** (`ui.js`). Text always goes through `textContent`, never `innerHTML`, so user data can't inject HTML.
- `h()` sets style keys starting with `--` through `style.setProperty`, and skips `null`/`false` children. Native `el.append(x)` does not (it prints "null").
- **Pages never import `main.js`** (no circular imports). They get permission helpers through `ctx`.

### 10.2 Routing and links
The router (`main.js`) maps `location.hash` to a page module. **Every page has its own URL**, and every navigation is a real `<a href="#/...">`, so right-click → *Open link in new tab* works everywhere. The session token lives in `localStorage`, so a new tab is already signed in. Unknown URLs (including old `#/pm` and `#/kb` links) show the home page.

| URL | Page |
|---|---|
| `#/` | Home (module buttons) |
| `#/coursera/courses`, `#/coursera/courses/{id}` | All Courses (optionally focused on one course) |
| `#/coursera/specs`, `#/coursera/specs/{id}` | All Specialisations |
| `#/coursera/report` | Executive report (edit) |
| `#/coursera/upload`, `#/coursera/pdf`, `#/coursera/manage` | Upload data, Upload PDF, Manage & settings (edit) |
| `#/prolearn`, `#/prolearn/course/{id}[/{snapshotId}]` | ProLearn overview; one course (optionally an earlier upload) |
| `#/prolearn/upload[/{courseId}]`, `#/prolearn/courses`, `#/prolearn/people` | Upload files, Manage courses, People & roles (edit) |
| `#/vcr`, `#/vcr/users`, `#/vcr/interest` | Free-simulation dashboard; users list; register interest |
| `#/vcr/import`, `#/vcr/connection` | Import CSV, CSA connection (edit) |
| `#/accounts`, `#/accounts/u/{id}`, `#/accounts/matrix`, `#/accounts/audit` | Accounts list, one person, permission matrix, audit log (admin) |
| `#/admin` | Administration (admin) |

Top navigation: **Home · Coursera Monitoring · ProLearn Monitoring · Virtual Cyber Range** (each only when permitted). Accounts & permissions and Administration are in the avatar menu.

Rules for new UI:
- A clickable item that goes somewhere is an `<a href>`, never a `div` with `onclick`. For table rows, use `table({ rowHref })`.
- Actions such as buttons and checkboxes inside a linked row must not navigate. `table()` ignores row clicks that start on `a`, `button`, `input`, `select` or `label`.
- Changing a filter that should be shareable updates the URL with `history.replaceState`, which avoids a full re-render (see `setFocus` in `coursera.js`).

### 10.3 Modules
| File | Contents |
|---|---|
| `main.js` | Shell (top bar shows only permitted modules), router with per-module guard, session-expiry handling, first-sign-in "Complete your account", `ctx` helpers (`isAdmin`, `can(module, level)`, `canDownload(module)`) |
| `api.js` | `api.get/post/put/patch/del/upload/blob`; on 401 shows sign-in |
| `ui.js` | `h`, `table` (sortable, `rowHref`), `formModal`, `modal`, `confirmDialog`, `toast`, `kpi`, `card`, `badge`, `avatar`, `segmented`, `tabs`, `download`, formatters `fmt.*` |
| `charts.js` | `lineChart` (hover tooltip, clickable legend, `onPick`), `barChart` (`titleFormat` for tooltips), `donut` (top 6 + Other, legend with counts and %, `onPick`; validated colour-blind-safe `CATEGORICAL` palette), `sparkline` |
| `metrics.js` | Pure Coursera calculations (no DOM) |
| `pages/coursera.js` | Coursera module with its own left sidebar: dashboards, upload, PDF flow, manage, executive report |
| `pages/prolearn.js` | ProLearn module (purple, `.mod.pl`): overview, course page with student lists and role selector, upload check/import, manage courses, people & roles |
| `pages/vcr.js` | Virtual Cyber Range module (teal, `.mod.vr`): dashboard (filters, growth, donuts, funnel; panels shown only for fields CSA sends), users (server-side paging), register interest, import CSV, CSA connection |
| `pages/accounts.js` | Accounts list, create/edit account with permission editor, person page with security actions, permission matrix, audit log |
| `pages/admin.js`, `home.js`, `login.js` | |

### 10.4 Page pattern
Each page is an `async function page(ctx)` that fetches data and returns a DOM element. UI state that should survive a re-render (chart metric, filters, as-of date) lives in a small module-level object (`state` in `coursera.js`).

### 10.5 Styling
Brand theme at the end of `app.css`: red `#D6001C` (dark `#A6192E`, light `#FDE8EB`), charcoal `#2B2F36`, white background, Segoe UI. Module colours re-define `--red/--red-d/--red-l` inside the module wrapper: ProLearn purple `#6B2FB3` (`.pl`), Virtual Cyber Range teal `#0F766E` (`.vr`); up/down changes keep green/red there. Layouts collapse to one column under 700–1100 px.

---

## 11. Security

| Control | Implementation |
|---|---|
| Authentication | Username **or email** + password → HS256 JWT (10 h) carrying `session_epoch`. Every request re-reads the account, so a deactivated, deleted or sign-in-removed user is locked out at once. |
| Session revocation | `session_epoch` is incremented on password change, password reset, "sign out everywhere", removing sign-in, deactivation, and any change of role or permissions; older tokens then fail with 401. |
| Passwords | scrypt (N=2^14, r=8, p=1) with a random salt; policy: 10+ characters, mixed case, a digit. Admin-created accounts get a generated 16-character password (shown once) and must set their own password and confirm their email at first sign-in. |
| Audit | `audit_log` records sign-ins, failed and locked sign-ins (with IP), and every account/permission change; visible in Accounts → Audit log. |
| Brute force | 6 failed sign-ins per (IP, username) lock that pair for 15 minutes (in memory). |
| Authorisation | Enforced in handlers (§8), never only in the UI. |
| Admin safety | You can't demote, deactivate or delete yourself, and the last active admin can't be removed. |
| XSS | No `innerHTML` in app code; CSP `script-src 'self'`, `frame-ancestors 'none'`. |
| Other headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store` on the API. |
| SQL injection | Parameterised queries only. Table and column names in dynamic SQL come from code constants, never from input. |
| Uploads | 30 MB CSV/XLSX, 25 MB per PDF (magic bytes checked), parsed in memory, not stored. Report files are served as `application/octet-stream` attachments with `Content-Security-Policy: sandbox`. |
| Data sent to AI | Only when an API key is configured: the uploaded PDF (for extraction) and aggregated course statistics (for insights). No staff data is sent. |

---

## 12. Operations

### 12.1 Logs
The app logs to stdout (Railway → Deployments → Logs). The first start prints `FIRST RUN` if it generated an admin password.

### 12.2 Backups and restore
Use Railway's Postgres backups, or `pg_dump` / `psql` (see DEPLOY.md). Everything, including report files, lives in the database; the container is stateless.

### 12.3 Schema changes (migrations)
- `SCHEMA` in `db.py` always describes the **latest** tables. New installs create them directly.
- To change an existing table, **append** an entry to `MIGRATIONS`, for example `(4, ["ALTER TABLE cs_courses ADD COLUMN owner TEXT"])`, **and** update the matching `CREATE TABLE` in `SCHEMA`.
- On start-up, migrations with a version above `settings.schema_version` run in order inside one transaction, and the version is saved. An `ALTER TABLE … ADD COLUMN` is skipped when the column already exists (`DB.column_exists`), because `SCHEMA` may just have created that table in its latest shape (schema 5 added the Tracking API columns to `vcr_users`).
- Never edit or reorder a released migration; add a new one. Prefer additive changes (new columns or tables). Drop columns only after the code no longer reads them.

### 12.4 Upgrading from a version with the Project Board / Knowledge Base
- The first start of schema version 3 copies previously generated executive reports into `cs_report_files` and re-points `cs_reports` (`reports_moved` flag).
- The old `pm_*` and `kb_*` tables are **left untouched and unused**, so no data is lost by upgrading. When you are sure you no longer need it, drop them by hand, for example in Railway → Postgres → Data, or with `psql`:
  `DROP TABLE IF EXISTS kb_links, kb_blobs, kb_files, kb_folders, pm_activity, pm_progress, pm_resources, pm_task_deps, pm_task_assignees, pm_tasks, pm_milestones, pm_groups, pm_members, pm_projects CASCADE;`
- Sample staff accounts from earlier versions (usernames starting with `demo.`) are not removed automatically; delete them in Accounts.

### 12.5 Resetting Coursera data
Administration page, or `POST /api/admin/demo` with scope `coursera`. *Clear* deletes courses, weekly data, specialisations, snapshots and PDF history (reports are kept). *Reload* re-imports the bundled files and recreates the specialisation list.

### 12.6 Privacy
ProLearn and Virtual Cyber Range store names and emails. Access is off for staff by default; exports need the download right. A VCR person can be removed (privacy request); delete them on csa.mq.edu.au too or a full re-sync brings them back. A ProLearn course and all its uploads can be deleted.

### 12.7 Scaling notes
Expected load is tens of users. If you ever need more than one worker:
1. Move `bootstrap()` into a release/pre-deploy command.
2. Move the login throttle to the database or Redis, and run the Virtual Cyber Range pull in only one worker (or as a cron job calling `POST /api/vcr/sync`).
3. Then raise the worker count.

---

## 13. Testing

- `tests/smoke.py BASE_URL ADMIN_PASSWORD 2025.csv 2026.xlsx` runs 182 end-to-end checks against a running server: auth, the Coursera matrix against known real figures (for example, Cyber Security: Essentials = 5,276 cumulative enrolments in the week of 27 Jul 2026), uploads of the two real yearly exports (idempotent), the specialisation PDF flow (`tests/fixtures/specialization_overview_dashboard.pdf`), account management and permissions, the executive report, **ProLearn** (synthetic Moodle files generated in the test: cross-check, roles column, wrong-course guards, growth/new/left/newly completed, exclusions, export, permissions) and **Virtual Cyber Range** (webhook signatures and replay window, progress events, batch, CSV dry run/import, filters, export, permissions; Tracking API sync against a mock of `/admin/visitors` (nextBefore paging) and `/admin/course-interest` when `CSA_MOCK_PORT` is set: profile flattening, CSA id kept, course filter, saved progress, click-count points only on change, course names, refused key).
- Start the server with `CSA_WEBHOOK_SECRET=test-webhook-secret`, `CSA_API_URL=http://127.0.0.1:<port>/api/v1`, `CSA_API_TOKEN=mock-token`, `CSA_SYNC_START_DELAY=99999` and run the test with `CSA_MOCK_PORT=<port>`.
- Run it on a **fresh** database (it changes data). It passes on SQLite and PostgreSQL 16.
- `tests/run_pg_cli.py` is a **test-only** harness that runs the app against PostgreSQL through the `psql` command line. It was used where psycopg2 couldn't be installed, and production never uses it.
- **Before every release:** run the smoke test on PostgreSQL, then click through All Courses, All Specialisations, Upload your PDF and Executive report, and use right-click → open in new tab.

---

## 14. How to extend

**Add a Coursera metric column** (example: a course `owner`):
1. `db.py`: add the column to `CREATE TABLE cs_courses` and a migration `(4, ["ALTER TABLE cs_courses ADD COLUMN owner TEXT"])`.
2. `coursera.py`: accept it in `save_course` (with validation) and return it from `list_courses` / the matrix if the dashboards need it.
3. `coursera.js`: add it to the course form in Manage & settings and, if needed, a table column.
4. `tests/smoke.py`: add a check. Update §6 of this guide.

**Add an API endpoint:** write `def handler(ctx)` in the right module, use `with ctx.db.tx() as c:`, raise `ApiError` for user errors, and append a `Route` to that module's `routes`. Check permissions inside the handler.

**Add a page:** add a section to the Coursera sub-router in `courseraPage` (or a new route in `main.js`), give it a `#/` URL, link to it with `<a href>`, and add it to §10.2.

**Add a new module:** add it to `permissions.MODULES` and `ROLE_DEFAULTS`, wrap its routes with `api(fn, module="<key>")`, add a route and nav entry in `main.js` and a home card in `home.js`.

---

## 15. Conventions that keep the system stable

1. **The server is the source of truth** for every rule and permission.
2. **One transaction per user action.** No partial writes.
3. **Derived values are never stored** (cumulative course totals, rates).
4. **Portable SQL and ISO-text dates,** so the same code runs on PostgreSQL and SQLite.
5. **Idempotent start-up and uploads.** Restarting or re-uploading never duplicates data.
6. **Append-only migrations** (§12.3).
7. **Pinned dependencies** in `requirements.txt`. Upgrade deliberately, then run the smoke test.
8. **No external runtime dependencies in the browser** (no CDN), so the UI doesn't break when a third-party host changes.
9. **English only** in code, UI text, data files and tests.
10. **Every page is a link,** and every link is an `<a href>`.
11. **Keep this guide under 1,000 lines** and current.

---

## 16. Known limitations

- Unique visitors for courses are a sum of weekly values (§7.1).
- The login throttle is per process and resets on redeploy.
- No email notifications. Temporary passwords must be passed on by the admin (copy button), not emailed by the app.
- PDF extraction depends on PDF quality and should always be reviewed (the UI requires that review step).
- Report files are kept in the database; that is fine for hundreds of reports.
- ProLearn "not started" means no module completed: Moodle's exports do not say whether someone opened the course unless the participants file includes *Last access to course*.
- The Virtual Cyber Range dashboard aggregates in the browser; that stays fast up to roughly 100,000 sign-ups. Beyond that, move the grouping to SQL.
