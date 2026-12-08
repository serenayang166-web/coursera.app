"""Virtual Cyber Range Monitoring: people who sign up for the free Macronis simulation on csa.mq.edu.au.

Data reaches this app three ways (all idempotent; a person is matched by CSA user id, else by email):
  1. Push (real time): the CSA website POSTs each sign-up / progress event to /api/vcr/webhook, signed with
     HMAC-SHA256 using CSA_WEBHOOK_SECRET.
  2. Pull (safety net): every CSA_SYNC_MINUTES the app calls CSA_API_URL with CSA_API_TOKEN and imports what
     changed since the last successful pull (cursor kept in settings). Also on demand ("Sync now").
  3. CSV import: an export from the CSA back end, for the period before the API exists or for back-filling.
The field contract is documented in docs/CSA_INTEGRATION.md. Unknown fields are ignored; missing fields stay as they were.
"""
import csv
import datetime as dt
import hashlib
import hmac
import io
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .core import ApiError, api, clean_text, now_iso
from .db import get_setting, set_setting

log = logging.getLogger("csa.vcr")
ROLES = {"student": "Student", "industry_professional": "Industry professional", "educator": "Educator", "other": "Other"}
EMAIL_TYPES = {"education": "Education", "government": "Government", "personal": "Personal email", "organisation": "Company / organisation", "unknown": "Unknown"}
PERSONAL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "yahoo.com.au", "icloud.com", "me.com",
            "proton.me", "protonmail.com", "aol.com", "gmx.com", "qq.com", "163.com", "126.com", "bigpond.com", "bigpond.net.au", "optusnet.com.au",
            "zoho.com", "mail.com", "yandex.com", "hotmail.co.uk", "outlook.com.au", "live.com.au"}
COLS = ("external_id", "email", "first_name", "last_name", "role", "marketing_opt_in", "source", "medium", "campaign", "referrer", "country",
        "registered_at", "sim_started_at", "sim_completed_at", "facilities_secured", "facilities_total", "badge_sent_at", "last_seen_at")


# ================================================================ normalising one record
def pick(d, *names):
    for n in names:
        if n in d and d[n] not in (None, ""):
            return d[n]
    return None


def iso_ts(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):  # unix seconds or milliseconds
        v = v / 1000 if v > 1e11 else v
        return dt.datetime.utcfromtimestamp(v).replace(microsecond=0).isoformat() + "Z"
    s = str(v).strip()
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        for f in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                t = dt.datetime.strptime(s, f)
                break
            except ValueError:
                t = None
        if t is None:
            raise ApiError("Unreadable date: %s" % s[:40])
    if t.tzinfo:
        t = t.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return t.replace(microsecond=0).isoformat() + "Z"


def norm_role(v):
    s = re.sub(r"[^a-z]", "", str(v or "").lower())
    if not s:
        return None
    if s.startswith("student"):
        return "student"
    if s.startswith(("industry", "professional", "industryprofessional")):
        return "industry_professional"
    if s.startswith(("educator", "teacher", "lecturer", "academic")):
        return "educator"
    return "other"


def email_type(email):
    dom = email.split("@")[-1].lower()
    if dom in PERSONAL:
        return "personal"
    if re.search(r"(\.edu(\.[a-z]{2})?$|\.ac\.[a-z]{2}$|^edu\.|\.school\.|\.k12\.|\.schools\.)", dom) or dom.endswith(".edu"):
        return "education"
    if re.search(r"\.gov(\.[a-z]{2})?$|\.mil(\.[a-z]{2})?$|\.govt\.[a-z]{2}$", dom):
        return "government"
    return "organisation" if "." in dom else "unknown"


def source_of(rec):
    """Where the person came from: UTM source if given, else the referring site, else 'Direct / unknown'."""
    if rec.get("source"):
        return rec["source"]
    ref = rec.get("referrer")
    if ref:
        host = urllib.parse.urlparse(ref if "//" in ref else "//" + ref).netloc.lower()
        host = re.sub(r"^(www|m|l|lm)\.", "", host)
        if host and not host.endswith("csa.mq.edu.au"):
            return host
    return "Direct / unknown"


