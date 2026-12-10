# Deploying Cyber Skills Academy to Railway

Cyber Skills Academy is one web service (Python API + static front end) plus one PostgreSQL database.
Deploying takes about 10 minutes. You need a Railway account and (recommended) a GitHub account.

---

## 1. Put the code in a GitHub repository

1. Unzip `cyber-skills-academy-railway.zip`. You get a folder called `csa-hub`.
2. Create a new **private** repository on GitHub (for example `csa-hub`).
3. Upload the **contents** of the `csa-hub` folder (so `Dockerfile` and `railway.json` sit at the top level of the repository):

   ```bash
   cd csa-hub
   git init
   git add .
   git commit -m "Cyber Skills Academy initial version"
   git branch -M main
   git remote add origin https://github.com/<your-account>/csa-hub.git
   git push -u origin main
   ```

   (Alternative without GitHub: install the Railway CLI and run `railway up` inside the folder.)

## 2. Create the Railway project

1. In Railway: **New Project → Deploy from GitHub repo** → pick `csa-hub`.
2. Railway reads `railway.json` and builds with the `Dockerfile`. The first build takes 2–3 minutes. It will fail health checks until the database is attached; that is expected.

## 3. Add PostgreSQL

1. In the same project: **+ Create → Database → Add PostgreSQL**.
2. Wait until the Postgres service shows *Active*.

## 4. Set the variables

Open the **web service** (not the database) → **Variables** → add:

| Variable | Value | Required |
|---|---|---|
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (type it exactly like this; Railway links it to the database) | Yes |
| `SECRET_KEY` | A long random string, e.g. the output of `python -c "import secrets; print(secrets.token_urlsafe(48))"` | Yes |
| `ADMIN_USERNAME` | `admin` | Yes |
| `ADMIN_PASSWORD` | A strong password: 10+ characters with upper case, lower case and a number | Yes |
| `ADMIN_EMAIL` | Your email (recommended: every account needs an email; without it you are asked for it at first sign-in) | Recommended |
| `ANTHROPIC_API_KEY` | Enables AI PDF extraction and AI insights in Coursera Monitoring | Optional |
| `ANTHROPIC_MODEL` | Override the AI model (default `claude-sonnet-5-5`) | Optional |
| `CSA_API_URL` | csa.mq.edu.au Tracking API base: `https://csa.mq.edu.au/api/v1` (Virtual Cyber Range) | To turn on the sync |
| `CSA_API_TOKEN` | Read-only API key from the CSA web team. Only here, never in code or chat | To turn on the sync |
| `CSA_WEBHOOK_SECRET` | Optional: shared secret if CSA later pushes data to the webhook | Optional |
| `CSA_SYNC_MINUTES` | How often to pull (default 15, minimum 5) | Optional |

Click **Deploy** (or wait for the automatic redeploy).

## 5. Open the app

1. Web service → **Settings → Networking → Generate Domain**.
2. Open the URL, sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.
3. Check `https://<your-domain>/api/health` returns `{"status":"ok"}`.

On the very first start the app automatically:
- creates all tables,
- creates the admin account,
- loads the bundled Coursera data (18 Cyber Security courses, May 2025 – Oct 2026),
- creates the nine specialisation names (no figures until you upload their PDFs).

If you forgot `ADMIN_PASSWORD`, a random password is printed once in **Deployments → View logs** (search for `FIRST RUN`).

---

## After the first deploy

- **Create your team**: avatar menu (top right) → **Accounts & permissions** → *Create account*. Enter name and email, pick the role (Admin / Manager / Staff), choose their Coursera Monitoring access (view or edit) and whether they may export CSV files and download reports, and copy the generated temporary password to send privately. At first sign-in they set their own password and confirm their email.
- **Weekly Coursera upload**: Coursera Monitoring → Upload your data.
- **Specialisation figures**: Coursera Monitoring → Upload your PDF (one or more Specialization Overview Dashboard PDFs; choose the specialisation for each, analyse, import).
- **Changing variables later**: `ADMIN_PASSWORD` is only used when no admin exists. Change passwords inside the app instead.
- **Keep `SECRET_KEY` stable**: changing it signs everybody out (nothing else breaks).

