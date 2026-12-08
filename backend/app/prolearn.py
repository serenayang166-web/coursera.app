"""ProLearn Monitoring: enrolments and module completion for the ProLearn (Moodle) practical-extension courses.

Each upload ("snapshot") for one course combines two Moodle exports taken on the same day:
  * the participants list   (First name, Last name, Email address, [Roles], [Groups], [Last access to course])
  * the completion report   (ID, Name, Email address, <module>, <module> - Completion date, ..., Course complete)

Who counts as a student (decided when reading, so a role change applies to every snapshot):
  1. a role set by an editor in People & roles (student / staff / exclude) wins;
  2. otherwise the participants file's Roles column, when it has one ("Student" => student, anything else => staff);
  3. otherwise: Moodle's completion report lists only learners, so a participant who is also in the completion
     report is a student, and a participant who is not (teachers, managers, non-editing teachers) is staff.
Enrolled = students in the participants list. Completion status comes from the completion report.
Only raw facts are stored (pl_snapshot_people); every count is calculated on request.
"""
import csv
import datetime as dt
import html
import io
import json
import re

from starlette.responses import Response
from starlette.routing import Route

from .core import ApiError, api, clean_text, now_iso, parse_date, today

ROLES = ("student", "staff", "exclude")
ROLE_LABEL = {"student": "Student", "staff": "Staff / manager", "exclude": "Excluded (test account)"}
STATUS_LABEL = {"completed": "Completed", "in_progress": "In progress", "not_started": "Not started", "unknown": "No completion data"}
MAX_FILE = 15 * 1024 * 1024


# ================================================================ file reading
def norm(h):
    return re.sub(r"[^a-z0-9]", "", html.unescape(str(h or "")).lower())


def read_rows(filename, data):
    """Return (headers, rows as lists) from an Excel workbook or a CSV file. Headers keep their original text."""
    if not data:
        raise ApiError("%s is empty." % filename)
    if len(data) > MAX_FILE:
        raise ApiError("%s is larger than 15 MB." % filename, 413)
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise ApiError("Could not open %s as an Excel workbook." % filename)
        rows = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    else:
        text = None
        for enc in ("utf-8-sig", "utf-16", "cp1252"):
            try:
                text = data.decode(enc)
                break
            except UnicodeError:
                continue
        if text is None:
            raise ApiError("Could not read the text encoding of %s." % filename)
        try:
            dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(io.StringIO(text), dialect))
    rows = [r for r in rows if r and any(v is not None and str(v).strip() for v in r)]
    if not rows:
        raise ApiError("%s has no rows." % filename)
    headers = [html.unescape(str(v)).strip() if v is not None else "" for v in rows[0]]
    return headers, rows[1:]


def cell(row, i):
    if i is None or i >= len(row) or row[i] is None:
        return ""
    v = row[i]
    if isinstance(v, (dt.datetime, dt.date)):
        return v
    return html.unescape(str(v)).strip()


DATE_FORMATS = ("%A, %d %B %Y, %I:%M %p", "%d %B %Y, %I:%M %p", "%A, %d %B %Y, %H:%M", "%d %B %Y, %H:%M", "%A, %d %B %Y",
                "%d %B %Y", "%d/%m/%Y, %H:%M", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
                "%d %b %Y, %I:%M %p", "%d %b %Y")


def to_datetime(v):
    """Moodle writes dates like 'Monday, 8 December 2026, 3:52 PM'. Returns an ISO string or None."""
    if v in (None, ""):
        return None
    if isinstance(v, dt.datetime):
        return v.replace(microsecond=0).isoformat()
    if isinstance(v, dt.date):
        return dt.datetime(v.year, v.month, v.day).isoformat()
    s = re.sub(r"\s+", " ", str(v)).strip()
    s = re.sub(r"(?i)\b(am|pm)\b", lambda m: m.group(1).upper(), s)
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "")).replace(microsecond=0).isoformat()
    except ValueError:
        pass
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, f).isoformat()
        except ValueError:
            continue
    return None