def to_bool(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "y", "on", "opted_in", "subscribed")


def normalise(raw):
    """Map one CSA record (webhook data, API item or CSV row) to our columns. Raises ApiError when unusable."""
    if not isinstance(raw, dict):
        raise ApiError("Each record must be an object.")
    d = {re.sub(r"[^a-z0-9]", "_", str(k).strip().lower()).strip("_"): v for k, v in raw.items()}
    utm = d.get("utm") if isinstance(d.get("utm"), dict) else {}
    prog = d.get("simulation") if isinstance(d.get("simulation"), dict) else {}
    email = str(pick(d, "email", "email_address") or "").strip().lower() or None
    ext = pick(d, "id", "user_id", "csa_user_id", "external_id")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ApiError("Invalid email address: %r." % email[:80])
    if not email and ext in (None, ""):
        raise ApiError("Each record needs an email address or a CSA user id.")
    first = clean_text(pick(d, "first_name", "firstname", "given_name"), 120)
    rec = {
        "external_id": clean_text(ext, 80),
        "email": email, "first_name": first, "last_name": clean_text(pick(d, "last_name", "lastname", "family_name", "surname"), 120),
        "role": norm_role(pick(d, "role", "i_am_a", "user_type", "persona")),
        "marketing_opt_in": None, "source": clean_text(pick(d, "utm_source") or utm.get("source"), 120),
        "medium": clean_text(pick(d, "utm_medium") or utm.get("medium"), 120), "campaign": clean_text(pick(d, "utm_campaign") or utm.get("campaign"), 160),
        "referrer": clean_text(pick(d, "referrer", "referer", "http_referer"), 500),
        "country": clean_text(pick(d, "country", "country_code"), 60),
        "registered_at": iso_ts(pick(d, "registered_at", "created_at", "signed_up_at", "submitted_at", "date")),
        "sim_started_at": iso_ts(pick(d, "simulation_started_at", "started_at") or prog.get("started_at")),
        "sim_completed_at": iso_ts(pick(d, "simulation_completed_at", "completed_at") or prog.get("completed_at")),
        "facilities_secured": pick(d, "facilities_secured") if pick(d, "facilities_secured") is not None else prog.get("facilities_secured"),
        "facilities_total": pick(d, "facilities_total") if pick(d, "facilities_total") is not None else prog.get("facilities_total"),
        "badge_sent_at": iso_ts(pick(d, "badge_sent_at", "badge_issued_at") or prog.get("badge_sent_at")),
        "last_seen_at": iso_ts(pick(d, "last_seen_at", "last_active_at", "updated_at")),
    }
    opt = pick(d, "marketing_opt_in", "marketing_consent", "send_updates", "subscribe", "opt_in")
    if opt is not None:
        rec["marketing_opt_in"] = 1 if to_bool(opt) else 0
    for k in ("facilities_secured", "facilities_total"):
        if rec[k] is not None:
            try:
                rec[k] = max(0, min(99, int(float(rec[k]))))
            except (TypeError, ValueError):
                rec[k] = None
    if rec["country"] and len(rec["country"]) == 2:
        rec["country"] = rec["country"].upper()
    return rec


def upsert_people(c, records, via):
    """Insert or update people. Fields that are None in the incoming record keep their stored value."""
    created = updated = 0
    for rec in records:
        row = None
        if rec["external_id"]:
            row = c.one("SELECT * FROM vcr_users WHERE external_id = ?", (rec["external_id"],))
        if not row and rec["email"]:
            row = c.one("SELECT * FROM vcr_users WHERE email = ?", (rec["email"],))
        if not row and not rec["email"]:
            continue  # a progress event for someone we have not seen yet; the next pull brings the full record
        if row:
            merged = {k: (rec[k] if rec.get(k) is not None else row[k]) for k in COLS}
            merged["registered_at"] = min(x for x in (row["registered_at"], rec["registered_at"]) if x) if (row["registered_at"] or rec["registered_at"]) else None
            if not rec.get("source"):
                merged["source"] = row["source"] if row["source"] and row["source"] != "Direct / unknown" else None
                merged["source"] = merged["source"] or source_of(merged)
            merged.update(email_type=email_type(merged["email"]), updated_at=now_iso(), last_via=via)
            sets = ", ".join("%s = ?" % k for k in merged)
            c.ex("UPDATE vcr_users SET %s WHERE id = ?" % sets, tuple(merged.values()) + (row["id"],))
            updated += 1
        else:
            new = {k: rec.get(k) for k in COLS}
            new["registered_at"] = new["registered_at"] or now_iso()
            new["source"] = source_of(new)
            new.update(email_type=email_type(new["email"]), first_via=via, last_via=via, created_at=now_iso(), updated_at=now_iso())
            c.insert("vcr_users", new)
            created += 1
    return created, updated