## Updating the app

Push to the `main` branch; Railway rebuilds and redeploys automatically. Database tables are kept. Schema changes in new versions are applied automatically at start-up (see `docs/ARCHITECTURE.md` → *Schema changes*).

## Upgrading to the version with ProLearn and Virtual Cyber Range

Push the new code; the new tables are created automatically on start (schema version 4) and existing data is kept. Then:
- Accounts & permissions: give staff access to the new modules where needed (staff have no access to them by default; managers can view and export).
- ProLearn: create the courses and upload the Moodle files.
- Virtual Cyber Range: send `docs/CSA_INTEGRATION.md` to the CSA web team; set `CSA_WEBHOOK_SECRET` now (the webhook URL is on *Virtual Cyber Range → CSA connection*) and `CSA_API_URL` / `CSA_API_TOKEN` once their API exists. Meanwhile use *Import CSV*.

## Upgrading from the earlier version (with Project Board / Knowledge Base)

Just push the new code; nothing else is needed.
- Executive reports generated earlier are moved automatically on the first start and appear under *Executive report → Generated reports*.
- The old project and Knowledge Base tables are **kept in the database but no longer used**, so nothing is lost. To delete them for good, see `docs/ARCHITECTURE.md` §12.4.
- Sample staff accounts from the earlier version (usernames starting with `demo.`) can be deleted in Accounts & permissions.

## Data storage

Everything, including the generated Word/PDF reports, is stored **inside the PostgreSQL database** (no extra service or volume needed). It survives redeploys and is included in database backups.

## Backups

- Railway Postgres: enable **Backups** on the database service (Pro plan), or run a manual dump:
  `pg_dump "$DATABASE_URL" > csa_hub_$(date +%F).sql` (copy `DATABASE_URL` from the Postgres service → *Connect*).
- Restore: `psql "$DATABASE_URL" < csa_hub_YYYY-MM-DD.sql`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Deploy fails health check, logs say `could not connect to server` | `DATABASE_URL` is missing or not `${{Postgres.DATABASE_URL}}`; Postgres service not running |
| "Incorrect username or password" for admin | An admin already existed from an earlier deploy; `ADMIN_PASSWORD` is ignored then. Reset by deleting the admin row in Postgres or ask another admin to reset it in Staff |
| "Too many failed attempts" | Wait 15 minutes, or redeploy (the lock is kept in memory) |
| Everybody signed out after a deploy | `SECRET_KEY` changed, or not set (then a key is stored in the database; that is fine) |
| PDF upload says AI is not configured | Optional. Without `ANTHROPIC_API_KEY` the four figures are read from the PDF text; set the key for AI reading of non-standard PDFs |

## Run it locally (optional)

```bash
cd csa-hub/backend
pip install -r requirements.txt
ADMIN_PASSWORD='LocalAdmin123' uvicorn app.main:app --reload --port 8000
# open http://localhost:8000  (without DATABASE_URL it uses a local SQLite file in backend/data/)
```

Run the automated tests against a running server:

```bash
python tests/smoke.py http://127.0.0.1:8000 LocalAdmin123 <path to 2025 CSV export> <path to 2026 Excel export>
```

## Upgrading to the version with the csa.mq.edu.au Tracking API

1. Push the update; the database upgrades itself to schema 5 on start (new columns on `vcr_users`, new tables `vcr_interest`, `vcr_interest_counts`, `vcr_courses`). Existing data is kept.
2. In Railway → Variables set `CSA_API_URL=https://csa.mq.edu.au/api/v1` and `CSA_API_TOKEN=<new read-only key>`. Railway restarts the app; the first sync runs about 20 seconds later.
3. Check *Virtual Cyber Range → CSA connection → Recent activity* shows "OK", then look at *Free simulation* and *Register interest*.
