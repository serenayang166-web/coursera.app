"""Virtual Cyber Range Monitoring: people who use the free Foundation (Macronis) simulation and "Register Interest" on csa.mq.edu.au.

Data sources (all idempotent; a person is matched by CSA visitor id, else by email):
  1. Pull (main): every CSA_SYNC_MINUTES the app calls the csa.mq.edu.au Tracking API (base URL CSA_API_URL, Bearer CSA_API_TOKEN):
       GET {base}/admin/visitors?limit=100[&before=<nextBefore>]   Foundation form submissions (paged, newest first)
       GET {base}/admin/course-interest                            Register Interest click counts + submitted details
     Every sync reads everything (the API has no "changed since"), which is fine for tens of thousands of people.
  2. Push (optional, future): csa.mq.edu.au POSTs records to /api/vcr/webhook, signed with CSA_WEBHOOK_SECRET.
  3. CSV import: an export from the CSA back end.
The contract is documented in docs/CSA_INTEGRATION.md. Unknown fields are ignored; missing fields never overwrite stored values.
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
COLS = ("external_id", "email", "first_name", "last_name", "role", "audience", "marketing_opt_in", "source", "medium", "campaign", "referrer", "country",
        "institution", "study_level", "industry_sector", "organisation", "courses_clicked", "privacy_version",
        "registered_at", "saved_at", "sim_started_at", "sim_completed_at", "facilities_secured", "facilities_total", "badge_sent_at", "last_seen_at")
SHORT_WORDS = {"ai", "iam", "grc", "ir", "ml", "iot", "ot", "vcr", "soc", "api", "csa"}


# ================================================================ normalising one record
def snake(k):
    k = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", str(k).strip())
    return re.sub(r"[^a-z0-9]+", "_", k.lower()).strip("_")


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
        return dt.datetime.fromtimestamp(v, dt.timezone.utc).replace(tzinfo=None, microsecond=0).isoformat() + "Z"
    if isinstance(v, dt.datetime):
        t = v
    else:
        s = str(v).strip()
        try:
            t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            t = None
            for f in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
                try:
                    t = dt.datetime.strptime(s, f)
                    break
                except ValueError:
                    continue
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
    if s.startswith(("industry", "professional", "industryprofessional", "practitioner")):
        return "industry_professional"
    if s.startswith(("educator", "teacher", "lecturer", "academic")):
        return "educator"
    return "other"


def email_type(email):
    dom = (email or "").split("@")[-1].lower()
    if dom in PERSONAL:
        return "personal"
    if re.search(r"(\.edu(\.[a-z]{2})?$|\.ac\.[a-z]{2}$|^edu\.|\.school\.|\.k12\.|\.schools\.)", dom):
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


def course_ids(v):
    """coursesClicked: [{courseId, clickedAt}] (Tracking API) or 'a;b' (CSV) -> ordered unique list of ids."""
    out = []
    items = v if isinstance(v, list) else re.split(r"[;,|]", str(v or ""))
    for it in items:
        cid = it.get("courseId") or it.get("course_id") if isinstance(it, dict) else it
        cid = clean_text(cid, 80)
        if cid and cid not in out:
            out.append(cid.strip())
    return out


def flatten(raw):
    """Snake-case keys and lift nested 'profile', 'utm' and 'simulation' objects to the top level."""
    d = {snake(k): v for k, v in raw.items()}
    for nest, prefix in (("profile", ""), ("utm", "utm_"), ("simulation", "simulation_")):
        if isinstance(d.get(nest), dict):
            for k, v in d[nest].items():
                d.setdefault(prefix + snake(k), v)
    return d


def normalise(raw):
    """Map one CSA record (Tracking API visitor, webhook data or CSV row) to our columns. Raises ApiError when unusable."""
    if not isinstance(raw, dict):
        raise ApiError("Each record must be an object.")
    d = flatten(raw)
    email = str(pick(d, "email", "email_address") or "").strip().lower() or None
    ext = pick(d, "id", "visitor_id", "user_id", "csa_user_id", "external_id")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ApiError("Invalid email address: %r." % email[:80])
    if not email and ext in (None, ""):
        raise ApiError("Each record needs an email address or a CSA id.")
    audience = clean_text(pick(d, "audience", "role", "i_am_a", "user_type", "persona"), 60)
    clicked = course_ids(pick(d, "courses_clicked", "courses"))
    rec = {
        "external_id": clean_text(ext, 80), "email": email,
        "first_name": clean_text(pick(d, "first_name", "firstname", "given_name"), 120),
        "last_name": clean_text(pick(d, "last_name", "lastname", "family_name", "surname"), 120),
        "role": norm_role(audience), "audience": audience, "marketing_opt_in": None,
        "source": clean_text(pick(d, "utm_source"), 120), "medium": clean_text(pick(d, "utm_medium"), 120),
        "campaign": clean_text(pick(d, "utm_campaign"), 160), "referrer": clean_text(pick(d, "referrer", "referer", "http_referer"), 500),
        "country": clean_text(pick(d, "country", "country_code"), 60),
        "institution": clean_text(pick(d, "institution", "university", "school"), 200), "study_level": clean_text(pick(d, "study_level"), 80),
        "industry_sector": clean_text(pick(d, "industry_sector", "industry", "sector"), 120), "organisation": clean_text(pick(d, "organisation", "organization", "company", "employer"), 200),
        "courses_clicked": json.dumps(clicked) if clicked else None, "privacy_version": clean_text(pick(d, "privacy_notice_version", "privacy_version"), 40),
        "registered_at": iso_ts(pick(d, "created_at", "registered_at", "signed_up_at", "submitted_at", "date")),
        "saved_at": iso_ts(pick(d, "saved_at", "progress_saved_at")),
        "sim_started_at": iso_ts(pick(d, "simulation_started_at", "started_at")),
        "sim_completed_at": iso_ts(pick(d, "simulation_completed_at", "completed_at")),
        "facilities_secured": pick(d, "facilities_secured", "simulation_facilities_secured"),
        "facilities_total": pick(d, "facilities_total", "simulation_facilities_total"),
        "badge_sent_at": iso_ts(pick(d, "badge_sent_at", "badge_issued_at", "simulation_badge_sent_at")),
        "last_seen_at": iso_ts(pick(d, "last_seen_at", "last_active_at")),
    }
    opt = pick(d, "marketing_consent", "marketing_opt_in", "send_updates", "subscribe", "opt_in")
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
            merged["external_id"] = row["external_id"] or rec["external_id"]  # one person can have several CSA rows
            merged["registered_at"] = min(x for x in (row["registered_at"], rec["registered_at"]) if x) if (row["registered_at"] or rec["registered_at"]) else None
            if row["courses_clicked"] and rec.get("courses_clicked"):
                both = json.loads(row["courses_clicked"]) + [x for x in json.loads(rec["courses_clicked"]) if x not in json.loads(row["courses_clicked"])]
                merged["courses_clicked"] = json.dumps(both)
            if not rec.get("source"):
                keep = row["source"] if row["source"] and row["source"] != "Direct / unknown" else None
                merged["source"] = keep or source_of(merged)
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


def pretty_course(cid):
    return " ".join(w.upper() if w.lower() in SHORT_WORDS else w.capitalize() for w in re.split(r"[-_\s]+", cid) if w) or cid


def ensure_courses(c, ids):
    have = {r["course_id"] for r in c.q("SELECT course_id FROM vcr_courses")}
    for cid in ids:
        if cid and cid not in have:
            c.insert("vcr_courses", {"course_id": cid, "name": pretty_course(cid), "updated_by": "auto", "updated_at": now_iso()})
            have.add(cid)


def upsert_interest(c, payload, via):
    """Tracking API /admin/course-interest: {counts: [{courseId, count}], notifications: [{courseId, email, createdAt, ...}]}."""
    counts = payload.get("counts") if isinstance(payload, dict) else None
    notes = payload.get("notifications") if isinstance(payload, dict) else None
    if not isinstance(counts, list) or not isinstance(notes, list):
        raise ApiError("course-interest answered without 'counts' and 'notifications' lists.")
    now, changed, created, updated = now_iso(), 0, 0, 0
    ids = []
    for it in counts:
        cid = clean_text(it.get("courseId") or it.get("course_id"), 80)
        try:
            n = int(it.get("count") or 0)
        except (TypeError, ValueError):
            continue
        if not cid:
            continue
        ids.append(cid)
        last = c.one("SELECT count FROM vcr_interest_counts WHERE course_id = ? ORDER BY taken_at DESC, id DESC LIMIT 1", (cid,))
        if not last or last["count"] != n:  # keep a point only when the number changes
            c.insert("vcr_interest_counts", {"course_id": cid, "count": n, "taken_at": now})
            changed += 1
    for raw in notes:
        if not isinstance(raw, dict):
            continue
        d = flatten(raw)
        cid, email = clean_text(pick(d, "course_id"), 80), str(pick(d, "email") or "").strip().lower()
        if not cid or "@" not in email:
            continue
        ids.append(cid)
        rec = {"first_name": clean_text(pick(d, "first_name"), 120), "last_name": clean_text(pick(d, "last_name"), 120),
               "audience": clean_text(pick(d, "audience"), 60), "role": norm_role(pick(d, "audience")),
               "institution": clean_text(pick(d, "institution"), 200), "study_level": clean_text(pick(d, "study_level"), 80),
               "industry_sector": clean_text(pick(d, "industry_sector"), 120), "organisation": clean_text(pick(d, "organisation", "organization"), 200),
               "marketing_opt_in": (1 if to_bool(pick(d, "marketing_consent")) else 0) if pick(d, "marketing_consent") is not None else None,
               "privacy_version": clean_text(pick(d, "privacy_notice_version"), 40), "created_at": iso_ts(pick(d, "created_at")) or now}
        row = c.one("SELECT * FROM vcr_interest WHERE course_id = ? AND email = ?", (cid, email))
        if row:
            merged = {k: (v if v is not None else row[k]) for k, v in rec.items()}
            merged["created_at"] = min(row["created_at"] or merged["created_at"], merged["created_at"])
            merged["updated_at"] = now
            c.ex("UPDATE vcr_interest SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in merged), tuple(merged.values()) + (row["id"],))
            updated += 1
        else:
            c.insert("vcr_interest", {**rec, "course_id": cid, "email": email, "first_via": via, "updated_at": now})
            created += 1
    ensure_courses(c, ids)
    return {"interest_received": len(notes), "interest_created": created, "interest_updated": updated, "count_points": changed}


def log_sync(db, kind, status, received=0, created=0, updated=0, error=None, started=None):
    with db.tx() as c:
        c.insert("vcr_sync_log", {"kind": kind, "status": status, "received": received, "created": created, "updated": updated,
                                  "error": (error or "")[:500] or None, "started_at": started or now_iso(), "finished_at": now_iso()})


# ================================================================ 1. pull from the csa.mq.edu.au Tracking API
def pull_config():
    url = (os.environ.get("CSA_API_URL") or "").strip().rstrip("/")
    for tail in ("/admin/visitors", "/admin/course-interest", "/admin"):  # accept the base URL or a full endpoint URL
        if url.endswith(tail):
            url = url[: -len(tail)]
    return {"url": url or None, "token": os.environ.get("CSA_API_TOKEN"),
            "minutes": max(5, int(os.environ.get("CSA_SYNC_MINUTES", "15") or 15))}


def fetch_json(url, token):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer %s" % token, "Accept": "application/json",
                                               "User-Agent": "CyberSkillsAcademy-Monitoring/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        hint = {401: " (the API key was refused: check CSA_API_TOKEN)", 403: " (the key may not have access to this endpoint)",
                404: " (check CSA_API_URL: it should be https://csa.mq.edu.au/api/v1)", 429: " (rate limited)"}.get(e.code, "")
        raise ApiError("HTTP %d from %s%s" % (e.code, url.split("?")[0], hint), 502)


_pull_lock = threading.Lock()


def pull(db, full=False):
    cfg = pull_config()
    if not cfg["url"] or not cfg["token"]:
        raise ApiError("Pulling is not configured: set CSA_API_URL (https://csa.mq.edu.au/api/v1) and CSA_API_TOKEN in Railway.")
    if not _pull_lock.acquire(blocking=False):
        raise ApiError("A sync is already running.", 409)
    started, received, created, updated, interest = now_iso(), 0, 0, 0, {}
    try:
        # Foundation visitors: newest first, 100 per page, follow nextBefore until null
        before, pages = None, 0
        while True:
            q = {"limit": 100}
            if before:
                q["before"] = before
            data = fetch_json("%s/admin/visitors?%s" % (cfg["url"], urllib.parse.urlencode(q)), cfg["token"])
            items = data.get("visitors") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise ApiError("/admin/visitors answered without a 'visitors' list.")
            recs = []
            for it in items:
                try:
                    recs.append(normalise(it))
                except ApiError:
                    continue
            ids = [cid for r in recs for cid in json.loads(r["courses_clicked"] or "[]")]
            with db.tx() as c:
                a, b = upsert_people(c, recs, "api")
                ensure_courses(c, ids)
            received, created, updated = received + len(items), created + a, updated + b
            before, pages = data.get("nextBefore"), pages + 1
            if not before or not items or pages >= 1000:
                break
        # Register Interest
        payload = fetch_json("%s/admin/course-interest" % cfg["url"], cfg["token"])
        with db.tx() as c:
            interest = upsert_interest(c, payload, "api")
            set_setting(c, "vcr_last_pull", now_iso())
        log_sync(db, "pull", "ok", received + interest["interest_received"], created + interest["interest_created"],
                 updated + interest["interest_updated"], started=started)
        return {"received": received, "created": created, "updated": updated, **interest}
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


# ================================================================ 2. webhook (optional push from csa.mq.edu.au)
def signature_ok(secret, ts, body, sig):
    if not secret or not ts or not sig:
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig.replace("sha256=", "").strip().lower())


async def webhook(request: Request):
    """POST /api/vcr/webhook. Headers: X-CSA-Timestamp (unix seconds), X-CSA-Signature: sha256=<hex HMAC of "<ts>.<raw body>">.
    Body: one event {"event": "...", "data": {...}} or {"events": [...]}, or a bare record (Tracking API visitor shape works too)."""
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
        ensure_courses(c, [cid for r in records for cid in json.loads(r["courses_clicked"] or "[]")])
        set_setting(c, "vcr_last_webhook", now_iso())
    log_sync(db, "webhook", "ok" if not bad else "partial", len(items), created, updated, "; ".join(bad[:3]))
    return JSONResponse({"ok": True, "received": len(items), "created": created, "updated": updated, "rejected": len(bad), "errors": bad[:5]},
                        status_code=200 if records or not bad else 422)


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
        ensure_courses(c, [cid for r in recs for cid in json.loads(r["courses_clicked"] or "[]")])
    log_sync(ctx.db, "csv", "ok" if not bad else "partial", len(items), created, updated, "; ".join(bad[:3]))
    return {"dry_run": False, "rows": len(items), "created": created, "updated": updated, "errors": bad[:20]}


# ================================================================ dashboard data
def audience_label(r):
    return ROLES[r["role"]] if r.get("role") in ROLES and r["role"] != "other" else (r.get("audience") or ROLES.get(r.get("role"), ""))


def course_names(c):
    return {r["course_id"]: r["name"] for r in c.q("SELECT course_id, name FROM vcr_courses ORDER BY name")}


STAT_COLS = ["registered_at", "role", "source", "country", "email_type", "opt_in", "started", "completed", "badge", "saved",
             "institution", "study_level", "industry_sector", "organisation", "courses"]


def stats(ctx):
    """Compact rows for the dashboard; the browser groups them by day / week / month in the viewer's time zone."""
    with ctx.db.tx() as c:
        rows = c.q("SELECT registered_at, role, source, country, email_type, marketing_opt_in, sim_started_at, sim_completed_at, badge_sent_at, "
                   "saved_at, institution, study_level, industry_sector, organisation, courses_clicked FROM vcr_users ORDER BY registered_at")
        last_pull, last_hook, names = get_setting(c, "vcr_last_pull"), get_setting(c, "vcr_last_webhook"), course_names(c)
    return {"rows": [[r["registered_at"], r["role"] or "unknown", r["source"] or "Direct / unknown", r["country"] or None, r["email_type"],
                      r["marketing_opt_in"], 1 if r["sim_started_at"] else 0, 1 if r["sim_completed_at"] else 0, 1 if r["badge_sent_at"] else 0,
                      1 if r["saved_at"] else 0, r["institution"], r["study_level"], r["industry_sector"], r["organisation"],
                      json.loads(r["courses_clicked"] or "[]")] for r in rows],
            "columns": STAT_COLS, "roles": ROLES, "email_types": EMAIL_TYPES, "courses": names, "last_pull": last_pull, "last_webhook": last_hook}


