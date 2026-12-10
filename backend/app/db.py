"""Tiny database layer: SQLite for local dev, PostgreSQL (Railway) in production.

All SQL in the app is written with `?` placeholders and portable syntax.
Dates are stored as ISO text (YYYY-MM-DD) so both engines behave the same.
"""
import os
import re
import sqlite3
import threading
from contextlib import contextmanager

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)",
    """CREATE TABLE IF NOT EXISTS staff (
        id {PK}, username TEXT UNIQUE NOT NULL, email TEXT, name TEXT NOT NULL,
        title TEXT, department TEXT, role TEXT NOT NULL DEFAULT 'member',
        status TEXT NOT NULL DEFAULT 'active',
        weekly_capacity_hrs {REAL} NOT NULL DEFAULT 37.5, hourly_rate {REAL} DEFAULT 0,
        skills TEXT, password_hash TEXT, must_change_password INTEGER NOT NULL DEFAULT 0,
        last_login TEXT, created_at TEXT, permissions TEXT, session_epoch INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS audit_log (
        id {PK}, actor TEXT, action TEXT NOT NULL, target TEXT, detail TEXT, ip TEXT, created_at TEXT)""",
    # ---------------- Coursera monitoring ----------------
    # Courses: weekly (non-cumulative) rows exactly as exported by Coursera; cumulative totals are derived.
    """CREATE TABLE IF NOT EXISTS cs_courses (
        id {PK}, course_id TEXT UNIQUE NOT NULL, name TEXT NOT NULL, slug TEXT, domain TEXT, subdomain TEXT,
        launch_date TEXT, is_tracked INTEGER NOT NULL DEFAULT 1, notes TEXT, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS cs_weekly (
        id {PK}, course_pk INTEGER NOT NULL REFERENCES cs_courses(id) ON DELETE CASCADE,
        week_start TEXT NOT NULL, visitors INTEGER NOT NULL DEFAULT 0, enrollments INTEGER NOT NULL DEFAULT 0,
        starters INTEGER NOT NULL DEFAULT 0, completions INTEGER NOT NULL DEFAULT 0, rating {REAL},
        domain_conversion {REAL}, domain_starter {REAL}, domain_completion {REAL}, source TEXT,
        UNIQUE (course_pk, week_start))""",
    "CREATE INDEX IF NOT EXISTS ix_cs_weekly_week ON cs_weekly (week_start)",
    # Specialisations: cumulative snapshots captured from PDF reports (or entered by hand).
    """CREATE TABLE IF NOT EXISTS cs_specs (
        id {PK}, spec_id TEXT, name TEXT UNIQUE NOT NULL, notes TEXT, is_demo INTEGER NOT NULL DEFAULT 0, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS cs_spec_snapshots (
        id {PK}, spec_pk INTEGER NOT NULL REFERENCES cs_specs(id) ON DELETE CASCADE, snapshot_date TEXT NOT NULL,
        visitors INTEGER, enrollments INTEGER, starters INTEGER, completions INTEGER, source TEXT,
        created_by TEXT, created_at TEXT, UNIQUE (spec_pk, snapshot_date))""",
    """CREATE TABLE IF NOT EXISTS cs_pdf_uploads (
        id {PK}, filename TEXT, method TEXT, status TEXT, extracted TEXT, text_preview TEXT,
        rows_saved INTEGER, created_by TEXT, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS cs_insights (
        id {PK}, kind TEXT NOT NULL, data_version TEXT NOT NULL, method TEXT, content TEXT, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS cs_reports (
        id {PK}, course_date TEXT NOT NULL, prev_date TEXT NOT NULL, spec_date TEXT, spec_prev_date TEXT,
        docx_file_id INTEGER, pdf_file_id INTEGER, totals TEXT, created_by TEXT, created_at TEXT)""",
    # Generated executive report files (Word + PDF). cs_reports.docx_file_id / pdf_file_id point here.
    """CREATE TABLE IF NOT EXISTS cs_report_files (
        id {PK}, name TEXT UNIQUE NOT NULL, ext TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
        data {BLOB} NOT NULL, created_by TEXT, created_at TEXT, updated_at TEXT)""",
    # ---------------- ProLearn Monitoring (Moodle participants + completion exports) ----------------
    """CREATE TABLE IF NOT EXISTS pl_courses (
        id {PK}, name TEXT UNIQUE NOT NULL, short_name TEXT, moodle_id TEXT, description TEXT, launch_date TEXT,
        created_by TEXT, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS pl_snapshots (
        id {PK}, course_pk INTEGER NOT NULL REFERENCES pl_courses(id) ON DELETE CASCADE, snapshot_date TEXT NOT NULL,
        participants_file TEXT, completion_file TEXT, has_roles INTEGER NOT NULL DEFAULT 0, has_access INTEGER NOT NULL DEFAULT 0,
        modules TEXT, created_by TEXT, created_at TEXT, UNIQUE (course_pk, snapshot_date))""",
    """CREATE TABLE IF NOT EXISTS pl_snapshot_people (
        id {PK}, snapshot_pk INTEGER NOT NULL REFERENCES pl_snapshots(id) ON DELETE CASCADE, email TEXT NOT NULL,
        moodle_user_id TEXT, first_name TEXT, last_name TEXT, full_name TEXT, roles TEXT, group_names TEXT, last_access TEXT,
        in_participants INTEGER NOT NULL DEFAULT 0, in_completion INTEGER NOT NULL DEFAULT 0, modules_done INTEGER NOT NULL DEFAULT 0,
        modules_total INTEGER NOT NULL DEFAULT 0, module_status TEXT, course_complete INTEGER NOT NULL DEFAULT 0,
        completed_at TEXT, last_activity_at TEXT, UNIQUE (snapshot_pk, email))""",
    "CREATE INDEX IF NOT EXISTS ix_pl_people_snapshot ON pl_snapshot_people (snapshot_pk)",
    """CREATE TABLE IF NOT EXISTS pl_person_roles (
        id {PK}, email TEXT UNIQUE NOT NULL, role TEXT NOT NULL, note TEXT, updated_by TEXT, updated_at TEXT)""",
    # ---------------- Virtual Cyber Range Monitoring (free simulation sign-ups from csa.mq.edu.au) ----------------
    """CREATE TABLE IF NOT EXISTS vcr_users (
        id {PK}, external_id TEXT UNIQUE, email TEXT UNIQUE NOT NULL, first_name TEXT, last_name TEXT, role TEXT,
        marketing_opt_in INTEGER, source TEXT, medium TEXT, campaign TEXT, referrer TEXT, country TEXT, email_type TEXT,
        registered_at TEXT NOT NULL, sim_started_at TEXT, sim_completed_at TEXT, facilities_secured INTEGER, facilities_total INTEGER,
        badge_sent_at TEXT, last_seen_at TEXT, first_via TEXT, last_via TEXT, created_at TEXT, updated_at TEXT,
        audience TEXT, institution TEXT, study_level TEXT, industry_sector TEXT, organisation TEXT, courses_clicked TEXT,
        saved_at TEXT, privacy_version TEXT)""",
    # "Register Interest" on csa.mq.edu.au: people who left details per course, and click counts per course over time
    """CREATE TABLE IF NOT EXISTS vcr_interest (
        id {PK}, course_id TEXT NOT NULL, email TEXT NOT NULL, first_name TEXT, last_name TEXT, audience TEXT, role TEXT,
        institution TEXT, study_level TEXT, industry_sector TEXT, organisation TEXT, marketing_opt_in INTEGER, privacy_version TEXT,
        created_at TEXT, first_via TEXT, updated_at TEXT, UNIQUE (course_id, email))""",
    """CREATE TABLE IF NOT EXISTS vcr_interest_counts (
        id {PK}, course_id TEXT NOT NULL, count INTEGER NOT NULL, taken_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_vcr_interest_counts ON vcr_interest_counts (course_id, taken_at)",
    """CREATE TABLE IF NOT EXISTS vcr_courses (
        id {PK}, course_id TEXT UNIQUE NOT NULL, name TEXT NOT NULL, updated_by TEXT, updated_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS ix_vcr_users_registered ON vcr_users (registered_at)",
    """CREATE TABLE IF NOT EXISTS vcr_sync_log (
        id {PK}, kind TEXT NOT NULL, status TEXT NOT NULL, received INTEGER, created INTEGER, updated INTEGER, error TEXT,
        started_at TEXT, finished_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS cs_import_log (
        id {PK}, filename TEXT, rows_total INTEGER, rows_imported INTEGER, rows_skipped INTEGER,
        courses_added INTEGER, weeks_min TEXT, weeks_max TEXT, created_by TEXT, created_at TEXT,
        notes TEXT)""",
]


