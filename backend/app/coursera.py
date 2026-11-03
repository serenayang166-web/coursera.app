"""Coursera monitoring.

Courses      - weekly rows from the Coursera CSV/XLSX export, matched by Course ID. Cumulative totals are derived.
Specialisations - cumulative snapshots captured from PDF reports (AI-assisted extraction, human-reviewed) or typed in.
Both are served to the UI as the same "matrix" shape so the chart, Weekly Stats and End-of-Week Growth tables are shared.
"""
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re

from starlette.responses import Response
from starlette.routing import Route

from . import ai
from .core import ApiError, api, clean_num, clean_text, now_iso, parse_date, today
from .db import get_setting, set_setting

METRICS = ("visitors", "enrollments", "starters", "completions")
DEFAULT_KEYWORDS = "cyber, security"


def rate(n, d):
    return round(100.0 * n / d, 2) if n is not None and d else None


# ================================================================ matrix builders
def course_matrix(c):
    courses = c.q("SELECT * FROM cs_courses WHERE is_tracked = 1 ORDER BY name")
    rows = c.q("SELECT w.* FROM cs_weekly w JOIN cs_courses c ON c.id = w.course_pk WHERE c.is_tracked = 1 "
               "ORDER BY w.course_pk, w.week_start")
    dates = sorted({r["week_start"] for r in rows})
    idx = {d: i for i, d in enumerate(dates)}
    by = {}
    for r in rows:
        by.setdefault(r["course_pk"], []).append(r)
    ents = []
    for co in courses:
        rs = by.get(co["id"], [])
        n = len(dates)
        cum = {m: [None] * n for m in METRICS}
        has = [False] * n
        dom = {"conversion": [None] * n, "starter": [None] * n, "completion": [None] * n}
        for r in rs:
            i = idx[r["week_start"]]
            has[i] = True
            dom["conversion"][i], dom["starter"][i], dom["completion"][i] = r["domain_conversion"], r["domain_starter"], r["domain_completion"]
        weekly = {r["week_start"]: r for r in rs}
        run = {m: None for m in METRICS}
        for i, d in enumerate(dates):
            r = weekly.get(d)
            if r:
                for m in METRICS:
                    run[m] = (run[m] or 0) + (r[m] or 0)
            if run["enrollments"] is not None:
                for m in METRICS:
                    cum[m][i] = run[m]
        last = rs[-1] if rs else None
        name = co["name"]
        prefix, short = (name.split(": ", 1) if ": " in name else (None, name))
        ents.append({"id": co["id"], "code": co["course_id"], "name": name, "short": short, "group": prefix,
                     "launch_date": co["launch_date"], "first_date": rs[0]["week_start"] if rs else None,
                     "last_updated": last["week_start"] if last else None, "rating": last["rating"] if last else None,
                     "cum": cum, "has": has, "domain": dom, "is_demo": 0})
    return {"kind": "courses", "dates": dates, "entities": ents}


def spec_matrix(c):
    specs = c.q("SELECT * FROM cs_specs ORDER BY name")
    snaps = c.q("SELECT * FROM cs_spec_snapshots ORDER BY spec_pk, snapshot_date")
    dates = sorted({s["snapshot_date"] for s in snaps})
    idx = {d: i for i, d in enumerate(dates)}
    by = {}
    for s in snaps:
        by.setdefault(s["spec_pk"], []).append(s)
    ents = []
    for sp in specs:
        ss = by.get(sp["id"], [])
        n = len(dates)
        cum = {m: [None] * n for m in METRICS}
        has = [False] * n
        at = {s["snapshot_date"]: s for s in ss}
        cur = {m: None for m in METRICS}
        for i, d in enumerate(dates):
            s = at.get(d)
            if s:
                has[i] = True
                for m in METRICS:
                    if s[m] is not None:
                        cur[m] = s[m]
            if any(v is not None for v in cur.values()):
                for m in METRICS:
                    cum[m][i] = cur[m]
        name = sp["name"]
        ents.append({"id": sp["id"], "code": sp["spec_id"], "name": name, "short": name, "group": "Demo data" if sp["is_demo"] else "Specialisation",
                     "launch_date": None, "first_date": ss[0]["snapshot_date"] if ss else None,
                     "last_updated": ss[-1]["snapshot_date"] if ss else None, "rating": None,
                     "cum": cum, "has": has, "domain": None, "is_demo": sp["is_demo"]})
    return {"kind": "specs", "dates": dates, "entities": ents}


def matrix(c, kind):
    return spec_matrix(c) if kind == "specs" else course_matrix(c)


def data_version(c, kind):
    if kind == "specs":
        r = c.one("SELECT COUNT(*) AS n, MAX(id) AS m, MAX(snapshot_date) AS d FROM cs_spec_snapshots")
        k = c.one("SELECT COUNT(*) AS n FROM cs_specs")
    else:
        r = c.one("SELECT COUNT(*) AS n, MAX(id) AS m, MAX(week_start) AS d FROM cs_weekly")
        k = c.one("SELECT COUNT(*) AS n FROM cs_courses WHERE is_tracked = 1")
    return hashlib.sha1(json.dumps([r, k], default=str).encode()).hexdigest()[:16]