def is_done(v):
    s = str(v or "").strip().lower()
    if not s or s.startswith("not") or "fail" in s:
        return False
    return s.startswith(("completed", "complete", "yes", "y", "1", "done", "pass")) or s in ("✓", "✔")


def find(headers, *names):
    keys = [norm(h) for h in headers]
    for n in names:
        if n in keys:
            return keys.index(n)
    return None


def parse_participants(filename, data):
    headers, rows = read_rows(filename, data)
    i_email = find(headers, "emailaddress", "email")
    if i_email is None:
        raise ApiError("%s has no 'Email address' column. Export the participants list from the Moodle course (Participants > Download)." % filename)
    i_first, i_last = find(headers, "firstname"), find(headers, "lastname")
    i_full = find(headers, "fullname", "name")
    i_roles, i_groups = find(headers, "roles", "role"), find(headers, "groups", "group")
    i_access = find(headers, "lastaccesstocourse", "lastaccess", "lastaccessed")
    out, skipped = {}, 0
    for r in rows:
        email = str(cell(r, i_email)).lower()
        if "@" not in email:
            skipped += 1
            continue
        first, last = cell(r, i_first), cell(r, i_last)
        full = " ".join(x for x in (first, last) if x) or cell(r, i_full) or email
        access = cell(r, i_access)
        out[email] = {"email": email, "first_name": first or None, "last_name": last or None, "full_name": full,
                      "roles": cell(r, i_roles) or None, "group_names": cell(r, i_groups) or None,
                      "last_access": (to_datetime(access) or str(access)) if access != "" else None}
    if not out:
        raise ApiError("%s has no rows with an email address." % filename)
    return {"people": out, "has_roles": i_roles is not None, "has_access": i_access is not None, "skipped": skipped,
            "moodle_id": (re.search(r"courseid_(\d+)", filename or "") or [None, None])[1]}


def parse_completion(filename, data):
    headers, rows = read_rows(filename, data)
    i_email = find(headers, "emailaddress", "email")
    if i_email is None:
        raise ApiError("%s has no 'Email address' column. Export the course completion report from Moodle as CSV or Excel." % filename)
    i_id, i_name = find(headers, "id", "userid"), find(headers, "name", "fullname")
    i_course = find(headers, "coursecomplete", "coursecompletion", "completed")
    known = {i for i in (i_email, i_id, i_name, i_course) if i is not None}
    modules = []
    for i, h in enumerate(headers):
        if i in known or not h or norm(h).endswith("completiondate") or norm(h) in ("firstname", "lastname", "idnumber"):
            continue
        date_i = next((j for j, x in enumerate(headers) if norm(x) == norm(h) + "completiondate"), None)
        modules.append({"name": h, "i": i, "date_i": date_i})
    if not modules:
        raise ApiError("%s has no module columns. Check that it is the Moodle completion report for the course." % filename)
    out, skipped = {}, 0
    for r in rows:
        email = str(cell(r, i_email)).lower()
        if "@" not in email:
            skipped += 1
            continue
        status = []
        for m in modules:
            done = is_done(cell(r, m["i"]))
            status.append({"done": done, "date": to_datetime(cell(r, m["date_i"])) if done and m["date_i"] is not None else None})
        dates = [s["date"] for s in status if s["date"]]
        course_raw = cell(r, i_course)
        n_done = sum(1 for s in status if s["done"])
        course_done = is_done(course_raw) or bool(to_datetime(course_raw)) or n_done == len(modules)
        completed_at = to_datetime(course_raw) or (max(dates) if course_done and dates else None)
        out[email] = {"email": email, "moodle_user_id": str(cell(r, i_id)) or None, "full_name": cell(r, i_name) or email,
                      "modules_done": n_done, "modules_total": len(modules), "module_status": status,
                      "course_complete": course_done, "completed_at": completed_at, "last_activity_at": max(dates) if dates else None}
    m = re.search(r"completion-(.+?)-(\d{8})_?\d{0,4}", filename or "")
    return {"people": out, "modules": [m_["name"] for m_ in modules], "skipped": skipped,
            "short_name": m.group(1) if m else None, "file_date": dt.datetime.strptime(m.group(2), "%Y%m%d").date().isoformat() if m else None}