def interest(ctx):
    """Register Interest: latest click counts and their history, and everyone who left details."""
    with ctx.db.tx() as c:
        names = course_names(c)
        points = c.q("SELECT course_id, count, taken_at FROM vcr_interest_counts ORDER BY taken_at, id")
        people = c.q("SELECT id, course_id, email, first_name, last_name, audience, role, institution, study_level, industry_sector, organisation, "
                     "marketing_opt_in, created_at FROM vcr_interest ORDER BY created_at DESC")
        last_pull = get_setting(c, "vcr_last_pull")
    latest, previous = {}, {}
    for p in points:
        if p["course_id"] in latest:
            previous[p["course_id"]] = latest[p["course_id"]]
        latest[p["course_id"]] = p
    courses = []
    for cid in sorted(set(latest) | {p["course_id"] for p in people}):
        sub = [p for p in people if p["course_id"] == cid]
        n = latest.get(cid, {}).get("count")
        courses.append({"course_id": cid, "name": names.get(cid, pretty_course(cid)), "clicks": n,
                        "clicks_change": n - previous[cid]["count"] if cid in previous and n is not None else None,
                        "change_since": previous[cid]["taken_at"] if cid in previous else None,
                        "people": len(sub), "opt_in": sum(1 for p in sub if p["marketing_opt_in"] == 1),
                        "latest_signup": sub[0]["created_at"] if sub else None})
    return {"courses": courses, "points": points, "people": people, "names": names, "roles": ROLES, "last_pull": last_pull}