def get_data(ctx):
    kind = ctx.query.get("kind", "courses")
    with ctx.db.tx() as c:
        m = matrix(c, kind)
        m["version"] = data_version(c, kind)
    return m


# ================================================================ insights
def summarise(m):
    """Per-entity statistics used for rule-based insights and as AI input."""
    dates, out = m["dates"], []
    if not dates:
        return {"as_of": None, "entities": []}
    for e in m["entities"]:
        real = [i for i, h in enumerate(e["has"]) if h]
        if not real:
            continue
        j = real[-1]
        cum = {k: e["cum"][k][j] for k in METRICS}

        def at(i):
            return {k: e["cum"][k][i] if i is not None and i >= 0 else None for k in METRICS}

        def diff(a, b, k):
            return None if a[k] is None else a[k] - (b[k] or 0)
        # windows by date index (4 periods)
        i4, i8 = j - 4, j - 8
        c4, c8 = at(i4), at(i8)
        last4 = {k: diff(cum, c4, k) for k in METRICS} if i4 >= -1 else None
        prev4 = {k: (c4[k] - (c8[k] or 0)) if c4[k] is not None else None for k in METRICS} if i4 >= 0 else None
        rec = {"name": e["name"], "last_updated": e["last_updated"], "first_date": e["first_date"],
               "total": cum, "rates": {"started": rate(cum["starters"], cum["enrollments"]),
                                       "completed": rate(cum["completions"], cum["enrollments"]),
                                       "conversion": rate(cum["enrollments"], cum["visitors"])}}
        if last4:
            rec["enrollments_last_4"] = last4["enrollments"]
            rec["enrollments_prev_4"] = prev4["enrollments"] if prev4 else None
            rec["conversion_last_4"] = rate(last4["enrollments"], last4["visitors"])
            rec["completion_rate_4_ago"] = rate(c4["completions"], c4["enrollments"]) if c4["enrollments"] else None
        if e.get("domain"):
            dc = [v for v in e["domain"]["conversion"][max(0, j - 3):j + 1] if v is not None]
            dk = [v for v in e["domain"]["completion"][max(0, j - 3):j + 1] if v is not None]
            rec["domain_conversion"] = round(sum(dc) / len(dc), 2) if dc else None
            rec["domain_completion"] = round(sum(dk) / len(dk), 2) if dk else None
        if e.get("rating"):
            rec["star_rating"] = e["rating"]
        out.append(rec)
    return {"as_of": dates[-1], "entities": out}