def log_sync(db, kind, status, received=0, created=0, updated=0, error=None, started=None):
    with db.tx() as c:
        c.insert("vcr_sync_log", {"kind": kind, "status": status, "received": received, "created": created, "updated": updated,
                                  "error": (error or "")[:500] or None, "started_at": started or now_iso(), "finished_at": now_iso()})


# ================================================================ 1. webhook (push from csa.mq.edu.au)
def signature_ok(secret, ts, body, sig):
    if not secret or not ts or not sig:
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig.replace("sha256=", "").strip().lower())


async def webhook(request: Request):
    """POST /api/vcr/webhook. Headers: X-CSA-Timestamp (unix seconds), X-CSA-Signature: sha256=<hex HMAC of "<ts>.<raw body>">.
    Body: one event {"event": "...", "data": {...}} or {"events": [...]}, or a bare record."""
    secret = os.environ.get("CSA_WEBHOOK_SECRET")
    if not secret:
        return JSONResponse({"error": "Webhook is not configured on this server (CSA_WEBHOOK_SECRET)."}, 503)
    body = await request.body()
    if len(body) > 2 * 1024 * 1024:
        return JSONResponse({"error": "Payload too large."}, 413)
    ts = request.headers.get("x-csa-timestamp", "")
    if not signature_ok(secret, ts, body, request.headers.get("x-csa-signature", "")):
        return JSONResponse({"error": "Invalid signature."}, 401)
    try:
        if abs(time.time() - int(ts)) > 300:
            return JSONResponse({"error": "Timestamp outside the 5-minute window."}, 401)
        payload = json.loads(body or b"{}")
    except (ValueError, TypeError):
        return JSONResponse({"error": "Invalid JSON or timestamp."}, 400)
    items = payload.get("events") if isinstance(payload, dict) and isinstance(payload.get("events"), list) else [payload]
    db = request.app.state.db
    records, bad = [], []
    for it in items:
        data = it.get("data") if isinstance(it, dict) and isinstance(it.get("data"), dict) else it
        try:
            records.append(normalise(data))
        except ApiError as e:
            bad.append(e.message)
    with db.tx() as c:
        created, updated = upsert_people(c, records, "webhook")
        set_setting(c, "vcr_last_webhook", now_iso())
    log_sync(db, "webhook", "ok" if not bad else "partial", len(items), created, updated, "; ".join(bad[:3]))
    return JSONResponse({"ok": True, "received": len(items), "created": created, "updated": updated, "rejected": len(bad), "errors": bad[:5]},
                        status_code=200 if records or not bad else 422)


# ================================================================ 2. pull from the CSA API
def pull_config():
    return {"url": os.environ.get("CSA_API_URL"), "token": os.environ.get("CSA_API_TOKEN"),
            "minutes": max(5, int(os.environ.get("CSA_SYNC_MINUTES", "15") or 15))}


def fetch_page(url, token):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer %s" % token, "Accept": "application/json",
                                               "User-Agent": "CyberSkillsAcademy-Monitoring/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")


_pull_lock = threading.Lock()