# ================================================================ classification and statistics
def role_overrides(c):
    return {r["email"]: r["role"] for r in c.q("SELECT email, role FROM pl_person_roles")}


def classify(p, has_roles, overrides):
    """Return (role, reason) for one person row of a snapshot."""
    o = overrides.get(p["email"])
    if o:
        return o, "Set in People & roles"
    if p["in_participants"] and has_roles and p.get("roles"):
        return ("student", "Role in participants file") if "student" in p["roles"].lower() else ("staff", "Role in participants file: %s" % p["roles"])
    if p["in_participants"] and p["in_completion"]:
        return "student", "In the completion report"
    if p["in_participants"]:
        return ("staff", "Not in the completion report (teacher or manager)") if not has_roles else ("staff", "No student role")
    return "student", "Only in the completion report"


def status_of(p):
    if not p["in_completion"]:
        return "unknown"
    if p["course_complete"]:
        return "completed"
    return "in_progress" if p["modules_done"] else "not_started"


def people_of(c, snap, overrides):
    rows = c.q("SELECT * FROM pl_snapshot_people WHERE snapshot_pk = ? ORDER BY LOWER(full_name)", (snap["id"],))
    out = []
    for p in rows:
        p = dict(p)
        p["in_participants"], p["in_completion"], p["course_complete"] = bool(p["in_participants"]), bool(p["in_completion"]), bool(p["course_complete"])
        p["module_status"] = json.loads(p["module_status"] or "[]")
        p["role"], p["role_reason"] = classify(p, bool(snap["has_roles"]), overrides)
        p["status"] = status_of(p)
        out.append(p)
    return out


def summarise(people):
    enrolled = [p for p in people if p["role"] == "student" and p["in_participants"]]
    by = {k: [p for p in enrolled if p["status"] == k] for k in STATUS_LABEL}
    n = len(enrolled)
    return {"enrolled": n, "completed": len(by["completed"]), "in_progress": len(by["in_progress"]),
            "not_started": len(by["not_started"]), "unknown": len(by["unknown"]),
            "completion_rate": round(100.0 * len(by["completed"]) / n, 1) if n else None,
            "staff": sum(1 for p in people if p["role"] == "staff" and p["in_participants"]),
            "excluded": sum(1 for p in people if p["role"] == "exclude"),
            "completion_only": sum(1 for p in people if not p["in_participants"] and p["role"] == "student")}


def snapshot_rows(c, course_pk):
    return c.q("SELECT * FROM pl_snapshots WHERE course_pk = ? ORDER BY snapshot_date", (course_pk,))


def course_series(c, course, overrides):
    """Per-snapshot summaries for one course, oldest first, with change since the previous upload."""
    out, prev_emails, prev = [], None, None
    for s in snapshot_rows(c, course["id"]):
        people = people_of(c, s, overrides)
        sm = summarise(people)
        emails = {p["email"] for p in people if p["role"] == "student" and p["in_participants"]}
        sm.update(id=s["id"], date=s["snapshot_date"], modules=json.loads(s["modules"] or "[]"),
                  delta=sm["enrolled"] - prev["enrolled"] if prev else None,
                  new=len(emails - prev_emails) if prev_emails is not None else None,
                  left=len(prev_emails - emails) if prev_emails is not None else None)
        out.append(sm)
        prev, prev_emails = sm, emails
    return out