def rule_insights(stats, kind):
    E = stats["entities"]
    label = "course" if kind == "courses" else "specialisation"
    if not E:
        return {"summary": "No data yet.", "insights": []}
    ins = []
    tot = sum(e["total"]["enrollments"] or 0 for e in E)
    l4 = [e for e in E if e.get("enrollments_last_4") is not None]
    if l4:
        s4 = sum(e["enrollments_last_4"] for e in l4)
        p4 = sum(e["enrollments_prev_4"] or 0 for e in l4)
        ch = (100.0 * (s4 - p4) / p4) if p4 else None
        top = max(l4, key=lambda e: e["enrollments_last_4"])
        ins.append({"type": "positive", "title": "Top enrolment driver: %s" % top["name"],
                    "detail": "%s new enrolments in the last 4 periods (%d%% of all new enrolments across %d %ss)." % (
                        format(top["enrollments_last_4"], ","), round(100.0 * top["enrollments_last_4"] / max(1, s4)), len(E), label)})
        movers = [(e, 100.0 * (e["enrollments_last_4"] - e["enrollments_prev_4"]) / e["enrollments_prev_4"])
                  for e in l4 if e.get("enrollments_prev_4") and e["enrollments_prev_4"] >= 20]
        if movers:
            up = max(movers, key=lambda x: x[1])
            dn = min(movers, key=lambda x: x[1])
            if up[1] >= 15:
                ins.append({"type": "positive", "title": "Accelerating: %s" % up[0]["name"],
                            "detail": "Enrolments up %d%% versus the previous 4 periods (%s vs %s)." % (round(up[1]), format(up[0]["enrollments_last_4"], ","), format(up[0]["enrollments_prev_4"], ","))})
            if dn[1] <= -15:
                ins.append({"type": "negative", "title": "Slowing: %s" % dn[0]["name"],
                            "detail": "Enrolments down %d%% versus the previous 4 periods (%s vs %s). Check search visibility and promotion." % (round(-dn[1]), format(dn[0]["enrollments_last_4"], ","), format(dn[0]["enrollments_prev_4"], ","))})
        summary = "%s total enrolments across %d %ss; %s in the last 4 periods%s." % (
            format(tot, ","), len(E), label, format(s4, ","), "" if ch is None else " (%s%d%% vs previous 4)" % ("+" if ch >= 0 else "", round(ch)))
    else:
        summary = "%s total enrolments across %d %ss." % (format(tot, ","), len(E), label)
    dom = [e for e in E if e.get("domain_conversion") is not None and e.get("conversion_last_4") is not None]
    if dom:
        below = sorted(dom, key=lambda e: e["conversion_last_4"] - e["domain_conversion"])
        b = below[0]
        gap = b["conversion_last_4"] - b["domain_conversion"]
        if gap < -2:
            ins.append({"type": "watch", "title": "Conversion below domain: %s" % b["name"],
                        "detail": "Last-4-week conversion %.1f%% vs domain %.1f%% (%.1f pp). Review the course page, title and preview content." % (b["conversion_last_4"], b["domain_conversion"], gap)})
        a = below[-1]
        gap = a["conversion_last_4"] - a["domain_conversion"]
        if gap > 2:
            ins.append({"type": "positive", "title": "Conversion leader: %s" % a["name"],
                        "detail": "Last-4-week conversion %.1f%% vs domain %.1f%% (+%.1f pp). Reuse its landing-page approach." % (a["conversion_last_4"], a["domain_conversion"], gap)})
    big = [e for e in E if (e["total"]["enrollments"] or 0) >= 200 and e["rates"]["completed"] is not None]
    if big:
        lo = min(big, key=lambda e: e["rates"]["completed"])
        hi = max(big, key=lambda e: e["rates"]["completed"])
        if lo is not hi:
            ins.append({"type": "watch", "title": "Lowest completion: %s" % lo["name"],
                        "detail": "%.1f%% of enrolled learners have completed (portfolio best: %s at %.1f%%). Consider nudges or shorter modules." % (lo["rates"]["completed"], hi["name"], hi["rates"]["completed"])})
        lows = [e for e in big if e["rates"]["started"] is not None and e["rates"]["started"] < 60] if kind == "courses" else []
        if lows:
            ins.append({"type": "action", "title": "Start rate under 60%% for %d %s(s)" % (len(lows), label),
                        "detail": "Enrolled learners are not starting: %s. A welcome email or clearer week-1 activity could help." % ", ".join(e["name"] for e in lows[:4])})
    newbies = [e for e in E if e["first_date"] and stats["as_of"] and (parse_date(stats["as_of"]) - parse_date(e["first_date"])).days <= 182]
    if newbies:
        ins.append({"type": "watch", "title": "%d recently launched %s(s) ramping up" % (len(newbies), label),
                    "detail": ", ".join("%s (%s enrolled)" % (e["name"], format(e["total"]["enrollments"] or 0, ",")) for e in newbies[:4]) + "."})
    stale = [e for e in E if e["last_updated"] and stats["as_of"] and e["last_updated"] < stats["as_of"]]
    if stale:
        ins.append({"type": "watch", "title": "%d %s(s) missing the latest data" % (len(stale), label),
                    "detail": "Not in the most recent upload: " + ", ".join(e["name"] for e in stale[:5]) + "."})
    age = (today() - parse_date(stats["as_of"])).days if stats["as_of"] else 0
    if age > 14:
        ins.append({"type": "action", "title": "Data is %d days old" % age, "detail": "Upload the latest Coursera export to keep the dashboard current."})
    return {"summary": summary, "insights": ins[:8]}


def get_insights(ctx):
    kind = ctx.query.get("kind", "courses")
    with ctx.db.tx() as c:
        m = matrix(c, kind)
        ver = data_version(c, kind)
        cached = c.one("SELECT * FROM cs_insights WHERE kind = ? AND data_version = ? AND method = 'ai' ORDER BY id DESC LIMIT 1", (kind, ver))
    if cached:
        return {"method": "ai", "model": ai.model(), "generated_at": cached["created_at"], **json.loads(cached["content"]), "ai_available": ai.enabled()}
    out = rule_insights(summarise(m), kind)
    return {"method": "rules", "generated_at": now_iso(), **out, "ai_available": ai.enabled()}


def generate_insights(ctx):
    ctx.need_perm("coursera", "edit")
    kind = ctx.query.get("kind", "courses")
    if not ai.enabled():
        raise ApiError("AI is not configured. Set ANTHROPIC_API_KEY on the server to enable AI insights.", 400)
    with ctx.db.tx() as c:
        m = matrix(c, kind)
        ver = data_version(c, kind)
    stats = summarise(m)
    stats["note"] = "Rates in percent. 'last_4' = the 4 most recent data periods (weeks for courses, snapshots for specialisations). Domain = Coursera benchmark for the subject domain."
    stats["kind"] = kind
    try:
        res = ai.insights(stats)
    except ai.AiError as e:
        raise ApiError(str(e), 502)
    content = {"summary": str(res.get("summary") or "")[:600],
               "insights": [{"type": i.get("type") if i.get("type") in ("positive", "negative", "watch", "action") else "watch",
                             "title": str(i.get("title") or "")[:120], "detail": str(i.get("detail") or "")[:400]}
                            for i in (res.get("insights") or [])[:10] if isinstance(i, dict)]}
    with ctx.db.tx() as c:
        c.insert("cs_insights", {"kind": kind, "data_version": ver, "method": "ai", "content": json.dumps(content), "created_at": now_iso()})
    return {"method": "ai", "model": ai.model(), "generated_at": now_iso(), **content, "ai_available": True}