def pull(db, full=False):
    """GET <CSA_API_URL>?updated_since=<cursor>&limit=500[&cursor=<next>] until next_cursor is null."""
    cfg = pull_config()
    if not cfg["url"] or not cfg["token"]:
        raise ApiError("Pulling is not configured: set CSA_API_URL and CSA_API_TOKEN in Railway.")
    if not _pull_lock.acquire(blocking=False):
        raise ApiError("A sync is already running.", 409)
    started, received, created, updated = now_iso(), 0, 0, 0
    try:
        with db.tx() as c:
            since = None if full else get_setting(c, "vcr_pull_cursor")
        params = {"limit": 500}
        if since:
            params["updated_since"] = since
        newest, page_cursor, pages = since, None, 0
        while True:
            q = dict(params, **({"cursor": page_cursor} if page_cursor else {}))
            sep = "&" if "?" in cfg["url"] else "?"
            data = fetch_page(cfg["url"] + sep + urllib.parse.urlencode(q), cfg["token"])
            items = data.get("data") if isinstance(data, dict) else data
            if not isinstance(items, list):
                raise ApiError("CSA API answered without a 'data' list.")
            recs = []
            for it in items:
                try:
                    recs.append(normalise(it))
                except ApiError:
                    continue
                u = iso_ts(pick(it, "updated_at", "registered_at", "created_at")) if isinstance(it, dict) else None
                if u and (newest is None or u > newest):
                    newest = u
            with db.tx() as c:
                a, b = upsert_people(c, recs, "api")
            received, created, updated = received + len(items), created + a, updated + b
            page_cursor = data.get("next_cursor") if isinstance(data, dict) else None
            pages += 1
            if not page_cursor or pages >= 200:
                break
        with db.tx() as c:
            if newest:
                set_setting(c, "vcr_pull_cursor", newest)
            set_setting(c, "vcr_last_pull", now_iso())
        log_sync(db, "pull", "ok", received, created, updated, started=started)
        return {"received": received, "created": created, "updated": updated}
    except (urllib.error.URLError, OSError, ValueError, ApiError) as e:
        msg = getattr(e, "message", None) or str(e)
        log_sync(db, "pull", "error", received, created, updated, msg, started)
        raise ApiError("Could not sync with csa.mq.edu.au: %s" % msg, 502)
    finally:
        _pull_lock.release()


def scheduler(db, stop):
    """Background thread: pull every CSA_SYNC_MINUTES while CSA_API_URL and CSA_API_TOKEN are set."""
    cfg = pull_config()
    if not cfg["url"] or not cfg["token"]:
        log.info("Virtual Cyber Range: API pull not configured (CSA_API_URL / CSA_API_TOKEN).")
        return
    log.info("Virtual Cyber Range: pulling from %s every %d min.", cfg["url"], cfg["minutes"])
    wait = int(os.environ.get("CSA_SYNC_START_DELAY", "20"))  # first pull shortly after start-up, then every CSA_SYNC_MINUTES
    while not stop.wait(wait):
        wait = cfg["minutes"] * 60
        try:
            pull(db)
        except ApiError as e:
            log.warning("Virtual Cyber Range pull failed: %s", e.message)
        except Exception:  # never let the thread die
            log.exception("Virtual Cyber Range pull crashed")