# Ordered, append-only list of schema changes for databases created by an earlier version.
# Each entry: (version, [sql, ...]). Never edit or reorder an entry once released; add a new one.
# SCHEMA above must always describe the latest shape (new installs skip straight to it).
# Example: (4, ["ALTER TABLE cs_courses ADD COLUMN owner TEXT"])
# Version 3 (Project Board and Knowledge Base removed): new cs_report_files table (created by SCHEMA). Reports generated
# earlier are copied out of the old Knowledge Base tables by report.move_legacy_reports(); the old pm_* / kb_* tables
# are left untouched and unused (drop them by hand if you no longer need their data).
MIGRATIONS = [
    (2, ["ALTER TABLE staff ADD COLUMN permissions TEXT",
         "ALTER TABLE staff ADD COLUMN session_epoch INTEGER NOT NULL DEFAULT 0"]),
    (3, []),
    (4, []),  # ProLearn Monitoring (pl_*) and Virtual Cyber Range Monitoring (vcr_*): new tables, created by SCHEMA
    # csa.mq.edu.au Tracking API fields; vcr_interest / vcr_interest_counts / vcr_courses are created by SCHEMA
    (5, ["ALTER TABLE vcr_users ADD COLUMN audience TEXT", "ALTER TABLE vcr_users ADD COLUMN institution TEXT",
         "ALTER TABLE vcr_users ADD COLUMN study_level TEXT", "ALTER TABLE vcr_users ADD COLUMN industry_sector TEXT",
         "ALTER TABLE vcr_users ADD COLUMN organisation TEXT", "ALTER TABLE vcr_users ADD COLUMN courses_clicked TEXT",
         "ALTER TABLE vcr_users ADD COLUMN saved_at TEXT", "ALTER TABLE vcr_users ADD COLUMN privacy_version TEXT"]),
]
SCHEMA_VERSION = max([v for v, _ in MIGRATIONS], default=1)