# ================================================================ course management
def list_courses(ctx):
    with ctx.db.tx() as c:
        rows = c.q("SELECT c.*, (SELECT COUNT(*) FROM cs_weekly w WHERE w.course_pk = c.id) AS weeks, "
                   "(SELECT MAX(week_start) FROM cs_weekly w WHERE w.course_pk = c.id) AS last_week, "
                   "(SELECT SUM(enrollments) FROM cs_weekly w WHERE w.course_pk = c.id) AS enrolled "
                   "FROM cs_courses c ORDER BY c.is_tracked DESC, c.name")
    return rows


def save_course(ctx, pk=None):
    ctx.need_perm("coursera", "edit")
    b = ctx.body
    cid, name = clean_text(b.get("course_id"), 120), clean_text(b.get("name"), 300)
    if not cid or not name:
        raise ApiError("Course ID and name are required.")
    data = {"course_id": cid, "name": name, "subdomain": clean_text(b.get("subdomain"), 200),
            "launch_date": parse_date(b.get("launch_date")).isoformat() if b.get("launch_date") else None,
            "is_tracked": 1 if b.get("is_tracked", True) else 0, "notes": clean_text(b.get("notes"))}
    with ctx.db.tx() as c:
        dup = c.one("SELECT id FROM cs_courses WHERE course_id = ?", (cid,))
        if dup and dup["id"] != pk:
            raise ApiError("A course with this Course ID already exists.", 409)
        if pk:
            c.ex("UPDATE cs_courses SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in data), list(data.values()) + [pk])
            return {"id": pk}
        data["created_at"] = now_iso()
        return {"id": c.insert("cs_courses", data)}


def delete_course(ctx):
    ctx.need_perm("coursera", "edit")
    with ctx.db.tx() as c:
        c.ex("DELETE FROM cs_weekly WHERE course_pk = ?", (int(ctx.params["pk"]),))
        c.ex("DELETE FROM cs_courses WHERE id = ?", (int(ctx.params["pk"]),))
    return {"ok": True}


# ================================================================ specialisation management
def list_specs(ctx):
    with ctx.db.tx() as c:
        specs = c.q("SELECT * FROM cs_specs ORDER BY name")
        snaps = c.q("SELECT * FROM cs_spec_snapshots ORDER BY snapshot_date DESC")
    by = {}
    for s in snaps:
        by.setdefault(s["spec_pk"], []).append(s)
    for sp in specs:
        sp["snapshots"] = by.get(sp["id"], [])
    return specs


def save_spec(ctx, pk=None):
    ctx.need_perm("coursera", "edit")
    name = clean_text(ctx.body.get("name"), 300)
    if not name:
        raise ApiError("Name is required.")
    data = {"name": name, "spec_id": clean_text(ctx.body.get("spec_id"), 120), "notes": clean_text(ctx.body.get("notes"))}
    with ctx.db.tx() as c:
        dup = c.one("SELECT id FROM cs_specs WHERE LOWER(name) = LOWER(?)", (name,))
        if dup and dup["id"] != pk:
            raise ApiError("A specialisation with this name already exists.", 409)
        if pk:
            c.ex("UPDATE cs_specs SET name = ?, spec_id = ?, notes = ? WHERE id = ?", (data["name"], data["spec_id"], data["notes"], pk))
            return {"id": pk}
        data.update(created_at=now_iso(), is_demo=0)
        return {"id": c.insert("cs_specs", data)}


def delete_spec(ctx):
    ctx.need_perm("coursera", "edit")
    with ctx.db.tx() as c:
        c.ex("DELETE FROM cs_spec_snapshots WHERE spec_pk = ?", (int(ctx.params["pk"]),))
        c.ex("DELETE FROM cs_specs WHERE id = ?", (int(ctx.params["pk"]),))
    return {"ok": True}


def clean_snapshot(b):
    d = parse_date(b.get("snapshot_date"))
    if not d:
        raise ApiError("Snapshot date is required.")
    rec = {"snapshot_date": d.isoformat()}
    for m in METRICS:
        rec[m] = clean_num(b.get(m), 0, None, None, True, m.capitalize())
    if rec["enrollments"] is None:
        raise ApiError("Enrolments are required for a snapshot.")
    return rec


def save_snapshot(ctx):
    ctx.need_perm("coursera", "edit")
    pk = int(ctx.params["pk"])
    rec = clean_snapshot(ctx.body)
    with ctx.db.tx() as c:
        if not c.one("SELECT id FROM cs_specs WHERE id = ?", (pk,)):
            raise ApiError("Specialisation not found.", 404)
        rec.update(spec_pk=pk, source="manual", created_by=ctx.actor, created_at=now_iso())
        c.upsert("cs_spec_snapshots", rec, ["spec_pk", "snapshot_date"], list(METRICS) + ["source", "created_by", "created_at"])
    return {"ok": True}


def delete_snapshot(ctx):
    ctx.need_perm("coursera", "edit")
    ctx.db.q("DELETE FROM cs_spec_snapshots WHERE id = ?", (int(ctx.params["id"]),))
    return {"ok": True}


# ================================================================ PDF upload (specialisations)
# Coursera "Specialization Overview Dashboard" PDFs carry four headline tiles but NOT the specialisation's name,
# so the admin assigns each PDF to a specialisation before analysis. Storage mapping for specialisations:
#   visitors = Unique Visitors · enrollments = Enrolled In Specialization
#   starters = Completed 1+ Courses · completions = Completed Specialization
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}