# ================================================================ 3. CSV import
def import_csv(ctx):
    ctx.need_perm("vcr", "edit")
    f = ctx.files.get("file")
    if not f:
        raise ApiError("Choose a CSV file exported from the CSA back end.")
    name, data = f
    if len(data) > 20 * 1024 * 1024:
        raise ApiError("The file is larger than 20 MB.", 413)
    if name.lower().endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        import openpyxl
        try:
            ws = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        except Exception:
            raise ApiError("Could not open the Excel file.")
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        head = [str(h or "").strip() for h in rows[0]] if rows else []
        items = [dict(zip(head, r)) for r in rows[1:] if r and any(v not in (None, "") for v in r)]
    else:
        text = None
        for enc in ("utf-8-sig", "utf-16", "cp1252"):
            try:
                text = data.decode(enc)
                break
            except UnicodeError:
                continue
        if text is None:
            raise ApiError("Could not read the file encoding.")
        items = [r for r in csv.DictReader(io.StringIO(text)) if any((v or "").strip() for v in r.values() if isinstance(v, str))]
    if not items:
        raise ApiError("The file has no rows.")
    recs, bad = [], []
    for i, it in enumerate(items, start=2):
        try:
            recs.append(normalise(it))
        except ApiError as e:
            bad.append("Row %d: %s" % (i, e.message))
    if not recs:
        raise ApiError("No usable rows. %s" % ("; ".join(bad[:3])))
    dry = str(ctx.body.get("dry_run", "1")) == "1"
    with ctx.db.tx() as c:
        if dry:
            emails = {r["email"] for r in c.q("SELECT email FROM vcr_users")}
            new = sum(1 for r in recs if r["email"] not in emails)
            return {"dry_run": True, "rows": len(items), "usable": len(recs), "new": new, "existing": len(recs) - new, "errors": bad[:20],
                    "sample": [{k: r[k] for k in ("first_name", "last_name", "email", "role", "registered_at")} for r in recs[:8]]}
        created, updated = upsert_people(c, recs, "csv")
    log_sync(ctx.db, "csv", "ok" if not bad else "partial", len(items), created, updated, "; ".join(bad[:3]))
    return {"dry_run": False, "rows": len(items), "created": created, "updated": updated, "errors": bad[:20]}


# ================================================================ dashboard data
def stats(ctx):
    """Compact rows for the dashboard; the browser groups them by day / week / month in the viewer's time zone."""
    with ctx.db.tx() as c:
        rows = c.q("SELECT registered_at, role, source, country, email_type, marketing_opt_in, sim_started_at, sim_completed_at, badge_sent_at "
                   "FROM vcr_users ORDER BY registered_at")
        last_pull, last_hook = get_setting(c, "vcr_last_pull"), get_setting(c, "vcr_last_webhook")
    return {"rows": [[r["registered_at"], r["role"] or "unknown", r["source"] or "Direct / unknown", r["country"] or None, r["email_type"],
                      r["marketing_opt_in"], 1 if r["sim_started_at"] else 0, 1 if r["sim_completed_at"] else 0, 1 if r["badge_sent_at"] else 0] for r in rows],
            "columns": ["registered_at", "role", "source", "country", "email_type", "opt_in", "started", "completed", "badge"],
            "roles": ROLES, "email_types": EMAIL_TYPES, "last_pull": last_pull, "last_webhook": last_hook}


SORTS = {"registered_at": "registered_at", "name": "LOWER(first_name)", "email": "email", "role": "role", "source": "LOWER(source)", "country": "country"}


def users(ctx):
    q = (ctx.query.get("q") or "").strip().lower()
    where, args = [], []
    if q:
        where.append("(LOWER(email) LIKE ? OR LOWER(COALESCE(first_name, '')) LIKE ? OR LOWER(COALESCE(last_name, '')) LIKE ?)")
        args += ["%" + q + "%"] * 3
    for f in ("role", "source", "country", "email_type"):
        v = ctx.query.get(f)
        if v:
            where.append("%s = ?" % f)
            args.append(None if v == "unknown" and f == "role" else v)
            if v == "unknown" and f == "role":
                where[-1] = "role IS NULL"
                args.pop()
    if ctx.query.get("from"):
        where.append("registered_at >= ?")
        args.append(ctx.query["from"])
    if ctx.query.get("to"):
        where.append("registered_at < ?")
        args.append(ctx.query["to"])
    status = ctx.query.get("status")
    if status == "completed":
        where.append("sim_completed_at IS NOT NULL")
    elif status == "not_completed":
        where.append("sim_completed_at IS NULL")
    sql_where = (" WHERE " + " AND ".join(where)) if where else ""
    order = SORTS.get(ctx.query.get("sort"), "registered_at") + (" ASC" if ctx.query.get("dir") == "asc" else " DESC")
    limit = max(1, min(500, int(ctx.query.get("limit") or 100)))
    offset = max(0, int(ctx.query.get("offset") or 0))
    with ctx.db.tx() as c:
        total = c.one("SELECT COUNT(*) AS n FROM vcr_users" + sql_where, tuple(args))["n"]
        rows = c.q("SELECT id, external_id, first_name, last_name, email, role, marketing_opt_in, source, medium, campaign, country, email_type, "
                   "registered_at, sim_started_at, sim_completed_at, facilities_secured, facilities_total, badge_sent_at, first_via, last_via "
                   "FROM vcr_users%s ORDER BY %s, id DESC LIMIT %d OFFSET %d" % (sql_where, order, limit, offset), tuple(args))
    return {"total": total, "rows": rows, "offset": offset, "limit": limit}


