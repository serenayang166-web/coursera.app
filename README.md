# Cyber Skills Academy

Internal web app for the Cyber Skills Academy team. It focuses on one job, monitoring the Academy's courses and specialisations on Coursera, and has two parts:

1. **Coursera Monitoring** – running totals, Weekly Stats, End-of-Week Growth and insights for every Cyber Security course (from the weekly Coursera CSV/Excel export) and every specialisation (from the Specialization Overview Dashboard PDFs), plus a one-click Executive report in Word and PDF.
2. **Accounts & Permissions** (admins only) – create accounts with a generated password and required email, choose Admin / Manager / Staff, and set each person's Coursera Monitoring access (no access / view / edit) and whether they may export CSV files and download reports. Password resets, "sign out everywhere", and an audit log of sign-ins and changes.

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

## Accounts & Permissions

Top navigation: **Home · Coursera Monitoring**. *Accounts & permissions* and *Administration* are in the avatar menu (top right), for admins only.

| | Coursera Monitoring | Export CSV files / download reports |
|---|---|---|
| **Admin** | full (plus Accounts and Administration) | yes |
| **Manager** (default) | view | yes |
| **Staff** (default) | view | no |

- **View**: dashboards, tables and insights.
- **Edit**: also upload data and PDFs, manage courses, specialisations and settings, AI insights, and the Executive report.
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
  people.py      sign-in, accounts & permissions, audit log
  permissions.py module access levels and role defaults
  seed.py        starting data (bundled Coursera files, specialisation names)
frontend/        plain ES modules + CSS, no build step (charts are hand-built SVG)
seed_data/       starting Coursera exports (Cyber Security courses only)
tests/smoke.py   end-to-end API test (94 checks, incl. uploading the full 2025/2026 exports and a real specialisation PDF)
```

Security notes: all API routes need a signed-in session; passwords are hashed with scrypt; repeated failed sign-ins are locked out for 15 minutes; there must always be at least one active admin; the strict Content-Security-Policy blocks inline scripts; and user text is never inserted as HTML.