def pdf_text(data):
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:10])
    except Exception:
        return ""


def heuristic_dashboard(text):
    """Read the four tiles from the PDF text. pypdf splits words oddly ('Enr olled'), so match on text without spaces."""
    compact = re.sub(r"\s+", "", text).lower()
    out = {"visitors": None, "enrollments": None, "starters": None, "completions": None, "last_updated": None}
    m = re.search(r"([\d,]+)uniquevisitors([\d,]+)enrolledinspecializations?([\d,]+)completed1\+courses?([\d,]+)completedspecializations?", compact)
    if m:
        out.update({k: int(v.replace(",", "")) for k, v in zip(("visitors", "enrollments", "starters", "completions"), m.groups())})
    else:  # tiles in another order: take the number right before each label
        for key, label in (("visitors", "uniquevisitors"), ("enrollments", "enrolledinspecialization"), ("starters", "completed1+courses"), ("completions", "completedspecialization")):
            mm = re.search(r"([\d,]+)" + re.escape(label), compact)
            if mm:
                out[key] = int(mm.group(1).replace(",", ""))
    d = re.search(r"lastupdated:([a-z]{3})[a-z]*(\d{1,2}),(\d{4})", compact)
    if d and d.group(1) in MONTHS:
        out["last_updated"] = dt.date(int(d.group(3)), MONTHS[d.group(1)], int(d.group(2))).isoformat()
    return out


def pdf_analyze(ctx):
    """Step 2: multipart `files` (one or more PDFs) + `assign` JSON list of specialisation ids (same order).
    Returns one editable row per PDF; nothing is saved to snapshots yet."""
    ctx.need_perm("coursera", "edit")
    files = ctx.file_lists.get("files") or []
    if not files:
        raise ApiError("Upload at least one PDF.")
    try:
        assign = json.loads(ctx.body.get("assign") or "[]")
    except ValueError:
        raise ApiError("Invalid specialisation selection.")
    if len(assign) != len(files) or any(not str(a).isdigit() for a in assign):
        raise ApiError("Choose the specialisation for every PDF.")
    rows = []
    with ctx.db.tx() as c:
        specs = {s["id"]: s for s in c.q("SELECT id, name FROM cs_specs")}
    for (filename, data), spec_id in zip(files, assign):
        spec_id = int(spec_id)
        if spec_id not in specs:
            raise ApiError("Unknown specialisation for %s." % filename)
        if not data.startswith(b"%PDF"):
            raise ApiError("%s is not a PDF." % filename)
        if len(data) > 25 * 1024 * 1024:
            raise ApiError("%s is larger than 25 MB." % filename, 413)
        text = pdf_text(data)
        vals, method, warning = heuristic_dashboard(text), "text", None
        if ai.enabled():
            try:
                r = ai.extract_pdf(data)
                got = {"visitors": r.get("unique_visitors"), "enrollments": r.get("enrolled_in_specialization"),
                       "starters": r.get("completed_1plus_courses"), "completions": r.get("completed_specialization")}
                vals.update({k: int(v) for k, v in got.items() if isinstance(v, (int, float))})
                if r.get("last_updated"):
                    vals["last_updated"] = str(r["last_updated"])[:10]
                method = "ai"
            except ai.AiError as e:
                warning = "AI analysis failed (%s); figures were read from the PDF text instead." % e
        missing = [k for k in METRICS if vals.get(k) is None]
        if missing and not warning:
            warning = "Some figures could not be read. Check the PDF and type them in."
        with ctx.db.tx() as c:
            uid = c.insert("cs_pdf_uploads", {"filename": filename, "method": method, "status": "analysed",
                                              "extracted": json.dumps({"spec_pk": spec_id, **vals}), "text_preview": text[:5000],
                                              "rows_saved": 0, "created_by": ctx.actor, "created_at": now_iso()})
        rows.append({"upload_id": uid, "filename": filename, "spec_pk": spec_id, "spec_name": specs[spec_id]["name"], "method": method,
                     "warning": warning, "snapshot_date": today().isoformat(), "pdf_last_updated": vals.get("last_updated"),
                     **{k: vals.get(k) for k in METRICS}})
    return {"rows": rows, "ai_enabled": ai.enabled()}