def course_out(c, r, overrides):
    series = course_series(c, r, overrides)
    return {"id": r["id"], "name": r["name"], "short_name": r["short_name"], "moodle_id": r["moodle_id"], "description": r["description"],
            "launch_date": r["launch_date"], "created_at": r["created_at"], "uploads": len(series), "series": series,
            "latest": series[-1] if series else None, "previous": series[-2] if len(series) > 1 else None}


# ================================================================ endpoints: overview and courses
def overview(ctx):
    with ctx.db.tx() as c:
        ov = role_overrides(c)
        courses = [course_out(c, r, ov) for r in c.q("SELECT * FROM pl_courses ORDER BY LOWER(name)")]
        unique, unique_done = set(), set()
        for r in courses:
            if r["latest"]:
                s = c.one("SELECT * FROM pl_snapshots WHERE id = ?", (r["latest"]["id"],))
                for p in people_of(c, s, ov):
                    if p["role"] == "student" and p["in_participants"]:
                        unique.add(p["email"])
    dates = sorted({s["date"] for r in courses for s in r["series"]})
    for r in courses:  # enrolled at each date, carrying the latest upload forward (None before the first upload)
        by_date, cur, line = {s["date"]: s["enrolled"] for s in r["series"]}, None, []
        for d in dates:
            cur = by_date.get(d, cur)
            line.append(cur)
        r["line"] = line
    live = [r for r in courses if r["latest"]]
    tot = lambda k: sum(r["latest"][k] for r in live)
    deltas = [r["latest"]["delta"] for r in live if r["latest"]["delta"] is not None]
    enrolled = tot("enrolled")
    return {"dates": dates, "courses": courses, "totals": {
        "courses": len(courses), "courses_with_data": len(live), "enrolled": enrolled, "unique_students": len(unique),
        "completed": tot("completed"), "in_progress": tot("in_progress"), "not_started": tot("not_started"),
        "completion_rate": round(100.0 * tot("completed") / enrolled, 1) if enrolled else None,
        "delta": sum(deltas) if deltas else None, "last_upload": max((r["latest"]["date"] for r in live), default=None)}}


def clean_course(b):
    name = clean_text(b.get("name"), 200)
    if not name:
        raise ApiError("Course name is required.")
    mid = clean_text(b.get("moodle_id"), 40)
    if mid and not re.fullmatch(r"\d+", mid):
        raise ApiError("Moodle course ID must be a number (the id=... in the course URL).")
    short = clean_text(b.get("short_name"), 120)
    if short and not re.fullmatch(r"[A-Za-z0-9_.\-]+", short):
        raise ApiError("Short name may only contain letters, numbers, dot, dash and underscore.")
    launch = parse_date(b.get("launch_date"))
    return {"name": name, "moodle_id": mid, "short_name": short, "description": clean_text(b.get("description"), 2000),
            "launch_date": launch.isoformat() if launch else None}


def create_course(ctx):
    ctx.need_perm("prolearn", "edit")
    d = clean_course(ctx.body)
    with ctx.db.tx() as c:
        if c.one("SELECT id FROM pl_courses WHERE LOWER(name) = LOWER(?)", (d["name"],)):
            raise ApiError("A course with this name already exists.", 409)
        if d["moodle_id"] and c.one("SELECT id FROM pl_courses WHERE moodle_id = ?", (d["moodle_id"],)):
            raise ApiError("Another course already uses Moodle course ID %s." % d["moodle_id"], 409)
        cid = c.insert("pl_courses", {**d, "created_by": ctx.actor, "created_at": now_iso()})
    return {"id": cid}


