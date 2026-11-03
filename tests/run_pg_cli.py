"""TEST-ONLY harness: runs the app against a real PostgreSQL server using the `psql` CLI as the driver.
It exists because the sandbox this project was built in had no Python Postgres driver installed.
In production the app uses psycopg2 (see backend/app/db.py)."""
import json
import os
import subprocess
import sys
from contextlib import contextmanager

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ["CSA_HUB_NO_AUTOSTART"] = "1"
from app import db as dbmod  # noqa: E402
from app import main  # noqa: E402

PG_HOST, PG_PORT, PG_DB = os.environ.get("PG_HOST", "127.0.0.1"), os.environ.get("PG_PORT", "5544"), os.environ.get("PG_DB", "csa")


def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, (bytes, bytearray, memoryview)):
        return "'\\x%s'::bytea" % bytes(v).hex()
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def subst(sql, params):
    parts = sql.split("?")
    assert len(parts) == len(params) + 1, "placeholder mismatch: %s" % sql
    out = parts[0]
    for p, rest in zip(params, parts[1:]):
        out += lit(p) + rest
    return out


def psql(sql):
    r = subprocess.run(["psql", "-X", "-q", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-h", PG_HOST, "-p", PG_PORT,
                        "-U", "postgres", "-d", PG_DB, "-f", "-"], input=sql + ";\n", capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("psql error: %s\nSQL: %s" % (r.stderr.strip(), sql[:400]))
    return r.stdout


class CliConn(dbmod.Conn):
    def q(self, sql, params=()):
        final = subst(sql, tuple(params))
        head = final.lstrip().upper()
        if head.startswith(("SELECT", "WITH")):
            out = psql("SELECT row_to_json(t) FROM (%s) t" % final)
        elif "RETURNING" in head:
            out = psql("WITH x AS (%s) SELECT row_to_json(x) FROM x" % final)
        else:
            psql(final)
            return []
        rows = [json.loads(line) for line in out.splitlines() if line.strip()]
        for r in rows:  # bytea comes back from row_to_json as "\\x<hex>"
            for k, v in r.items():
                if k == "data" and isinstance(v, str) and v.startswith("\\x"):
                    r[k] = bytes.fromhex(v[2:])
        return rows

    def ex(self, sql, params=()):
        final = subst(sql, tuple(params))
        psql(final)
        return 0


class CliDB(dbmod.DB):
    def __init__(self):
        self.kind, self.url = "pg", "cli"

    @contextmanager
    def tx(self):
        yield CliConn("pg", None)


def make_app():
    main.DB = lambda url=None: CliDB()
    return main.create_app()