def pdf_import(ctx):
    """Step 3: save reviewed rows as cumulative snapshots (same specialisation + date overwrites)."""
    ctx.need_perm("coursera", "edit")
    rows = ctx.body.get("rows") or []
    if not isinstance(rows, list) or not rows:
        raise ApiError("Nothing to import.")
    saved = 0
    with ctx.db.tx() as c:
        for r in rows:
            spk = int(r.get("spec_pk") or 0)
            if not c.one("SELECT id FROM cs_specs WHERE id = ?", (spk,)):
                raise ApiError("Unknown specialisation.")
            rec = clean_snapshot(r)
            up = c.one("SELECT * FROM cs_pdf_uploads WHERE id = ?", (int(r["upload_id"]),)) if r.get("upload_id") else None
            rec.update(spec_pk=spk, source="pdf:%s" % (up["filename"] if up else "manual"), created_by=ctx.actor, created_at=now_iso())
            c.upsert("cs_spec_snapshots", rec, ["spec_pk", "snapshot_date"], list(METRICS) + ["source", "created_by", "created_at"])
            if up:
                c.ex("UPDATE cs_pdf_uploads SET status = 'imported', rows_saved = 1 WHERE id = ?", (up["id"],))
            saved += 1
    return {"saved": saved}


def pdf_uploads(ctx):
    return ctx.db.q("SELECT u.id, u.filename, u.method, u.status, u.rows_saved, u.created_by, u.created_at, u.extracted FROM cs_pdf_uploads u ORDER BY u.id DESC LIMIT 30")


# ================================================================ CSV / XLSX import (courses)
HEADERS = {
    "course_name": ("coursename", "course", "name", "coursetitle"),
    "course_id": ("courseid",),
    "slug": ("courseslug", "slug"),
    "subdomain": ("courseprimarysubdomain", "subdomain"),
    "domain": ("courseprimarydomain", "domain"),
    "launch": ("courselaunchdate", "launchdate"),
    "week": ("caldtweek", "week", "weekstart", "weekstartdate", "date"),
    "year": ("caldtyear", "year"),
    "visitors": ("visitorscount", "visitors", "uniquevisitors"),
    "enrollments": ("enrollmentscount", "enrollments", "enrolments"),
    "starters": ("starterscount", "starters"),
    "completions": ("completionscount", "completions"),
    "rating": ("averagecoursestarrating", "rating"),
    "domain_conversion": ("domainconversionpercentage",),
    "domain_starter": ("domainstarterconversionpercentage",),
    "domain_completion": ("domaincompletionpercentage",),
}
PCT = ("domain_conversion", "domain_starter", "domain_completion")


def norm(h):
    return re.sub(r"[^a-z0-9]", "", str(h or "").lower())


def read_table(filename, data):
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise ApiError("Could not open the Excel file.")
        it = wb.worksheets[0].iter_rows(values_only=True)
        header = None
        for row in it:
            if row and any(v is not None and str(v).strip() for v in row):
                header = [str(v).strip() if v is not None else "" for v in row]
                break
        if not header:
            raise ApiError("The spreadsheet is empty.")
        return header, [dict(zip(header, r)) for r in it if r and any(v is not None and str(v).strip() for v in r)]
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeError:
            continue
    if text is None:
        raise ApiError("Could not read the file encoding.")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    rows = [r for r in reader if any((v or "").strip() for v in r.values() if isinstance(v, str))]
    return [h.strip() for h in (reader.fieldnames or [])], rows


def num(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip().replace(",", "").replace("%", ""))
    except ValueError:
        return None


def to_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v or "").strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if m:
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))  # day-first (AU)
    return None


def parse_week(wv, yv):
    d = to_date(wv)
    if d is None:
        n, y = num(wv), num(yv)
        if n is not None and y is not None and 1 <= n <= 53:
            d = dt.date.fromisocalendar(int(y), int(n), 1)
    return d - dt.timedelta(days=d.weekday()) if d else None