def export_interest(ctx):
    ctx.need_download("vcr")
    d = interest(ctx)
    cid = ctx.query.get("course")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Course", "First name", "Last name", "Email", "Audience", "Institution", "Study level", "Industry sector", "Organisation", "Marketing consent", "Registered (UTC)"])
    for p in d["people"]:
        if cid and p["course_id"] != cid:
            continue
        w.writerow([d["names"].get(p["course_id"], p["course_id"]), p["first_name"], p["last_name"], p["email"], audience_label(p), p["institution"],
                    p["study_level"], p["industry_sector"], p["organisation"], {1: "Yes", 0: "No"}.get(p["marketing_opt_in"], ""), p["created_at"]])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="csa_register_interest_%s.csv"' % dt.date.today().isoformat()})


def rename_course(ctx):
    ctx.need_perm("vcr", "edit")
    cid, name = clean_text(ctx.body.get("course_id"), 80), clean_text(ctx.body.get("name"), 200)
    if not cid or not name:
        raise ApiError("Course id and name are required.")
    with ctx.db.tx() as c:
        c.upsert("vcr_courses", {"course_id": cid, "name": name, "updated_by": ctx.actor, "updated_at": now_iso()}, ["course_id"], ["name", "updated_by", "updated_at"])
    return {"course_id": cid, "name": name}


