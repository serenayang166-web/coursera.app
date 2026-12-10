# Cyber Skills Academy

Internal web app for the Cyber Skills Academy team. It has four parts:

1. **Coursera Monitoring** (red) – running totals, Weekly Stats, End-of-Week Growth and insights for every Cyber Security course (from the weekly Coursera CSV/Excel export) and every specialisation (from the Specialization Overview Dashboard PDFs), plus a one-click Executive report in Word and PDF.
2. **ProLearn Monitoring** (purple) – enrolments and module completion for the ProLearn practical-extension courses, from two Moodle exports per course (participants list + completion report), cross-checked so only students are counted.
3. **Virtual Cyber Range** (teal) – everyone who signs up for the free Foundation (Macronis) simulation on csa.mq.edu.au and every "Register Interest" on the course pages, pulled from the csa.mq.edu.au Tracking API every 15 minutes, with growth by day/week/month, audience pie charts (audience, courses clicked, institution, study level, sector), saved progress and click counts per course.
4. **Accounts & Permissions** (admins only) – create accounts with a generated password and required email, choose Admin / Manager / Staff, and set each person's access per module (no access / view / edit) and whether they may export. Password resets, "sign out everywhere", and an audit log of sign-ins and changes.

Single service: a Python (Starlette) API that also serves the front end, with a PostgreSQL database. Ready for Railway.

---

## Deploy to Railway

Full step-by-step instructions: **[DEPLOY.md](DEPLOY.md)**. Architecture and maintenance: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

1. Push this folder to a GitHub repository (or use `railway up` from the folder).
2. In Railway: **New Project → Deploy from GitHub repo** and pick the repository. Railway detects `railway.json` and builds the `Dockerfile`.
3. **+ New → Database → PostgreSQL** in the same project.
4. Open the web service, go to **Variables**, and add:

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (reference variable) |
   | `SECRET_KEY` | a long random string |
   | `ADMIN_USERNAME` | `admin` |
   | `ADMIN_PASSWORD` | a strong password (10+ characters, upper and lower case, a number) |
   | `ANTHROPIC_API_KEY` | *optional* – turns on AI PDF extraction and AI-written insights |
      | `CSA_API_URL`, `CSA_API_TOKEN` | *optional* – csa.mq.edu.au Tracking API (`https://csa.mq.edu.au/api/v1`) and its read-only key, read every 15 minutes (`CSA_SYNC_MINUTES`). `CSA_WEBHOOK_SECRET` only if CSA pushes data |

5. **Settings → Networking → Generate Domain**, then open the URL and sign in as `admin`.

On first start the app creates its tables and the admin account, then loads the bundled Coursera data from `seed_data/`. If you forget `ADMIN_PASSWORD`, a random one is printed once in the deploy logs.

The health check is at `/api/health`.

### Run locally

```bash
cd backend
pip install -r requirements.txt
ADMIN_PASSWORD='LocalAdmin123' uvicorn app.main:app --reload --port 8000
# open http://localhost:8000  (no DATABASE_URL => a local SQLite file in backend/data/)
```

---

## Coursera Monitoring

Left-hand menu: **All Courses · All Specialisations · Executive report · Upload your data · Upload your PDF · Manage & settings**.

### All Courses / All Specialisations
Both pages use the same layout and calculations:

- **KPI strip**: total enrolled, completed, completion rate and conversion rate, each compared with the previous update.
- **Running Total chart**: one line per course (or specialisation) from its first data point. You can switch the metric (enrolments, unique visitors, started, completed), view a single course, change the range (All, 12M, 6M, 3M, 1M), pick an "up to" date, or click a point on the chart to set the as-of date for the tables. Choosing a single course also shows its weekly bars and its conversion against the Coursera domain benchmark.
- **Table 1 – Weekly Stats**: course, last updated, unique visitors, this week (+N enrolled), total enrolled, started, completed, and Started %, Completed % and Conversion % as progress bars with ▲/▼ percentage-point changes against the previous update. Filter by year or by a specific week. Sortable, with a totals row and CSV export.
- **Table 2 – End-of-Week Growth**: cumulative value at the end of each week with % growth against the previous column. Show the last 5, 10 or 15 weeks or all of them, switch the metric, and export to CSV.
- **Insights**: rule-based insights by default (top drivers, acceleration and slowdown, conversion against the domain benchmark, completion and start rates, new launches, stale data). With `ANTHROPIC_API_KEY` set, people with edit access can click **Generate AI insights**; the result is cached until the data changes.