def parse_upload(filename, data):
    header, rows = read_table(filename, data)
    normed = {}
    for h in header:
        if h and norm(h) not in normed:
            normed[norm(h)] = h
    colmap = {}
    for field, aliases in HEADERS.items():
        for a in aliases:
            if a in normed:
                colmap[field] = normed[a]
                break
    if "course_id" not in colmap or "week" not in colmap or "enrollments" not in colmap:
        raise ApiError("Missing required columns. The file needs at least Course ID, Cal Dt Week (or Week) and "
                       "Enrollments Count. Detected headers: %s" % ", ".join(h for h in header if h))
    # percentage columns: "14.48%" strings are percents; bare numbers <= 1 across the file are fractions
    frac = {}
    for k in PCT:
        if k in colmap:
            vals = [rr.get(colmap[k]) for rr in rows]
            nums = [num(v) for v in vals if v not in (None, "") and not (isinstance(v, str) and "%" in v)]
            nums = [x for x in nums if x is not None]
            frac[k] = bool(nums) and max(nums) <= 1.0
    parsed, errors = {}, []
    for i, r in enumerate(rows, start=2):
        cid = clean_text(r.get(colmap["course_id"]), 120)
        if not cid:
            errors.append("Row %d: no Course ID." % i)
            continue
        week = parse_week(r.get(colmap["week"]), r.get(colmap.get("year")))
        if not week:
            errors.append("Row %d: cannot read the week." % i)
            continue
        rec = {"week_start": week.isoformat()}
        for k in METRICS:
            v = num(r.get(colmap[k])) if k in colmap else None
            rec[k] = int(round(v)) if v is not None else 0
        for k in PCT:
            v = r.get(colmap[k]) if k in colmap else None
            n = num(v)
            if n is not None and not (isinstance(v, str) and "%" in v) and frac.get(k):
                n *= 100
            rec[k] = round(n, 3) if n is not None else None
        rec["rating"] = num(r.get(colmap["rating"])) if "rating" in colmap else None
        launch = to_date(r.get(colmap["launch"])) if "launch" in colmap else None
        p = parsed.setdefault(cid, {"course_id": cid, "rows": {}})
        p.update({"name": clean_text(r.get(colmap.get("course_name")), 300) or p.get("name") or cid,
                  "slug": clean_text(r.get(colmap.get("slug")), 200), "subdomain": clean_text(r.get(colmap.get("subdomain")), 200),
                  "domain": clean_text(r.get(colmap.get("domain")), 200), "launch_date": launch.isoformat() if launch else p.get("launch_date")})
        p["rows"][rec["week_start"]] = rec
    return {"rows_in_file": len(rows), "colmap": colmap, "parsed": parsed, "errors": errors, "fractions": frac}


def keywords(c):
    return [k.strip().lower() for k in (get_setting(c, "csa_keywords", DEFAULT_KEYWORDS) or "").split(",") if k.strip()]


def plan_import(c, parsed, include=None, auto=True):
    """Decide which courses in the file are imported. include=None -> automatic (tracked + keyword matches)."""
    kw = keywords(c)
    known = {r["course_id"]: r for r in c.q("SELECT id, course_id, name, is_tracked FROM cs_courses")}
    plan = {"tracked": [], "suggested": [], "untracked": [], "other": []}
    for cid, p in parsed.items():
        item = {"course_id": cid, "name": p["name"], "subdomain": p.get("subdomain"), "rows": len(p["rows"]),
                "first": min(p["rows"]), "last": max(p["rows"])}
        hay = ("%s | %s" % (p["name"], p.get("subdomain") or "")).lower()
        kn = known.get(cid)
        if kn and kn["is_tracked"]:
            bucket, default = "tracked", True
        elif kn:
            bucket, default = "untracked", False
        elif any(k in hay for k in kw):
            bucket, default = "suggested", True
        else:
            bucket, default = "other", False
        item["selected"] = (cid in include) if include is not None else (default and (auto or bucket == "tracked"))
        plan[bucket].append(item)
    for v in plan.values():
        v.sort(key=lambda x: x["name"])
    return plan, known


def apply_import(c, parsed, plan, known, filename, actor):
    added, imported, weeks = 0, 0, []
    for bucket in plan.values():
        for item in bucket:
            if not item["selected"]:
                continue
            p = parsed[item["course_id"]]
            meta = {"name": p["name"], "slug": p.get("slug"), "domain": p.get("domain"), "subdomain": p.get("subdomain"),
                    "launch_date": p.get("launch_date")}
            kn = known.get(item["course_id"])
            if kn:
                pk = kn["id"]
                c.ex("UPDATE cs_courses SET name = ?, slug = COALESCE(?, slug), domain = COALESCE(?, domain), "
                     "subdomain = COALESCE(?, subdomain), launch_date = COALESCE(?, launch_date), is_tracked = 1 WHERE id = ?",
                     (meta["name"], meta["slug"], meta["domain"], meta["subdomain"], meta["launch_date"], pk))
            else:
                pk = c.insert("cs_courses", {"course_id": item["course_id"], **meta, "is_tracked": 1, "created_at": now_iso()})
                added += 1
            recs = [{"course_pk": pk, **r, "source": filename} for r in p["rows"].values()]
            c.upsert_many("cs_weekly", recs, ["course_pk", "week_start"],
                          [k for k in recs[0] if k not in ("course_pk", "week_start")])
            imported += len(recs)
            weeks += [item["first"], item["last"]]
    total = sum(len(p["rows"]) for p in parsed.values())
    c.insert("cs_import_log", {"filename": filename, "rows_total": total, "rows_imported": imported,
                               "rows_skipped": total - imported, "courses_added": added,
                               "weeks_min": min(weeks) if weeks else None, "weeks_max": max(weeks) if weeks else None,
                               "created_by": actor, "created_at": now_iso(), "notes": None})
    return added, imported