SORTS = {"registered_at": "registered_at", "name": "LOWER(first_name)", "email": "email", "role": "role", "source": "LOWER(source)", "country": "country",
         "institution": "LOWER(COALESCE(institution, organisation, ''))", "last_seen_at": "last_seen_at"}


def users(ctx):
    q = (ctx.query.get("q") or "").strip().lower()
    where, args = [], []
    if q:
        where.append("(LOWER(email) LIKE ? OR LOWER(COALESCE(first_name, '')) LIKE ? OR LOWER(COALESCE(last_name, '')) LIKE ? "
                     "OR LOWER(COALESCE(institution, '')) LIKE ? OR LOWER(COALESCE(organisation, '')) LIKE ?)")
        args += ["%" + q + "%"] * 5
    role = ctx.query.get("role")
    if role == "unknown":
        where.append("role IS NULL")
    elif role:
        where.append("role = ?")
        args.append(role)
    for f in ("source", "country", "email_type", "institution", "study_level", "industry_sector"):
        if ctx.query.get(f):
            where.append("%s = ?" % f)
            args.append(ctx.query[f])
    if ctx.query.get("course"):
        where.append("courses_clicked LIKE ?")
        args.append('%%"%s"%%' % ctx.query["course"].replace('"', ""))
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
    elif status == "saved":
        where.append("saved_at IS NOT NULL")
    elif status == "not_saved":
        where.append("saved_at IS NULL")
    sql_where = (" WHERE " + " AND ".join(where)) if where else ""
    order = SORTS.get(ctx.query.get("sort"), "registered_at") + (" ASC" if ctx.query.get("dir") == "asc" else " DESC")
    limit = max(1, min(500, int(ctx.query.get("limit") or 100)))
    offset = max(0, int(ctx.query.get("offset") or 0))
    with ctx.db.tx() as c:
        total = c.one("SELECT COUNT(*) AS n FROM vcr_users" + sql_where, tuple(args))["n"]
        rows = c.q("SELECT id, external_id, first_name, last_name, email, role, audience, marketing_opt_in, source, medium, campaign, country, email_type, "
                   "institution, study_level, industry_sector, organisation, courses_clicked, registered_at, saved_at, last_seen_at, "
                   "sim_started_at, sim_completed_at, facilities_secured, facilities_total, badge_sent_at, first_via, last_via "
                   "FROM vcr_users%s ORDER BY %s, id DESC LIMIT %d OFFSET %d" % (sql_where, order, limit, offset), tuple(args))
        names = course_names(c)
    for r in rows:
        r["courses_clicked"] = json.loads(r["courses_clicked"] or "[]")
    return {"total": total, "rows": rows, "offset": offset, "limit": limit, "courses": names}