def update_course(ctx):
    ctx.need_perm("prolearn", "edit")
    cid, d = int(ctx.params["id"]), clean_course(ctx.body)
    with ctx.db.tx() as c:
        if not c.one("SELECT id FROM pl_courses WHERE id = ?", (cid,)):
            raise ApiError("Course not found.", 404)
        if c.one("SELECT id FROM pl_courses WHERE LOWER(name) = LOWER(?) AND id <> ?", (d["name"], cid)):
            raise ApiError("A course with this name already exists.", 409)
        if d["moodle_id"] and c.one("SELECT id FROM pl_courses WHERE moodle_id = ? AND id <> ?", (d["moodle_id"], cid)):
            raise ApiError("Another course already uses Moodle course ID %s." % d["moodle_id"], 409)
        c.ex("UPDATE pl_courses SET name = ?, moodle_id = ?, short_name = ?, description = ?, launch_date = ? WHERE id = ?",
             (d["name"], d["moodle_id"], d["short_name"], d["description"], d["launch_date"], cid))
    return {"id": cid}


def delete_course(ctx):
    ctx.need_perm("prolearn", "edit")
    cid = int(ctx.params["id"])
    with ctx.db.tx() as c:
        if not c.one("SELECT id FROM pl_courses WHERE id = ?", (cid,)):
            raise ApiError("Course not found.", 404)
        for s in c.q("SELECT id FROM pl_snapshots WHERE course_pk = ?", (cid,)):
            c.ex("DELETE FROM pl_snapshot_people WHERE snapshot_pk = ?", (s["id"],))
        c.ex("DELETE FROM pl_snapshots WHERE course_pk = ?", (cid,))
        c.ex("DELETE FROM pl_courses WHERE id = ?", (cid,))
    return {"ok": True}


def course_detail(ctx):
    cid = int(ctx.params["id"])
    with ctx.db.tx() as c:
        r = c.one("SELECT * FROM pl_courses WHERE id = ?", (cid,))
        if not r:
            raise ApiError("Course not found.", 404)
        ov = role_overrides(c)
        out = course_out(c, r, ov)
        snaps = snapshot_rows(c, cid)
        want = ctx.query.get("snapshot")
        snap = next((s for s in snaps if str(s["id"]) == want), snaps[-1] if snaps else None)
        out["snapshots"] = [{"id": s["id"], "date": s["snapshot_date"], "participants_file": s["participants_file"],
                             "completion_file": s["completion_file"], "created_by": s["created_by"], "created_at": s["created_at"]} for s in reversed(snaps)]
        if not snap:
            out["current"] = None
            return out
        people = people_of(c, snap, ov)
        idx = [s["id"] for s in snaps].index(snap["id"])
        prev_people = people_of(c, snaps[idx - 1], ov) if idx > 0 else None
    modules = json.loads(snap["modules"] or "[]")
    t = today()
    for p in people:
        p["days_since_completed"] = (t - dt.date.fromisoformat(p["completed_at"][:10])).days if p["completed_at"] else None
        p.pop("snapshot_pk", None)
    students = [p for p in people if p["role"] == "student" and p["in_participants"]]
    cur_emails = {p["email"] for p in students}
    changes = None
    if prev_people is not None:
        prev_students = {p["email"]: p for p in prev_people if p["role"] == "student" and p["in_participants"]}
        newly_done = [p for p in students if p["status"] == "completed" and prev_students.get(p["email"], {}).get("status") != "completed"]
        changes = {"previous_date": snaps[idx - 1]["snapshot_date"],
                   "new": [p for p in students if p["email"] not in prev_students],
                   "left": [{"email": e, "full_name": p["full_name"]} for e, p in prev_students.items() if e not in cur_emails],
                   "newly_completed": newly_done}
    out["current"] = {
        "id": snap["id"], "date": snap["snapshot_date"], "modules": modules, "has_roles": bool(snap["has_roles"]),
        "has_access": bool(snap["has_access"]), "participants_file": snap["participants_file"], "completion_file": snap["completion_file"],
        "summary": summarise(people), "changes": changes,
        "module_counts": [{"name": m, "done": sum(1 for p in students if p["in_completion"] and i < len(p["module_status"]) and p["module_status"][i]["done"])}
                          for i, m in enumerate(modules)],
        "students": students,
        "not_counted": [p for p in people if not (p["role"] == "student" and p["in_participants"])]}
    return out