def export_users(ctx):
    ctx.need_download("vcr")
    ctx.query["limit"], all_rows, off = "500", [], 0
    while True:
        ctx.query["offset"] = str(off)
        page = users(ctx)
        all_rows += page["rows"]
        off += 500
        if off >= page["total"]:
            break
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["First name", "Last name", "Email", "Role", "Marketing opt-in", "Source", "Medium", "Campaign", "Country", "Email type",
                "Registered (UTC)", "Simulation started", "Simulation completed", "Facilities secured", "Badge sent"])
    for r in all_rows:
        w.writerow([r["first_name"], r["last_name"], r["email"], ROLES.get(r["role"], "Unknown"), {1: "Yes", 0: "No"}.get(r["marketing_opt_in"], ""),
                    r["source"], r["medium"], r["campaign"], r["country"], EMAIL_TYPES.get(r["email_type"], ""), r["registered_at"],
                    r["sim_started_at"], r["sim_completed_at"], "%s/%s" % (r["facilities_secured"] or 0, r["facilities_total"] or 6) if r["facilities_secured"] is not None else "",
                    r["badge_sent_at"]])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="vcr_free_simulation_users_%s.csv"' % dt.date.today().isoformat()})


def delete_user(ctx):
    """Remove a person (for example a privacy request or a test sign-up). A later sync would add them again if CSA still has them."""
    ctx.need_perm("vcr", "edit")
    with ctx.db.tx() as c:
        r = c.one("SELECT email FROM vcr_users WHERE id = ?", (int(ctx.params["id"]),))
        if not r:
            raise ApiError("Person not found.", 404)
        c.ex("DELETE FROM vcr_users WHERE id = ?", (int(ctx.params["id"]),))
    return {"ok": True}


def integration(ctx):
    ctx.need_perm("vcr", "edit")
    cfg = pull_config()
    with ctx.db.tx() as c:
        logs = c.q("SELECT * FROM vcr_sync_log ORDER BY id DESC LIMIT 25")
        info = {"last_pull": get_setting(c, "vcr_last_pull"), "last_webhook": get_setting(c, "vcr_last_webhook"), "cursor": get_setting(c, "vcr_pull_cursor"),
                "users": c.one("SELECT COUNT(*) AS n FROM vcr_users")["n"]}
    base = str(ctx.request.base_url).rstrip("/")
    if base.startswith("http://") and "localhost" not in base and "127.0.0.1" not in base:
        base = "https://" + base[len("http://"):]
    return {**info, "webhook_url": base + "/api/vcr/webhook", "webhook_configured": bool(os.environ.get("CSA_WEBHOOK_SECRET")),
            "pull_configured": bool(cfg["url"] and cfg["token"]), "pull_url": cfg["url"], "pull_minutes": cfg["minutes"], "log": logs}


def sync_now(ctx):
    ctx.need_perm("vcr", "edit")
    return pull(ctx.db, full=str(ctx.body.get("full")) in ("1", "true", "True"))


def vapi(fn):
    return api(fn, module="vcr")


routes = [
    Route("/api/vcr/webhook", webhook, methods=["POST"]),
    Route("/api/vcr/stats", vapi(stats), methods=["GET"]),
    Route("/api/vcr/users", vapi(users), methods=["GET"]),
    Route("/api/vcr/users/{id:int}", vapi(delete_user), methods=["DELETE"]),
    Route("/api/vcr/users/export.csv", vapi(export_users), methods=["GET"]),
    Route("/api/vcr/import", vapi(import_csv), methods=["POST"]),
    Route("/api/vcr/integration", vapi(integration), methods=["GET"]),
    Route("/api/vcr/sync", vapi(sync_now), methods=["POST"]),
]