def export_users(ctx):
    ctx.need_download("vcr")
    ctx.query["limit"], all_rows, off, names = "500", [], 0, {}
    while True:
        ctx.query["offset"] = str(off)
        page = users(ctx)
        all_rows += page["rows"]
        names = page["courses"]
        off += 500
        if off >= page["total"]:
            break
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["First name", "Last name", "Email", "Audience", "Institution", "Study level", "Industry sector", "Organisation", "Courses clicked",
                "Marketing consent", "Email type", "Source", "Country", "Registered (UTC)", "Last seen (UTC)", "Progress saved (UTC)",
                "Simulation completed", "Facilities secured", "Badge sent"])
    for r in all_rows:
        w.writerow([r["first_name"], r["last_name"], r["email"], audience_label(r), r["institution"], r["study_level"],
                    r["industry_sector"], r["organisation"], "; ".join(names.get(x, x) for x in r["courses_clicked"]),
                    {1: "Yes", 0: "No"}.get(r["marketing_opt_in"], ""), EMAIL_TYPES.get(r["email_type"], ""), r["source"], r["country"],
                    r["registered_at"], r["last_seen_at"], r["saved_at"], r["sim_completed_at"],
                    "%s/%s" % (r["facilities_secured"], r["facilities_total"] or 6) if r["facilities_secured"] is not None else "", r["badge_sent_at"]])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="vcr_foundation_users_%s.csv"' % dt.date.today().isoformat()})