# ================================================================ endpoints: upload (check, then import)
def read_upload(ctx):
    cid = ctx.body.get("course_pk")
    if not cid or not str(cid).isdigit():
        raise ApiError("Choose the course these files belong to.")
    part, comp = ctx.files.get("participants"), ctx.files.get("completion")
    if not part or not comp:
        raise ApiError("Upload both files: the participants list and the completion report of the same course.")
    pa = parse_participants(*part)
    co = parse_completion(*comp)
    with ctx.db.tx() as c:
        course = c.one("SELECT * FROM pl_courses WHERE id = ?", (int(cid),))
        if not course:
            raise ApiError("Course not found.", 404)
        ov = role_overrides(c)
    raw_date = ctx.body.get("snapshot_date") or co["file_date"] or today().isoformat()
    snap_date = parse_date(raw_date)
    if snap_date > today() + dt.timedelta(days=1):
        raise ApiError("The snapshot date cannot be in the future.")
    errors, warnings = [], []
    overlap = set(pa["people"]) & set(co["people"])
    if not overlap:
        errors.append("None of the people in the completion report are in the participants list. The two files seem to come from different courses.")
    if pa["moodle_id"] and course["moodle_id"] and pa["moodle_id"] != course["moodle_id"]:
        errors.append("The participants file is from Moodle course %s, but %s has Moodle course ID %s." % (pa["moodle_id"], course["name"], course["moodle_id"]))
    if co["short_name"] and course["short_name"] and co["short_name"].lower() != course["short_name"].lower():
        warnings.append("The completion report is for '%s', but this course's short name is '%s'. Check you picked the right course." % (co["short_name"], course["short_name"]))
    if pa["skipped"] or co["skipped"]:
        warnings.append("%d row(s) without an email address were skipped." % (pa["skipped"] + co["skipped"]))
    if not pa["has_roles"]:
        warnings.append("The participants file has no Roles column, so students are the participants who also appear in the completion report. Everyone else is counted as staff / manager.")
    people = {}
    for e in set(pa["people"]) | set(co["people"]):
        p, q = pa["people"].get(e), co["people"].get(e)
        people[e] = {"email": e, "first_name": p and p["first_name"], "last_name": p and p["last_name"],
                     "full_name": (p and p["full_name"]) or (q and q["full_name"]) or e, "roles": p and p["roles"], "group_names": p and p["group_names"],
                     "last_access": p and p["last_access"], "moodle_user_id": q and q["moodle_user_id"],
                     "in_participants": bool(p), "in_completion": bool(q), "modules_done": q["modules_done"] if q else 0,
                     "modules_total": q["modules_total"] if q else len(co["modules"]), "module_status": q["module_status"] if q else [],
                     "course_complete": bool(q and q["course_complete"]), "completed_at": q and q["completed_at"],
                     "last_activity_at": q and q["last_activity_at"]}
    rows = list(people.values())
    for p in rows:
        p["role"], p["role_reason"] = classify(p, pa["has_roles"], ov)
        p["status"] = status_of(p)
    only_comp = [p for p in rows if not p["in_participants"]]
    if only_comp:
        warnings.append("%d person(s) are in the completion report but not in the participants list (possibly unenrolled). They are not counted as enrolled." % len(only_comp))
    with ctx.db.tx() as c:
        if c.one("SELECT id FROM pl_snapshots WHERE course_pk = ? AND snapshot_date = ?", (course["id"], snap_date.isoformat())):
            warnings.append("This course already has an upload dated %s. Importing replaces it." % snap_date.isoformat())
        last = c.one("SELECT MAX(snapshot_date) AS d FROM pl_snapshots WHERE course_pk = ?", (course["id"],))["d"]
    if last and snap_date.isoformat() < last:
        warnings.append("An upload dated %s already exists, so this one will be added as an earlier point in the history." % last)
    return {"course": course, "date": snap_date.isoformat(), "date_source": "form" if ctx.body.get("snapshot_date") else ("file name" if co["file_date"] else "today"),
            "pa": pa, "co": co, "rows": rows, "errors": errors, "warnings": warnings,
            "files": (part[0], comp[0])}