### Upload your data (courses)
Upload the weekly or ad-hoc Coursera export (`.csv` or `.xlsx`, in the same layout as *Macquarie Metrics – DND*). Rows are matched by **Course ID**. You see a preview first:

- courses already tracked (updated),
- new Cyber Security courses found by keyword (name or subdomain contains *cyber* or *security*), ticked by default,
- everything else in the file, ignored unless you tick it.

Weeks already in the database are overwritten by the newer file and new weeks are added, so uploading the same file twice is safe. Percentages are accepted as either `14.48%` text or `0.1448` fractions.

### Upload your PDF (specialisations)
Upload Coursera's **Specialization Overview Dashboard** PDFs in four steps:
1. **Add PDFs** – one or several at once (drag and drop or choose files).
2. **Choose specialisation** – the PDF does not contain the name, so pick it for each file from the list (Leadership, Manager Certificate, Essentials for Governance, Risk & Compliance, DevOps, Data & Identity Security, Essentials for AI, Data, Privacy and AI Security, Essentials for Forensics, AI-Powered Cybersecurity).
3. **Analyse** – the four tiles are read: *Unique Visitors, Enrolled In Specialization, Completed 1+ Courses, Completed Specialization*. With `ANTHROPIC_API_KEY` Claude reads the PDF; without it the PDF text is matched (works for the standard dashboard).
4. **Review & import** – check or correct the figures (conversion and completion rates update live), then **Import**. The snapshot date is the upload date (the PDF's "Last updated" date is one click away). The chart and both tables update immediately.

Add, rename or remove specialisations, or type a snapshot by hand, in **Manage & settings → Specialisations**.

### Executive report
Pick the report date and the comparison date for All Courses (and optionally a specialisation snapshot date), check the preview, then **Confirm and generate**. A Word and a PDF file are created and listed under **Generated reports** on the same page, with download buttons; generating the same date again replaces them.

### How the numbers are calculated
- The Coursera export gives **weekly** counts. Course totals are the running sum since each course's first week of data.
- **Unique visitors** is the sum of the weekly unique-visitor counts. Someone who visits in several weeks is counted once per week, so this figure is higher than Coursera's de-duplicated all-time "unique visitors" and the conversion rate is lower. Enrolled, started and completed are exact.
- Started % = started ÷ enrolled · Completed % = completed ÷ enrolled · Conversion % = enrolled ÷ unique visitors.
- Specialisations are cumulative snapshots taken from the PDFs; changes are measured between consecutive snapshots. 1+ course % = completed 1+ courses ÷ enrolled · Completion % = completed specialisation ÷ enrolled · Conversion % = enrolled ÷ unique visitors.

### Starting data
`seed_data/` contains the 2025 CSV and 2026 Excel exports filtered to the **18 Cyber Security courses** (1,123 weekly rows, 19 May 2025 – 12 Oct 2026). Where the two files share the week of 29 Dec 2025, the 2026 file wins. The nine specialisations are created by name only, with no figures, until you upload their PDFs.

---

## ProLearn Monitoring

1. **Manage courses → New course** for each practical extension (name; the Moodle course ID and short name fill in automatically from the file names).
2. In Moodle, on the same day, download for that course:
   - **Participants** › select all › *Download table data as* Excel/CSV (`courseid_<id>_participants`)
   - **Reports › Activity completion** › *Download* CSV/Excel (`completion-<course>-<date>`)
3. **Upload files** → choose the course → add both files → **Check files** → **Import**. The snapshot date is read from the completion file name.

**Who is counted:** only students. If the participants file has a Roles column, "Student" counts. If not, a participant counts as a student when they also appear in the completion report (Moodle lists only learners there); teachers and managers do not. Test accounts can be excluded in **People & roles** or straight from a course's student list. The rule applies to all uploads, including past ones.

**Each course page shows** enrolled students and change since the last upload (new / left / newly completed), completed (with date and "completed for N days"), in progress (modules done out of six), not started (no module completed), staff and other people not counted, the module-by-module completion, the trend over uploads, and every upload, which can be viewed or deleted. Lists can be exported to CSV with the download right.

## Virtual Cyber Range

Data arrives automatically once csa.mq.edu.au is connected (see **[docs/CSA_INTEGRATION.md](docs/CSA_INTEGRATION.md)**, written for the CSA web team):
- **Tracking API** (main): every 15 minutes the app reads `/admin/visitors` (all pages) and `/admin/course-interest` from `CSA_API_URL`.
- **Webhook** (optional): CSA can push records to `https://<app>/api/vcr/webhook`, signed with `CSA_WEBHOOK_SECRET`.
- **Import CSV**: to back-fill or when the API is not set up. It is safe to re-import.

The dashboard has period filters (30 days to all time, or custom), daily/weekly/monthly growth, this week/month vs the same days before, pie charts by audience, courses clicked, institution, study level, industry sector and email type, the funnel (signed up → saved progress), and a searchable user list with CSV export. The **Register interest** page shows click counts per course over time, the people who left their details (filter, search, CSV export) and editable course names. Source, country and simulation-completion panels appear automatically once CSA adds those fields.

## Accounts & Permissions

Top navigation: **Home · Coursera Monitoring · ProLearn Monitoring · Virtual Cyber Range**. *Accounts & permissions* and *Administration* are in the avatar menu (top right), for admins only.

| | Coursera Monitoring | ProLearn Monitoring | Virtual Cyber Range |
|---|---|---|---|
| **Admin** | full | full | full |
| **Manager** (default) | view + export | view + export | view + export |
| **Staff** (default) | view | no access | no access |

- **View**: dashboards, tables and lists. **Edit**: uploads, imports, course and people management, reports, sync. **Export**: CSV downloads (and Coursera reports).
- ProLearn and Virtual Cyber Range contain student names and emails, so staff get access only when an admin grants it.
- Admins can change any of these per person. Every page is a real link, so you can right-click → *Open in new tab*.

---

## Project structure

```
backend/app/
  main.py        app setup, first-run bootstrap, admin endpoints, security headers
  db.py          schema + thin DB layer (PostgreSQL in production, SQLite locally)
  auth.py        scrypt password hashing, JWT sessions, login throttling
  core.py        request handling, permissions, validation helpers
  coursera.py    Coursera data, uploads, PDF snapshots, insights
  ai.py          optional Claude API calls (PDF extraction, insights)
  report.py      executive report (figures, Word + PDF files)
  prolearn.py    ProLearn Monitoring (Moodle participants + completion exports)
  vcr.py         Virtual Cyber Range (csa.mq.edu.au Tracking API, webhook, CSV)
  people.py      sign-in, accounts & permissions, audit log
  permissions.py module access levels and role defaults
  seed.py        starting data (bundled Coursera files, specialisation names)
frontend/        plain ES modules + CSS, no build step (charts are hand-built SVG)
seed_data/       starting Coursera exports (Cyber Security courses only)
tests/smoke.py   end-to-end API test (166 checks across all modules)
docs/            ARCHITECTURE.md (maintenance guide) and CSA_INTEGRATION.md (contract for the CSA web team)
```

Security notes: all API routes need a signed-in session; passwords are hashed with scrypt; repeated failed sign-ins are locked out for 15 minutes; there must always be at least one active admin; the strict Content-Security-Policy blocks inline scripts; and user text is never inserted as HTML.