def delete_user(ctx):
    """Remove a person (privacy request or test sign-up). The next sync adds them again if csa.mq.edu.au still has them."""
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
        info = {"last_pull": get_setting(c, "vcr_last_pull"), "last_webhook": get_setting(c, "vcr_last_webhook"),
                "users": c.one("SELECT COUNT(*) AS n FROM vcr_users")["n"], "interest": c.one("SELECT COUNT(*) AS n FROM vcr_interest")["n"],
                "courses": [{"course_id": k, "name": v} for k, v in course_names(c).items()]}
    base = str(ctx.request.base_url).rstrip("/")
    if base.startswith("http://") and "localhost" not in base and "127.0.0.1" not in base:
        base = "https://" + base[len("http://"):]
    return {**info, "webhook_url": base + "/api/vcr/webhook", "webhook_configured": bool(os.environ.get("CSA_WEBHOOK_SECRET")),
            "pull_configured": bool(cfg["url"] and cfg["token"]), "pull_url": cfg["url"], "pull_minutes": cfg["minutes"], "log": logs}


def sync_now(ctx):
    ctx.need_perm("vcr", "edit")
    return pull(ctx.db, full=True)


def vapi(fn):
    return api(fn, module="vcr")


routes = [
    Route("/api/vcr/webhook", webhook, methods=["POST"]),
    Route("/api/vcr/stats", vapi(stats), methods=["GET"]),
    Route("/api/vcr/interest", vapi(interest), methods=["GET"]),
    Route("/api/vcr/interest/export.csv", vapi(export_interest), methods=["GET"]),
    Route("/api/vcr/courses", vapi(rename_course), methods=["PUT"]),
    Route("/api/vcr/users", vapi(users), methods=["GET"]),
    Route("/api/vcr/users/{id:int}", vapi(delete_user), methods=["DELETE"]),
    Route("/api/vcr/users/export.csv", vapi(export_users), methods=["GET"]),
    Route("/api/vcr/import", vapi(import_csv), methods=["POST"]),
    Route("/api/vcr/integration", vapi(integration), methods=["GET"]),
    Route("/api/vcr/sync", vapi(sync_now), methods=["POST"]),
]