def check_upload(ctx):
    ctx.need_perm("prolearn", "edit")
    u = read_upload(ctx)
    rows = u["rows"]
    pub = lambda p: {k: p[k] for k in ("email", "full_name", "role", "role_reason", "status", "modules_done", "modules_total", "completed_at", "in_participants", "in_completion")}
    return {"course": {"id": u["course"]["id"], "name": u["course"]["name"]}, "date": u["date"], "date_source": u["date_source"],
            "modules": u["co"]["modules"], "participants_rows": len(u["pa"]["people"]), "completion_rows": len(u["co"]["people"]),
            "has_roles": u["pa"]["has_roles"], "summary": summarise(rows), "errors": u["errors"], "warnings": u["warnings"],
            "people": sorted((pub(p) for p in rows), key=lambda p: (p["role"] != "student", p["full_name"].lower()))}


def import_upload(ctx):
    ctx.need_perm("prolearn", "edit")
    u = read_upload(ctx)
    if u["errors"]:
        raise ApiError(u["errors"][0])
    course, date = u["course"], u["date"]
    with ctx.db.tx() as c:
        old = c.one("SELECT id FROM pl_snapshots WHERE course_pk = ? AND snapshot_date = ?", (course["id"], date))
        if old:
            c.ex("DELETE FROM pl_snapshot_people WHERE snapshot_pk = ?", (old["id"],))
            c.ex("DELETE FROM pl_snapshots WHERE id = ?", (old["id"],))
        sid = c.insert("pl_snapshots", {"course_pk": course["id"], "snapshot_date": date, "participants_file": u["files"][0][:200],
                                        "completion_file": u["files"][1][:200], "has_roles": 1 if u["pa"]["has_roles"] else 0,
                                        "has_access": 1 if u["pa"]["has_access"] else 0, "modules": json.dumps(u["co"]["modules"]),
                                        "created_by": ctx.actor, "created_at": now_iso()})
        cols = ("email", "moodle_user_id", "first_name", "last_name", "full_name", "roles", "group_names", "last_access", "in_participants",
                "in_completion", "modules_done", "modules_total", "module_status", "course_complete", "completed_at", "last_activity_at")
        c.insert_many("pl_snapshot_people", [{**{k: p[k] for k in cols}, "snapshot_pk": sid, "module_status": json.dumps(p["module_status"]),
                                              "in_participants": int(p["in_participants"]), "in_completion": int(p["in_completion"]),
                                              "course_complete": int(p["course_complete"])} for p in u["rows"]])
        fills = {}
        if u["pa"]["moodle_id"] and not course["moodle_id"] and not c.one("SELECT id FROM pl_courses WHERE moodle_id = ?", (u["pa"]["moodle_id"],)):
            fills["moodle_id"] = u["pa"]["moodle_id"]
        if u["co"]["short_name"] and not course["short_name"]:
            fills["short_name"] = u["co"]["short_name"]
        for k, v in fills.items():
            c.ex("UPDATE pl_courses SET %s = ? WHERE id = ?" % k, (v, course["id"]))
    return {"id": sid, "course_pk": course["id"], "date": date, "replaced": bool(old), "summary": summarise(u["rows"])}


def delete_snapshot(ctx):
    ctx.need_perm("prolearn", "edit")
    sid = int(ctx.params["id"])
    with ctx.db.tx() as c:
        if not c.one("SELECT id FROM pl_snapshots WHERE id = ?", (sid,)):
            raise ApiError("Upload not found.", 404)
        c.ex("DELETE FROM pl_snapshot_people WHERE snapshot_pk = ?", (sid,))
        c.ex("DELETE FROM pl_snapshots WHERE id = ?", (sid,))
    return {"ok": True}