class Conn:
    """One transaction. Same API for both engines."""

    def __init__(self, kind, raw):
        self.kind, self.raw = kind, raw

    def _sql(self, sql):
        return sql.replace("?", "%s") if self.kind == "pg" else sql

    def _cursor(self):
        return self.raw.cursor()

    def q(self, sql, params=()):
        cur = self._cursor()
        cur.execute(self._sql(sql), tuple(params))
        if cur.description is None:
            return []
        cols = [c[0] for c in cur.description]
        return [{k: (bytes(v) if isinstance(v, memoryview) else v) for k, v in zip(cols, r)} for r in cur.fetchall()]

    def one(self, sql, params=()):
        rows = self.q(sql, params)
        return rows[0] if rows else None

    def ex(self, sql, params=()):
        cur = self._cursor()
        cur.execute(self._sql(sql), tuple(params))
        return cur.rowcount

    def insert(self, table, data):
        cols = list(data.keys())
        sql = "INSERT INTO %s (%s) VALUES (%s) RETURNING id" % (
            table, ", ".join(cols), ", ".join("?" for _ in cols))
        return self.q(sql, [data[c] for c in cols])[0]["id"]

    def insert_many(self, table, rows, chunk=400):
        if not rows:
            return
        cols = list(rows[0].keys())
        one = "(" + ", ".join("?" for _ in cols) + ")"
        for i in range(0, len(rows), chunk):
            part = rows[i:i + chunk]
            sql = "INSERT INTO %s (%s) VALUES %s" % (table, ", ".join(cols), ", ".join([one] * len(part)))
            self.ex(sql, [r[c] for r in part for c in cols])

    def upsert_many(self, table, rows, keys, update_cols, chunk=300):
        if not rows:
            return
        cols = list(rows[0].keys())
        one = "(" + ", ".join("?" for _ in cols) + ")"
        sets = ", ".join("%s = excluded.%s" % (c, c) for c in update_cols)
        for i in range(0, len(rows), chunk):
            part = rows[i:i + chunk]
            sql = "INSERT INTO %s (%s) VALUES %s ON CONFLICT (%s) DO UPDATE SET %s" % (
                table, ", ".join(cols), ", ".join([one] * len(part)), ", ".join(keys), sets)
            self.ex(sql, [r[c] for r in part for c in cols])

    def upsert(self, table, data, keys, update_cols):
        cols = list(data.keys())
        sets = ", ".join("%s = excluded.%s" % (c, c) for c in update_cols)
        sql = "INSERT INTO %s (%s) VALUES (%s) ON CONFLICT (%s) DO UPDATE SET %s" % (
            table, ", ".join(cols), ", ".join("?" for _ in cols), ", ".join(keys), sets)
        self.ex(sql, [data[c] for c in cols])