def run_import(ctx):
    ctx.need_perm("coursera", "edit")
    if "file" not in ctx.files:
        raise ApiError("Please choose a CSV or Excel file.")
    filename, data = ctx.files["file"]
    if len(data) > 30 * 1024 * 1024:
        raise ApiError("File is too large (30 MB max).", 413)
    dry = str(ctx.body.get("dry_run", "1")) not in ("0", "false")
    include = None
    if ctx.body.get("include_courses"):
        try:
            include = set(json.loads(ctx.body["include_courses"]))
        except ValueError:
            raise ApiError("Invalid course selection.")
    res = parse_upload(filename, data)
    with ctx.db.tx() as c:
        plan, known = plan_import(c, res["parsed"], include)
        sel = [i for b in plan.values() for i in b if i["selected"]]
        out = {"dry_run": dry, "filename": filename, "rows_in_file": res["rows_in_file"], "plan": plan,
               "rows_to_import": sum(i["rows"] for i in sel), "courses_selected": len(sel),
               "weeks_min": min((i["first"] for i in sel), default=None), "weeks_max": max((i["last"] for i in sel), default=None),
               "column_map": res["colmap"], "errors": res["errors"][:20], "error_count": len(res["errors"])}
        if dry:
            return out
        added, imported = apply_import(c, res["parsed"], plan, known, filename, ctx.actor)
        out.update(courses_added=added, rows_imported=imported)
        return out


def import_file(c, path, actor="system"):
    """Import a file from disk with automatic course selection (used for the bundled starting data)."""
    with open(path, "rb") as f:
        data = f.read()
    res = parse_upload(os.path.basename(path), data)
    plan, known = plan_import(c, res["parsed"], None)
    return apply_import(c, res["parsed"], plan, known, os.path.basename(path), actor)


# ================================================================ settings / export
def get_settings(ctx):
    with ctx.db.tx() as c:
        return {"csa_keywords": get_setting(c, "csa_keywords", DEFAULT_KEYWORDS), "ai_enabled": ai.enabled(),
                "ai_model": ai.model() if ai.enabled() else None,
                "import_log": c.q("SELECT * FROM cs_import_log ORDER BY id DESC LIMIT 15")}


def put_settings(ctx):
    ctx.need_perm("coursera", "edit")
    with ctx.db.tx() as c:
        set_setting(c, "csa_keywords", clean_text(ctx.body.get("csa_keywords"), 500) or "")
    return {"ok": True}


def export_weekly(ctx):
    ctx.need_download("coursera")
    with ctx.db.tx() as c:
        rows = c.q("SELECT c.course_id, c.name, w.* FROM cs_weekly w JOIN cs_courses c ON c.id = w.course_pk "
                   "WHERE c.is_tracked = 1 ORDER BY c.name, w.week_start")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Course ID", "Course Name", "Week Start", "Visitors", "Enrollments", "Starters", "Completions",
                "Cumulative Enrollments", "Domain Conversion %", "Domain Starter %", "Domain Completion %"])
    run = {}
    for r in rows:
        run[r["course_id"]] = run.get(r["course_id"], 0) + r["enrollments"]
        w.writerow([r["course_id"], r["name"], r["week_start"], r["visitors"], r["enrollments"], r["starters"], r["completions"],
                    run[r["course_id"]], r["domain_conversion"], r["domain_starter"], r["domain_completion"]])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="csa_weekly_data.csv"'})


def capi(fn):
    return api(fn, module="coursera")


routes = [
    Route("/api/coursera/data", capi(get_data), methods=["GET"]),
    Route("/api/coursera/insights", capi(get_insights), methods=["GET"]),
    Route("/api/coursera/insights/generate", capi(generate_insights), methods=["POST"]),
    Route("/api/coursera/courses", capi(list_courses), methods=["GET"]),
    Route("/api/coursera/courses", capi(lambda c: save_course(c)), methods=["POST"]),
    Route("/api/coursera/courses/{pk:int}", capi(lambda c: save_course(c, int(c.params["pk"]))), methods=["PUT"]),
    Route("/api/coursera/courses/{pk:int}", capi(delete_course), methods=["DELETE"]),
    Route("/api/coursera/specs", capi(list_specs), methods=["GET"]),
    Route("/api/coursera/specs", capi(lambda c: save_spec(c)), methods=["POST"]),
    Route("/api/coursera/specs/{pk:int}", capi(lambda c: save_spec(c, int(c.params["pk"]))), methods=["PUT"]),
    Route("/api/coursera/specs/{pk:int}", capi(delete_spec), methods=["DELETE"]),
    Route("/api/coursera/specs/{pk:int}/snapshots", capi(save_snapshot), methods=["POST"]),
    Route("/api/coursera/snapshots/{id:int}", capi(delete_snapshot), methods=["DELETE"]),
    Route("/api/coursera/pdf/analyze", capi(pdf_analyze), methods=["POST"]),
    Route("/api/coursera/pdf/import", capi(pdf_import), methods=["POST"]),
    Route("/api/coursera/pdf/uploads", capi(pdf_uploads), methods=["GET"]),
    Route("/api/coursera/import", capi(run_import), methods=["POST"]),
    Route("/api/coursera/settings", capi(get_settings), methods=["GET"]),
    Route("/api/coursera/settings", capi(put_settings), methods=["PUT"]),
    Route("/api/coursera/export.csv", capi(export_weekly), methods=["GET"]),
]