# ================================================================ endpoints: people & roles, export
def list_roles(ctx):
    with ctx.db.tx() as c:
        rows = c.q("SELECT email, role, note, updated_by, updated_at FROM pl_person_roles ORDER BY role, email")
        names = {r["email"]: r["full_name"] for r in c.q("SELECT email, MAX(full_name) AS full_name FROM pl_snapshot_people GROUP BY email")}
    return [{**r, "full_name": names.get(r["email"])} for r in rows]


def set_role(ctx):
    ctx.need_perm("prolearn", "edit")
    email = (clean_text(ctx.body.get("email"), 200) or "").lower()
    if "@" not in email:
        raise ApiError("A valid email address is required.")
    role = ctx.body.get("role")
    with ctx.db.tx() as c:
        if role in (None, "", "auto"):
            c.ex("DELETE FROM pl_person_roles WHERE email = ?", (email,))
            return {"email": email, "role": None}
        if role not in ROLES:
            raise ApiError("Role must be student, staff or exclude.")
        c.upsert("pl_person_roles", {"email": email, "role": role, "note": clean_text(ctx.body.get("note"), 300), "updated_by": ctx.actor,
                                     "updated_at": now_iso()}, ["email"], ["role", "note", "updated_by", "updated_at"])
    return {"email": email, "role": role}


def export_students(ctx):
    ctx.need_download("prolearn")
    d = course_detail(ctx)
    cur = d.get("current")
    if not cur:
        raise ApiError("This course has no uploads yet.", 404)
    which = ctx.query.get("list", "all")
    people = cur["students"] + (cur["not_counted"] if which == "all" else [])
    if which in STATUS_LABEL:
        people = [p for p in cur["students"] if p["status"] == which]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Email", "Counted as", "Status", "Modules completed", "Modules total", "Completed on", "Days since completed",
                "Last module activity"] + cur["modules"])
    for p in people:
        counted = ROLE_LABEL.get(p["role"], p["role"]) if p["in_participants"] else "Not in participants list"
        w.writerow([p["full_name"], p["email"], counted, STATUS_LABEL[p["status"]], p["modules_done"], p["modules_total"],
                    (p["completed_at"] or "")[:10], p["days_since_completed"] if p["days_since_completed"] is not None else "",
                    (p["last_activity_at"] or "")[:10]] +
                   [("Completed " + (s["date"] or "")[:10]).strip() if s["done"] else "Not completed" for s in p["module_status"]])
    name = re.sub(r"[^A-Za-z0-9]+", "_", d["name"]).strip("_") or "course"
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="prolearn_%s_%s_%s.csv"' % (name, cur["date"], which)})


def papi(fn):
    return api(fn, module="prolearn")


routes = [
    Route("/api/prolearn/overview", papi(overview), methods=["GET"]),
    Route("/api/prolearn/courses", papi(create_course), methods=["POST"]),
    Route("/api/prolearn/courses/{id:int}", papi(course_detail), methods=["GET"]),
    Route("/api/prolearn/courses/{id:int}", papi(update_course), methods=["PUT"]),
    Route("/api/prolearn/courses/{id:int}", papi(delete_course), methods=["DELETE"]),
    Route("/api/prolearn/courses/{id:int}/export.csv", papi(export_students), methods=["GET"]),
    Route("/api/prolearn/upload/check", papi(check_upload), methods=["POST"]),
    Route("/api/prolearn/upload/import", papi(import_upload), methods=["POST"]),
    Route("/api/prolearn/snapshots/{id:int}", papi(delete_snapshot), methods=["DELETE"]),
    Route("/api/prolearn/roles", papi(list_roles), methods=["GET"]),
    Route("/api/prolearn/roles", papi(set_role), methods=["PUT"]),
]