class DB:
    def __init__(self, url=None):
        url = url or os.environ.get("DATABASE_URL") or "sqlite:///./data/csa_hub.db"
        self.url = url
        if url.startswith(("postgres://", "postgresql://")):
            from psycopg2.pool import ThreadedConnectionPool  # imported lazily: only needed on Postgres
            self.kind = "pg"
            self.pool = ThreadedConnectionPool(1, int(os.environ.get("DB_POOL_MAX", "10")), dsn=url)
        else:
            self.kind = "sqlite"
            path = re.sub(r"^sqlite:///", "", url)
            if path != ":memory:":
                os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            self.raw = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            self.raw.execute("PRAGMA foreign_keys = ON")
            if path != ":memory:":
                self.raw.execute("PRAGMA journal_mode = WAL")
            self.lock = threading.RLock()

    @contextmanager
    def tx(self):
        if self.kind == "pg":
            raw = self.pool.getconn()
            try:
                yield Conn("pg", raw)
                raw.commit()
            except Exception:
                raw.rollback()
                raise
            finally:
                self.pool.putconn(raw)
        else:
            with self.lock:
                self.raw.execute("BEGIN")
                try:
                    yield Conn("sqlite", self.raw)
                    self.raw.execute("COMMIT")
                except Exception:
                    self.raw.execute("ROLLBACK")
                    raise

    # Convenience one-shot helpers
    def q(self, sql, params=()):
        with self.tx() as c:
            return c.q(sql, params)

    def one(self, sql, params=()):
        with self.tx() as c:
            return c.one(sql, params)

    def table_exists(self, c, name):
        sql = ("SELECT 1 AS x FROM information_schema.tables WHERE table_name = ?" if self.kind == "pg"
               else "SELECT 1 AS x FROM sqlite_master WHERE type = 'table' AND name = ?")
        return bool(c.one(sql, (name,)))

    def column_exists(self, c, table, column):
        if self.kind == "pg":
            return bool(c.one("SELECT 1 AS x FROM information_schema.columns WHERE table_name = ? AND column_name = ?", (table, column)))
        return any(r["name"] == column for r in c.q("PRAGMA table_info(%s)" % table))

    def init_schema(self):
        pk = "SERIAL PRIMARY KEY" if self.kind == "pg" else "INTEGER PRIMARY KEY AUTOINCREMENT"
        real = "DOUBLE PRECISION" if self.kind == "pg" else "REAL"
        blob = "BYTEA" if self.kind == "pg" else "BLOB"
        sub = lambda stmt: stmt.replace("{PK}", pk).replace("{REAL}", real).replace("{BLOB}", blob)
        with self.tx() as c:
            fresh = not c.one("SELECT 1 AS x FROM %s WHERE %s" % (
                ("information_schema.tables", "table_name = 'staff'") if self.kind == "pg" else ("sqlite_master", "type = 'table' AND name = 'staff'")))
            for stmt in SCHEMA:
                c.ex(sub(stmt))
            row = c.one("SELECT v FROM settings WHERE k = 'schema_version'")
            current = SCHEMA_VERSION if fresh else int(row["v"]) if row else 1
            for version, stmts in MIGRATIONS:
                if version > current:
                    for stmt in stmts:
                        m = re.match(r"\s*ALTER TABLE (\w+) ADD COLUMN (\w+)", stmt, re.I)
                        if m and self.column_exists(c, m.group(1), m.group(2)):
                            continue  # table was created by SCHEMA in this same start-up, already in its latest shape
                        c.ex(sub(stmt))
                    current = version
            set_setting(c, "schema_version", str(max(current, SCHEMA_VERSION if fresh else current)))


def get_setting(c, key, default=None):
    row = c.one("SELECT v FROM settings WHERE k = ?", (key,))
    return row["v"] if row else default


def set_setting(c, key, value):
    c.upsert("settings", {"k": key, "v": value}, ["k"], ["v"])
