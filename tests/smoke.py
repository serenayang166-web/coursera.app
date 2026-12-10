"""End-to-end API smoke test. Usage: python tests/smoke.py http://127.0.0.1:8099 <admin_password>"""
import json
import os
import uuid
import sys
import urllib.error
import urllib.request

BASE, ADMIN_PW = sys.argv[1], sys.argv[2]
fails = []


def call(method, path, body=None, token=None, raw=False, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json", **(headers or {})}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req) as r:
            txt = r.read()
            return r.status, (txt if raw else json.loads(txt or b"{}"))
    except urllib.error.HTTPError as e:
        txt = e.read()
        try:
            return e.code, json.loads(txt)
        except Exception:
            return e.code, txt


def multipart(path, files, fields, token, method="POST"):
    boundary = uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode()
    for key, name, content in files:
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n" % (boundary, key, name)).encode() + content + b"\r\n"
    body += ("--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(BASE + path, data=body, method=method, headers={"Content-Type": "multipart/form-data; boundary=" + boundary, "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (" " + str(extra) if not cond else ""))
    if not cond:
        fails.append(name)


s, r = call("GET", "/api/health"); check("health", s == 200)
s, r = call("GET", "/api/coursera/data"); check("auth required", s == 401)
s, r = call("POST", "/api/auth/login", {"username": "admin", "password": "wrong"}); check("bad login 401", s == 401)
s, r = call("POST", "/api/auth/login", {"username": "admin", "password": ADMIN_PW}); check("admin login", s == 200, r)
T = r["token"]
s, r = call("GET", "/api/auth/me", token=T); check("me", s == 200 and r["user"]["role"] == "admin")

# ---- Coursera (real bundled data: 18 CSA courses)
s, m = call("GET", "/api/coursera/data?kind=courses", token=T); check("data 200", s == 200, m)
check("18 tracked courses", len(m["entities"]) == 18, len(m["entities"]))
check("weeks from 2025-05-19", m["dates"][0] == "2025-05-19" and m["dates"][-1] == "2026-10-12", (m["dates"][0], m["dates"][-1]))
ess = [e for e in m["entities"] if e["name"] == "Cyber Security: Essentials"][0]
i = m["dates"].index("2026-07-27")
check("Essentials cumulative enrolments", ess["cum"]["enrollments"][i] == 5276, ess["cum"]["enrollments"][i])
check("cumulative never decreases", all(all(b2 >= a2 for a2, b2 in zip([x for x in e["cum"]["enrollments"] if x is not None], [x for x in e["cum"]["enrollments"] if x is not None][1:])) for e in m["entities"]))
check("new course starts later", [e for e in m["entities"] if e["name"].startswith("Adversarial")][0]["first_date"] == "2026-05-11")
check("domain values as percent", 1 < (ess["domain"]["conversion"][i] or 0) < 60, ess["domain"]["conversion"][i])
s, sp = call("GET", "/api/coursera/data?kind=specs", token=T)
check("real specialisations seeded without figures", s == 200 and len(sp["entities"]) == 9 and not any(e["is_demo"] for e in sp["entities"]) and sp["dates"] == []
      and "AI-Powered Cybersecurity" in [e["name"] for e in sp["entities"]], [e["name"] for e in sp.get("entities", [])])
s, ins = call("GET", "/api/coursera/insights?kind=courses", token=T); check("insights (rules)", s == 200 and ins["method"] == "rules" and len(ins["insights"]) >= 4, ins)
s, x = call("POST", "/api/coursera/insights/generate?kind=courses", token=T); check("AI insights needs key", s == 400)
s, cl = call("GET", "/api/coursera/courses", token=T); check("courses list", len(cl) == 18)
s, nc = call("POST", "/api/coursera/courses", {"course_id": "TEST123", "name": "Test Course"}, token=T); check("create course", s == 200, nc)
s, dup = call("POST", "/api/coursera/courses", {"course_id": "TEST123", "name": "Dup"}, token=T); check("dup course 409", s == 409)
s, x = call("DELETE", "/api/coursera/courses/%d" % nc["id"], token=T); check("delete course", s == 200)
s, csv_ = call("GET", "/api/coursera/export.csv", token=T, raw=True); check("export csv", s == 200 and b"Cumulative Enrollments" in csv_)
# specialisation PDF flow: upload -> assign specialisation -> analyse -> import
SPEC_PDF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "specialization_overview_dashboard.pdf")
pdf_bytes = open(SPEC_PDF, "rb").read()
spec_id = {e["name"]: e["id"] for e in sp["entities"]}
aip = spec_id["AI-Powered Cybersecurity"]
s, an = multipart("/api/coursera/pdf/analyze", [("files", "dashboard.pdf", pdf_bytes)], {"assign": json.dumps([aip])}, T)
r0 = an["rows"][0] if s == 200 else {}
check("pdf analyse reads the four tiles", s == 200 and (r0["visitors"], r0["enrollments"], r0["starters"], r0["completions"]) == (9193, 1436, 248, 126) and r0["spec_pk"] == aip, an)
check("pdf analyse: date = upload date, PDF date as hint", r0.get("pdf_last_updated") == "2026-10-20" and len(r0.get("snapshot_date", "")) == 10, r0)
s, x = multipart("/api/coursera/pdf/analyze", [("files", "a.pdf", pdf_bytes), ("files", "b.pdf", pdf_bytes)], {"assign": json.dumps([aip])}, T); check("every PDF needs a specialisation", s == 400, x)
s, x = multipart("/api/coursera/pdf/analyze", [("files", "a.pdf", pdf_bytes)], {"assign": json.dumps([999999])}, T); check("unknown specialisation rejected", s == 400, x)
s, x = multipart("/api/coursera/pdf/analyze", [("files", "notes.txt", b"hello")], {"assign": json.dumps([aip])}, T); check("non-PDF rejected", s == 400, x)
earlier = dict(r0, snapshot_date="2026-09-01", visitors=8000, enrollments=1200, starters=200, completions=100, upload_id=None)
s, x = call("POST", "/api/coursera/pdf/import", {"rows": [earlier, r0]}, token=T); check("pdf import", s == 200 and x["saved"] == 2, x)
s, x = call("POST", "/api/coursera/pdf/import", {"rows": [r0]}, token=T); check("re-import same date overwrites", s == 200 and x["saved"] == 1)
s, sp = call("GET", "/api/coursera/data?kind=specs", token=T)
ai_e = [e for e in sp["entities"] if e["id"] == aip][0]
check("specs timeline follows upload dates", sp["dates"] == ["2026-09-01", r0["snapshot_date"]] and ai_e["cum"]["enrollments"] == [1200, 1436] and ai_e["cum"]["completions"][-1] == 126, sp["dates"])
s, ups = call("GET", "/api/coursera/pdf/uploads", token=T); check("pdf history", s == 200 and ups[0]["status"] == "imported")
s, x = call("POST", "/api/coursera/pdf/import", {"rows": [dict(r0, enrollments=None)]}, token=T); check("import needs enrolled", s == 400, x)
s, ns = call("POST", "/api/coursera/specs", {"name": "Test Spec"}, token=T); check("create spec", s == 200, ns)
s, x = call("POST", "/api/coursera/specs/%d/snapshots" % ns["id"], {"snapshot_date": "2026-09-01", "visitors": 1000, "enrollments": 200, "starters": 150, "completions": 40}, token=T); check("manual snapshot", s == 200, x)
s, x = call("POST", "/api/coursera/specs/%d/snapshots" % ns["id"], {"snapshot_date": "2026-09-01", "visitors": 1000}, token=T); check("snapshot needs enrolments", s == 400)
s, x = call("DELETE", "/api/coursera/specs/%d" % ns["id"], token=T); check("delete spec", s == 200)

# ---- Accounts & permissions (admin-only module)
s, sl = call("GET", "/api/staff", token=T); check("people list", s == 200 and len(sl) == 1)
s, acc = call("GET", "/api/accounts", token=T); check("accounts list (Coursera, ProLearn, Virtual Cyber Range modules)", s == 200 and len(acc["accounts"]) == 1 and set(acc["modules"]) == {"coursera", "prolearn", "vcr"}, acc.get("modules"))
s, x = call("POST", "/api/accounts", {"name": "New Person", "role": "member"}, token=T); check("email required", s == 400)
s, x = call("POST", "/api/accounts", {"name": "New Person", "email": "new.person@example.edu", "role": "member", "password": "weak"}, token=T); check("weak password rejected", s == 400)
s, ns = call("POST", "/api/accounts", {"name": "New Person", "email": "new.person@example.edu", "role": "member", "title": "Analyst",
                                       "permissions": {"coursera": {"level": "none"}}}, token=T)
check("create account with generated password", s == 200 and ns["username"] == "new.person" and len(ns["temp_password"] or "") == 16, ns)
s, x = call("POST", "/api/accounts", {"name": "Old Module", "email": "old@example.edu", "permissions": {"pm": {"level": "view"}}}, token=T); check("removed modules rejected", s == 400)
s, x = call("POST", "/api/accounts", {"name": "Someone Else", "email": "NEW.PERSON@example.edu"}, token=T); check("duplicate email 409", s == 409)
s, x = call("POST", "/api/accounts", {"name": "Someone Else", "email": "else@example.edu", "username": "new.person"}, token=T); check("duplicate username 409", s == 409)
s, x = call("POST", "/api/accounts", {"name": "Bad Perms", "email": "bad@example.edu", "permissions": {"coursera": {"level": "manage"}}}, token=T); check("invalid level rejected", s == 400)
s, mt = call("POST", "/api/auth/login", {"username": "new.person", "password": ns["temp_password"]}); check("member login", s == 200 and mt["user"]["must_change_password"])
check("effective permissions returned", mt["user"]["perms"] == {"coursera": {"level": "none", "download": False}, "prolearn": {"level": "none", "download": False}, "vcr": {"level": "none", "download": False}}, mt["user"]["perms"])
MT = mt["token"]
s, x = call("GET", "/api/coursera/data?kind=courses", token=MT); check("no Coursera access -> 403", s == 403)
s, x = call("GET", "/api/accounts", token=MT); check("accounts module admin-only", s == 403)
for path in ("/api/pm/overview", "/api/kb/home", "/api/pm/my-tasks"):
    s, x = call("GET", path, token=T); check("removed endpoint %s -> 404" % path, s == 404)
s, x = call("POST", "/api/auth/change-password", {"current": ns["temp_password"], "new": "EvenStronger456", "email": "bad-email"}, token=MT); check("first sign-in needs valid email", s == 400)
s, cp = call("POST", "/api/auth/change-password", {"current": ns["temp_password"], "new": "EvenStronger456", "email": "np@example.edu"}, token=MT)
check("first sign-in: password + email", s == 200 and cp["user"]["email"] == "np@example.edu" and not cp["user"]["must_change_password"], cp)
s, x = call("GET", "/api/auth/me", token=MT); check("old session ended after password change", s == 401)
MT = cp["token"]
upd = {"name": "New Person", "email": "np@example.edu", "username": "new.person", "role": "member", "status": "active",
       "permissions": {"coursera": {"level": "view", "download": True}}}
s, x = call("PUT", "/api/accounts/%d" % ns["id"], upd, token=T); check("admin changes permissions", s == 200)
s, x = call("GET", "/api/auth/me", token=MT); check("permission change ends sessions", s == 401)
s, mt = call("POST", "/api/auth/login", {"username": "np@example.edu", "password": "EvenStronger456"}); check("login with email", s == 200 and mt["user"]["perms"]["coursera"] == {"level": "view", "download": True})
MT = mt["token"]
s, x = call("GET", "/api/coursera/export.csv", token=MT, raw=True); check("coursera download granted", s == 200)
s, x = call("POST", "/api/coursera/report/generate", {"course_date": "2026-06-22", "prev_date": "2026-05-11"}, token=MT); check("report needs Coursera edit", s == 403)
s, x = call("POST", "/api/accounts/%d/sign-out" % ns["id"], token=T); s2, y = call("GET", "/api/auth/me", token=MT); check("sign out everywhere", s == 200 and s2 == 401)
s, rp = call("POST", "/api/accounts/%d/reset-password" % ns["id"], token=T); check("reset password", s == 200 and len(rp["temp_password"]) == 16)
s, x = call("POST", "/api/auth/login", {"username": "new.person", "password": "EvenStronger456"}); check("old password no longer works", s == 401)
s, x = call("POST", "/api/accounts/%d/remove-login" % ns["id"], token=T); s2, y = call("POST", "/api/auth/login", {"username": "new.person", "password": rp["temp_password"]})
check("remove sign-in", s == 200 and s2 == 401)
s, x = call("PUT", "/api/accounts/%d" % sl[0]["id"], {"name": "Administrator", "email": "admin@example.edu", "username": "admin", "role": "member", "status": "active"}, token=T)
check("cannot demote self / last admin", s == 400, x)
s, au = call("GET", "/api/accounts/audit", token=T)
acts = {r["action"] for r in au}; check("audit log records security events", {"account_created", "login", "login_failed", "password_changed", "account_updated", "password_reset", "signed_out", "login_removed"} <= acts, acts)
# a viewer without the download right
s, vw = call("POST", "/api/accounts", {"name": "View Only", "email": "viewer@example.edu", "role": "member", "password": "ViewerPass123",
                                       "permissions": {"coursera": {"level": "view", "download": False}}}, token=T)
s, vl = call("POST", "/api/auth/login", {"username": vw["username"], "password": "ViewerPass123"}); VT = vl["token"]

# ---- Executive report (Word + PDF stored with the report)
import io, zipfile
s, ro = call("GET", "/api/coursera/report/options", token=T); check("report options", s == 200 and ro["defaults"]["course_date"] == "2026-10-12" and ro["history"] == [])
body = {"course_date": "2026-06-22", "prev_date": "2026-05-11", "spec_date": None}
s, rp = call("POST", "/api/coursera/report/preview", body, token=T); check("report preview", s == 200 and rp["kpis"][1][2] == "32,491" and rp["top_completion"][0][1] == "Incident Response – Theory to Practice", rp.get("kpis"))
s, rs = call("POST", "/api/coursera/report/preview", dict(body, spec_date=r0["snapshot_date"], spec_prev_date="2026-09-01"), token=T)
aisec = [z for z in rs.get("specs", []) if z["name"] == "AI-Powered Cybersecurity"]
check("report specialisation section", s == 200 and len(rs["specs"]) == 1 and aisec and aisec[0]["title"] == "AI-Powered Cybersecurity Specialisation"
      and aisec[0]["rows"][1] == ["Enrolled In Specialization", "1,200", "1,436", "+236"] and aisec[0]["rows"][5][2] == "8.8%", rs.get("specs"))
check("report narrative", rp["summary"][0].startswith("The Coursera Cyber Skills Academy continued to demonstrate strong growth") and len(rp["new_courses"]) == 3)
s, x = call("POST", "/api/coursera/report/preview", {"course_date": "2026-05-11", "prev_date": "2026-06-22"}, token=T); check("report date order validated", s == 400)
s, g1 = call("POST", "/api/coursera/report/generate", body, token=T); check("report generated", s == 200 and g1["docx_name"].endswith("2026-06-22.docx") and g1["pdf_name"].endswith(".pdf"), g1)
s, g2 = call("POST", "/api/coursera/report/generate", body, token=T); check("regenerating the same date overwrites", g2["docx_file_id"] == g1["docx_file_id"] and g2["pdf_file_id"] == g1["pdf_file_id"])
s, ro = call("GET", "/api/coursera/report/options", token=T); check("report history lists the date once", len(ro["history"]) == 1 and ro["history"][0]["pdf_name"] == g1["pdf_name"], ro["history"])
s, pdfb = call("GET", "/api/coursera/report/files/%d" % g1["pdf_file_id"], token=T, raw=True); check("PDF is valid", s == 200 and pdfb[:5] == b"%PDF-")
s, docb = call("GET", "/api/coursera/report/files/%d" % g1["docx_file_id"], token=T, raw=True)
check("Word report readable", s == 200 and b"Executive Summary" in zipfile.ZipFile(io.BytesIO(docb)).read("word/document.xml"))
s, x = call("GET", "/api/coursera/report/files/%d" % g1["pdf_file_id"], token=VT, raw=True); check("report download needs the download right", s == 403)
s, x = call("DELETE", "/api/coursera/report/%d" % g2["id"], token=VT); check("viewer cannot delete reports", s == 403)
s, g3 = call("POST", "/api/coursera/report/generate", dict(body, course_date="2026-06-29"), token=T); check("second report date", s == 200 and g3["pdf_file_id"] != g1["pdf_file_id"])
s, x = call("DELETE", "/api/coursera/report/%d" % g3["id"], token=T); check("delete report", s == 200)
s, x = call("GET", "/api/coursera/report/files/%d" % g3["pdf_file_id"], token=T, raw=True); check("deleted report files are gone", s == 404)
s, x = call("DELETE", "/api/accounts/%d" % ns["id"], token=T); check("delete account", s == 200)


# ---- ProLearn Monitoring (synthetic Moodle exports; no real student data in the repository)
import csv as _csv, openpyxl as _xl
PL_MODS = ["Cloud ML &amp; Botnet Defense", "SCADA Grid Anomalies", "Trojan Backdoor Audits", "Evasion Attacks &amp; Controls", "AI Ethics &amp; Bias Audits", "Agent Red-Teaming &amp; Guardrails"]
def pl_participants(people, roles=False):
    wb = _xl.Workbook(); ws = wb.active
    ws.append(["First name", "Last name", "Email address"] + (["Roles"] if roles else []) + ["Groups"])
    for x in people:
        ws.append([x[0], x[1], x[2]] + ([x[3]] if roles else []) + [None])
    b = io.BytesIO(); wb.save(b); return b.getvalue()
def pl_completion(rows):
    b = io.StringIO(); w = _csv.writer(b); hdr = ["ID", "Name", "Email address"]
    for mname in PL_MODS:
        hdr += [mname, mname + " - Completion date"]
    w.writerow(hdr + ["Course complete"])
    for i, (name, email, done) in enumerate(rows):
        r = [5000 + i, name, email]
        for j in range(len(PL_MODS)):
            r += (["Completed", done[j]] if j < len(done) and done[j] else ["Not completed", ""])
        w.writerow(r + [""])
    return b.getvalue().encode()
PL_STAFF = [("Tina", "Teacher", "tina.teacher@example.edu"), ("Mark", "Manager", "mark.manager@example.edu")]
PL_S = [("Alice", "Nguyen", "alice@example.com"), ("Bao", "Tran", "bao@example.com"), ("Chloe", "Smith", "chloe@example.com"), ("Dev", "Patel", "dev@example.com")]
D1, D2 = "Monday, 30 November 2026, 10:15 AM", "Friday, 4 December 2026, 2:40 PM"
p1 = pl_participants(PL_STAFF + PL_S + [("Test", "Student", "test.student@example.edu")])
c1 = pl_completion([("Alice Nguyen", "alice@example.com", [D1] * 6), ("Bao Tran", "bao@example.com", [D1, D1]), ("Chloe Smith", "chloe@example.com", []),
                    ("Dev Patel", "dev@example.com", []), ("Test Student", "test.student@example.edu", [])])
F1 = [("participants", "courseid_1005_participants.xlsx", p1), ("completion", "completion-ai_security_ext-20261201_0900-comma_separated.csv", c1)]
s, x = call("GET", "/api/prolearn/overview", token=T); check("prolearn overview (empty)", s == 200 and x["courses"] == [] and x["totals"]["enrolled"] == 0, x)
s, x = call("POST", "/api/prolearn/courses", {"name": ""}, token=T); check("course name required", s == 400)
s, x = call("POST", "/api/prolearn/courses", {"name": "X", "moodle_id": "abc"}, token=T); check("moodle id must be numeric", s == 400)
s, pc = call("POST", "/api/prolearn/courses", {"name": "AI Security Extension", "launch_date": "2026-11-20"}, token=T); check("create prolearn course", s == 200, pc)
s, x = call("POST", "/api/prolearn/courses", {"name": "ai security extension"}, token=T); check("duplicate course name 409", s == 409)
s, x = multipart("/api/prolearn/upload/check", F1[:1], {"course_pk": pc["id"]}, T); check("both files required", s == 400, x)
s, x = multipart("/api/prolearn/upload/check", F1, {}, T); check("course required", s == 400, x)
s, ck = multipart("/api/prolearn/upload/check", F1, {"course_pk": pc["id"]}, T)
S = ck.get("summary", {})
check("cross-check: students = participants also in completion report", s == 200 and S.get("enrolled") == 5 and S.get("staff") == 2 and ck["date"] == "2026-12-01" and ck["date_source"] == "file name", ck)
check("cross-check: statuses", (S.get("completed"), S.get("in_progress"), S.get("not_started")) == (1, 1, 3) and ck["modules"][0] == "Cloud ML & Botnet Defense" and len(ck["modules"]) == 6, S)
check("cross-check: no-roles warning", any("no Roles column" in w for w in ck["warnings"]), ck["warnings"])
s, x = call("GET", "/api/prolearn/courses/%d" % pc["id"], token=T); check("check saves nothing", s == 200 and x["current"] is None and x["uploads"] == 0)
s, im = multipart("/api/prolearn/upload/import", F1, {"course_pk": pc["id"]}, T); check("import snapshot 1", s == 200 and im["summary"]["enrolled"] == 5 and not im["replaced"], im)
s, d = call("GET", "/api/prolearn/courses/%d" % pc["id"], token=T)
check("moodle id and short name filled from file names", d["moodle_id"] == "1005" and d["short_name"] == "ai_security_ext", (d["moodle_id"], d["short_name"]))
done = [p for p in d["current"]["students"] if p["status"] == "completed"]
check("completed student with date", len(done) == 1 and done[0]["email"] == "alice@example.com" and done[0]["completed_at"] == "2026-11-30T10:15:00" and done[0]["days_since_completed"] >= 0, done)
check("module counts", [m["done"] for m in d["current"]["module_counts"]] == [2, 2, 1, 1, 1, 1], d["current"]["module_counts"])
check("staff listed as not counted", sorted(p["email"] for p in d["current"]["not_counted"]) == ["mark.manager@example.edu", "tina.teacher@example.edu"])
# wrong course: file from another Moodle course id
s, x = multipart("/api/prolearn/upload/check", [("participants", "courseid_2000_participants.xlsx", p1), F1[1]], {"course_pk": pc["id"]}, T)
check("participants from another Moodle course blocked", s == 200 and any("Moodle course 2000" in e for e in x["errors"]), x.get("errors"))
s, x = multipart("/api/prolearn/upload/import", [("participants", "courseid_2000_participants.xlsx", p1), F1[1]], {"course_pk": pc["id"]}, T); check("import refused with errors", s == 400, x)
other = pl_completion([("Zed Zero", "zed@example.com", [])])
s, x = multipart("/api/prolearn/upload/check", [F1[0], ("completion", "completion-other-20261201_0900.csv", other)], {"course_pk": pc["id"]}, T)
check("files from different courses detected", any("different courses" in e for e in x.get("errors", [])), x.get("errors"))
s, x = multipart("/api/prolearn/upload/check", [("participants", "p.csv", b"Name,Phone\nA,1\n"), F1[1]], {"course_pk": pc["id"]}, T); check("participants without email column rejected", s == 400, x)
s, x = multipart("/api/prolearn/upload/check", F1, {"course_pk": pc["id"], "snapshot_date": "2099-01-01"}, T); check("future snapshot date rejected", s == 400, x)
# snapshot 2: Roles column, 2 new students, Dev left, Bao completed, Chloe started
p2 = pl_participants([(a, b, c, "Manager") for a, b, c in PL_STAFF] + [(a, b, c, "Student") for a, b, c in PL_S if c != "dev@example.com"]
                     + [("Ella", "Wong", "ella@example.com", "Student"), ("Farah", "Khan", "farah@example.com", "Student"), ("Test", "Student", "test.student@example.edu", "Student")], roles=True)
c2 = pl_completion([("Alice Nguyen", "alice@example.com", [D1] * 6), ("Bao Tran", "bao@example.com", [D1, D1, D2, D2, D2, D2]), ("Chloe Smith", "chloe@example.com", [D2, D2, D2]),
                    ("Ella Wong", "ella@example.com", [D2]), ("Farah Khan", "farah@example.com", []), ("Test Student", "test.student@example.edu", []),
                    ("Dev Patel", "dev@example.com", [])])
F2 = [("participants", "courseid_1005_participants.xlsx", p2), ("completion", "completion-ai_security_ext-20261207_1000-comma_separated.csv", c2)]
s, ck2 = multipart("/api/prolearn/upload/check", F2, {"course_pk": pc["id"]}, T)
check("roles column used; completion-only person flagged", s == 200 and ck2["has_roles"] and ck2["summary"]["enrolled"] == 6 and ck2["summary"]["completion_only"] == 1
      and any("not in the participants list" in w for w in ck2["warnings"]), ck2.get("summary"))
s, im2 = multipart("/api/prolearn/upload/import", F2, {"course_pk": pc["id"]}, T); check("import snapshot 2", s == 200 and im2["date"] == "2026-12-07", im2)
s, d = call("GET", "/api/prolearn/courses/%d" % pc["id"], token=T)
ch = d["current"]["changes"]
check("growth since previous upload", d["latest"]["delta"] == 1 and d["latest"]["new"] == 2 and d["latest"]["left"] == 1 and d["previous"]["enrolled"] == 5, d["latest"])
check("change lists", sorted(p["email"] for p in ch["new"]) == ["ella@example.com", "farah@example.com"] and [p["email"] for p in ch["left"]] == ["dev@example.com"]
      and [p["email"] for p in ch["newly_completed"]] == ["bao@example.com"], ch)
st2 = d["current"]["summary"]
check("snapshot 2 statuses", (st2["completed"], st2["in_progress"], st2["not_started"]) == (2, 2, 2), st2)
s, old = call("GET", "/api/prolearn/courses/%d?snapshot=%d" % (pc["id"], d["snapshots"][1]["id"]), token=T); check("view an earlier snapshot", s == 200 and old["current"]["date"] == "2026-12-01" and old["current"]["summary"]["enrolled"] == 5)
# exclude the test account: applies to every snapshot
s, x = call("PUT", "/api/prolearn/roles", {"email": "Test.Student@example.edu", "role": "exclude", "note": "test account"}, token=T); check("exclude test account", s == 200)
s, x = call("PUT", "/api/prolearn/roles", {"email": "x@example.com", "role": "boss"}, token=T); check("invalid role rejected", s == 400)
s, d = call("GET", "/api/prolearn/courses/%d" % pc["id"], token=T)
check("exclusion applied to all snapshots", d["latest"]["enrolled"] == 5 and d["previous"]["enrolled"] == 4 and d["current"]["summary"]["excluded"] == 1, (d["latest"], d["previous"]))
s, rl = call("GET", "/api/prolearn/roles", token=T); check("roles list", s == 200 and rl[0]["email"] == "test.student@example.edu" and rl[0]["full_name"] == "Test Student", rl)
# re-import the same date replaces it
s, x = multipart("/api/prolearn/upload/import", F2, {"course_pk": pc["id"]}, T); check("same date replaces", s == 200 and x["replaced"], x)
s, ov = call("GET", "/api/prolearn/overview", token=T)
check("overview totals", ov["totals"]["enrolled"] == 5 and ov["totals"]["completed"] == 2 and ov["totals"]["delta"] == 1 and ov["dates"] == ["2026-12-01", "2026-12-07"]
      and ov["courses"][0]["line"] == [4, 5], ov["totals"])
s, pc2 = call("POST", "/api/prolearn/courses", {"name": "DevSecOps Extension"}, token=T)
s, ov = call("GET", "/api/prolearn/overview", token=T); check("course without uploads in overview", s == 200 and ov["totals"]["courses"] == 2 and ov["totals"]["courses_with_data"] == 1)
s, csvb = call("GET", "/api/prolearn/courses/%d/export.csv?list=completed" % pc["id"], token=T, raw=True)
check("export completed students", s == 200 and csvb.count(b"\n") == 3 and b"alice@example.com" in csvb and b"Cloud ML & Botnet Defense" in csvb, csvb[:300])
# permissions: staff default none; view without download; manager default view + download
s, pv = call("POST", "/api/accounts", {"name": "PL Viewer", "email": "pl.viewer@example.edu", "role": "member", "password": "ViewerPass123",
                                       "permissions": {"prolearn": {"level": "view", "download": False}}}, token=T)
s, pvl = call("POST", "/api/auth/login", {"username": pv["username"], "password": "ViewerPass123"}); PVT = pvl["token"]
s, x = call("GET", "/api/prolearn/overview", token=VT); check("staff default: no ProLearn access", s == 403)
s, x = call("GET", "/api/prolearn/overview", token=PVT); check("viewer sees ProLearn", s == 200)
s, x = call("GET", "/api/prolearn/courses/%d/export.csv" % pc["id"], token=PVT, raw=True); check("viewer cannot export without download right", s == 403)
s, x = multipart("/api/prolearn/upload/import", F2, {"course_pk": pc["id"]}, PVT); check("viewer cannot upload", s == 403)
s, x = call("PUT", "/api/prolearn/roles", {"email": "a@example.com", "role": "staff"}, token=PVT); check("viewer cannot set roles", s == 403)
s, x = call("POST", "/api/prolearn/courses", {"name": "Nope"}, token=PVT); check("viewer cannot create courses", s == 403)
s, mg = call("POST", "/api/accounts", {"name": "PL Manager", "email": "pl.manager@example.edu", "role": "manager", "password": "ManagerPass123"}, token=T)
s, mgl = call("POST", "/api/auth/login", {"username": mg["username"], "password": "ManagerPass123"})
check("manager default: ProLearn view + download", mgl["user"]["perms"]["prolearn"] == {"level": "view", "download": True}, mgl["user"]["perms"])
s, x = call("GET", "/api/prolearn/courses/%d/export.csv" % pc["id"], token=mgl["token"], raw=True); check("manager can export", s == 200)
# deleting
sid = d["snapshots"][-1]["id"]
s, x = call("DELETE", "/api/prolearn/snapshots/%d" % sid, token=T); check("delete an upload", s == 200)
s, d = call("GET", "/api/prolearn/courses/%d" % pc["id"], token=T); check("other upload kept", d["uploads"] == 1 and d["current"]["date"] == "2026-12-07")
s, x = call("DELETE", "/api/prolearn/courses/%d" % pc2["id"], token=T); check("delete course", s == 200)
s, x = call("PUT", "/api/prolearn/roles", {"email": "test.student@example.edu", "role": "auto"}, token=T); s, rl = call("GET", "/api/prolearn/roles", token=T); check("role back to automatic", rl == [])


# ---- Virtual Cyber Range (webhook + API pull + CSV). The server must run with CSA_WEBHOOK_SECRET, and for the pull
# tests CSA_API_URL=http://127.0.0.1:<CSA_MOCK_PORT>/api/v1 and CSA_API_TOKEN=<CSA_MOCK_TOKEN>.
import hashlib, hmac, threading, time as _time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
WH_SECRET = os.environ.get("CSA_WEBHOOK_SECRET", "test-webhook-secret")
def hook(payload, secret=WH_SECRET, ts=None, sig=None):
    body = json.dumps(payload).encode(); ts = str(int(_time.time()) if ts is None else ts)
    sig = sig or "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return call("POST", "/api/vcr/webhook", raw=False, headers={"X-CSA-Timestamp": ts, "X-CSA-Signature": sig}, body=payload)
s, x = hook({"event": "registration.created", "data": {"id": "u1", "first_name": "Ana", "last_name": "Lopez", "email": "ana@uni.edu.au", "role": "Student",
                                                        "marketing_opt_in": True, "utm_source": "linkedin", "utm_campaign": "launch", "country": "au", "registered_at": "2026-11-02T01:00:00Z"}})
check("webhook: sign-up created", s == 200 and x["created"] == 1, x)
s, x = hook({"event": "registration.created", "data": {"email": "x@y.com"}}, secret="wrong"); check("webhook: bad signature 401", s == 401, x)
s, x = hook({"event": "registration.created", "data": {"email": "x@y.com"}}, ts=int(_time.time()) - 3600); check("webhook: stale timestamp 401", s == 401, x)
s, x = call("POST", "/api/vcr/webhook", {"email": "x@y.com"}); check("webhook: unsigned 401", s == 401, x)
s, x = hook({"event": "simulation.completed", "data": {"id": "u1", "simulation": {"started_at": "2026-11-02T01:05:00Z", "completed_at": "2026-11-03T09:00:00Z",
                                                                                 "facilities_secured": 6, "facilities_total": 6, "badge_sent_at": "2026-11-03T09:01:00Z"}}})
check("webhook: progress event by CSA id updates", s == 200 and x["updated"] == 1 and x["created"] == 0, x)
s, x = hook({"events": [{"data": {"email": "ben@gmail.com", "first_name": "Ben", "role": "Industry professional", "referrer": "https://www.google.com/search?q=x", "registered_at": "2026-11-20T03:00:00Z"}},
                        {"data": {"email": "cy@company.com.au", "first_name": "Cy", "role": "educator", "registered_at": "2026-12-01T03:00:00Z"}},
                        {"data": {"email": "not-an-email", "first_name": "Bad"}}]})
check("webhook: batch, bad row rejected", s == 200 and x["created"] == 2 and x["rejected"] == 1, x)
s, us = call("GET", "/api/vcr/users?sort=email&dir=asc", token=T)
ana = [u for u in us["rows"] if u["email"] == "ana@uni.edu.au"][0]
check("webhook data stored", us["total"] == 3 and ana["role"] == "student" and ana["source"] == "linkedin" and ana["country"] == "AU" and ana["email_type"] == "education"
      and ana["sim_completed_at"] == "2026-11-03T09:00:00Z" and ana["facilities_secured"] == 6 and ana["marketing_opt_in"] == 1, ana)
ben = [u for u in us["rows"] if u["email"] == "ben@gmail.com"][0]
check("source from referrer, personal email", ben["source"] == "google.com" and ben["email_type"] == "personal" and ben["role"] == "industry_professional", ben)
s, x = call("GET", "/api/vcr/users?role=educator", token=T); check("filter users by role", x["total"] == 1 and x["rows"][0]["email"] == "cy@company.com.au")
s, x = call("GET", "/api/vcr/users?q=ANA", token=T); check("search users", x["total"] == 1)
s, x = call("GET", "/api/vcr/users?status=completed", token=T); check("filter completed", x["total"] == 1)
# CSV import (dry run, then import; existing people are updated, not duplicated)
vcsv = b"first_name,last_name,email,role,registered_at,utm_source,marketing_opt_in\nAna,Lopez,ana@uni.edu.au,Student,2026-11-02 01:00:00,linkedin,yes\nDia,Kim,dia@agency.gov.au,Other,2026-12-05 10:00:00,,no\n,,,,,,\nEve,,bad-email,Student,2026-12-05,,\n"
s, x = multipart("/api/vcr/import", [("file", "csa_export.csv", vcsv)], {"dry_run": "1"}, T); check("csv dry run", s == 200 and x["usable"] == 2 and x["new"] == 1 and len(x["errors"]) == 1, x)
s, x = call("GET", "/api/vcr/users", token=T); check("dry run saves nothing", x["total"] == 3)
s, x = multipart("/api/vcr/import", [("file", "csa_export.csv", vcsv)], {"dry_run": "0"}, T); check("csv import", s == 200 and x["created"] == 1 and x["updated"] == 1, x)
s, x = call("GET", "/api/vcr/users?q=dia", token=T); check("government email type", x["rows"][0]["email_type"] == "government" and x["rows"][0]["marketing_opt_in"] == 0, x["rows"])
s, st = call("GET", "/api/vcr/stats", token=T); check("stats rows", s == 200 and len(st["rows"]) == 4 and st["columns"][0] == "registered_at", st.get("columns"))
# API pull against a mock of the csa.mq.edu.au Tracking API (/admin/visitors paged by nextBefore, /admin/course-interest)
mock_port = os.environ.get("CSA_MOCK_PORT")
if mock_port:
    seen = []
    def visitor(vid, email, created, **profile):
        return {"id": vid, "linkedUserId": None, "savedAt": profile.pop("savedAt", None), "createdAt": created, "lastSeenAt": profile.pop("lastSeenAt", created),
                "profile": ({"email": email, "marketingConsent": False, "privacyNoticeVersion": "2026-10", **profile} if email else None),
                "coursesClicked": [{"courseId": c, "clickedAt": created} for c in profile.pop("courses", [])] if email else []}
    VISITORS = {None: {"visitors": [visitor("v3", "pull2@example.org", "2026-10-03T02:00:00.000Z", firstName="Pull2", audience="student", institution="UNSW", studyLevel="Postgraduate",
                                            courses=["iam", "security-ai"], savedAt="2026-10-04T02:00:00.000Z"),
                                    visitor("v2", "pull1@example.org", "2026-10-02T02:00:00.000Z", firstName="Pull1", audience="industry_professional", industrySector="Finance", organisation="Big Bank")],
                       "nextBefore": "c2"},
                "c2": {"visitors": [visitor("v1", "Pull0@Example.org", "2026-10-01T02:00:00.000Z", firstName="Pull0", audience="educator", institution="TAFE NSW", marketingConsent=True),
                                    visitor("va", "ana@uni.edu.au", "2026-11-02T01:00:00.000Z", audience="student", institution="Macquarie University", studyLevel="Undergraduate"),
                                    visitor("anon", None, "2026-12-01T00:00:00.000Z")], "nextBefore": None}}
    INTEREST = {"counts": [{"courseId": "iam", "count": 12}, {"courseId": "security-ai", "count": 5}],
                "notifications": [{"courseId": "iam", "email": "Lee@x.edu.au", "createdAt": "2026-11-20T01:00:00.000Z", "firstName": "Lee", "lastName": "Wu", "audience": "student",
                                   "institution": "Macquarie University", "studyLevel": "Undergraduate", "marketingConsent": True, "privacyNoticeVersion": "2026-10"},
                                  {"courseId": "security-ai", "email": "lee@x.edu.au", "createdAt": "2026-11-21T01:00:00.000Z", "firstName": "Lee", "audience": "student", "marketingConsent": False},
                                  {"courseId": "iam", "email": "not-an-email"}]}
    class Mock(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path); q = parse_qs(u.query); seen.append((u.path, q))
            if self.headers.get("Authorization") != "Bearer " + os.environ.get("CSA_MOCK_TOKEN", "mock-token"):
                self.send_response(401); self.end_headers(); return
            if u.path == "/api/v1/admin/visitors":
                page = VISITORS[q.get("before", [None])[0]]
            elif u.path == "/api/v1/admin/course-interest":
                page = INTEREST
            else:
                self.send_response(404); self.end_headers(); return
            b = json.dumps(page).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", int(mock_port)), Mock); threading.Thread(target=srv.serve_forever, daemon=True).start()
    s, x = call("POST", "/api/vcr/sync", {}, token=T)
    check("pull: visitors over two pages", s == 200 and x["received"] == 5 and x["created"] == 3 and x["updated"] == 1, x)
    check("pull: pages follow nextBefore with limit=100", [p for p, q in seen if p.endswith("/visitors")] == ["/api/v1/admin/visitors"] * 2 and seen[1][1].get("before") == ["c2"] and seen[0][1].get("limit") == ["100"], seen)
    check("pull: course interest read", x["interest_received"] == 3 and x["interest_created"] == 2 and x["count_points"] == 2, x)
    s, x = call("GET", "/api/vcr/users?q=ana", token=T); a = x["rows"][0]
    check("pull updates existing person, keeps CSA id and other fields", a["institution"] == "Macquarie University" and a["study_level"] == "Undergraduate" and a["country"] == "AU" and a["source"] == "linkedin" and a["external_id"] == "u1", a)
    s, x = call("GET", "/api/vcr/users?q=pull0", token=T); p0 = x["rows"][0]
    check("visitor profile flattened (camelCase, email lower-cased)", p0["email"] == "pull0@example.org" and p0["role"] == "educator" and p0["institution"] == "TAFE NSW" and p0["marketing_opt_in"] == 1 and p0["registered_at"] == "2026-10-01T02:00:00Z", p0)
    s, x = call("GET", "/api/vcr/users?course=iam", token=T); check("filter users by course clicked", x["total"] == 1 and x["rows"][0]["email"] == "pull2@example.org" and x["rows"][0]["courses_clicked"] == ["iam", "security-ai"], x)
    s, x = call("GET", "/api/vcr/users?status=saved", token=T); check("filter saved progress", x["total"] == 1 and x["rows"][0]["saved_at"] == "2026-10-04T02:00:00Z", x)
    s, x = call("GET", "/api/vcr/users?institution=UNSW", token=T); check("filter by institution", x["total"] == 1)
    s, x = call("GET", "/api/vcr/users?q=big+bank", token=T); check("search organisation", x["total"] == 1 and x["rows"][0]["industry_sector"] == "Finance", x)
    s, st = call("GET", "/api/vcr/stats", token=T)
    check("stats carry new fields and course names", "courses" in st["columns"] and st["courses"] == {"iam": "IAM", "security-ai": "Security AI"} and len(st["rows"]) == 7, st.get("courses"))
    s, x = call("POST", "/api/vcr/sync", {}, token=T)
    check("pull again: nothing duplicated, unchanged counts not re-saved", s == 200 and x["created"] == 0 and x["updated"] == 4 and x["count_points"] == 0 and x["interest_created"] == 0 and x["interest_updated"] == 2, x)
    INTEREST["counts"][0]["count"] = 15
    s, x = call("POST", "/api/vcr/sync", {}, token=T); check("changed click count saved as a new point", x["count_points"] == 1, x)
    s, it = call("GET", "/api/vcr/interest", token=T); iam = [c for c in it["courses"] if c["course_id"] == "iam"][0]
    check("interest per course: clicks, change, people", s == 200 and iam["clicks"] == 15 and iam["clicks_change"] == 3 and iam["people"] == 1 and iam["opt_in"] == 1 and iam["name"] == "IAM", iam)
    check("interest people stored by course and email", len(it["people"]) == 2 and {p["email"] for p in it["people"]} == {"lee@x.edu.au"} and len(it["points"]) == 3, it["people"])
    s, x = call("PUT", "/api/vcr/courses", {"course_id": "security-ai", "name": "AI for Security"}, token=T); s2, it = call("GET", "/api/vcr/interest", token=T)
    check("rename a course", s == 200 and it["names"]["security-ai"] == "AI for Security", it["names"])
    s, x = call("GET", "/api/vcr/interest/export.csv?course=iam", token=mgl["token"], raw=True); check("manager can export register interest", s == 200 and b"lee@x.edu.au" in x and b"IAM" in x and x.count(b"\n") == 2, x[:300])
    s, x = call("PUT", "/api/vcr/courses", {"course_id": "iam", "name": "x"}, token=mgl["token"]); check("manager cannot rename courses", s == 403)
    s, x = call("GET", "/api/vcr/interest", token=VT); check("staff default: no register-interest access", s == 403)
    s, ig = call("GET", "/api/vcr/integration", token=T)
    check("integration status", ig["pull_configured"] and ig["webhook_configured"] and ig["last_pull"] and ig["log"][0]["kind"] == "pull" and ig["pull_url"].endswith("/api/v1") and ig["interest"] == 2, ig)
    os.environ["CSA_MOCK_TOKEN"] = "rotated"
    s, x = call("POST", "/api/vcr/sync", {}, token=T); check("pull: refused key reported", s == 502 and "CSA_API_TOKEN" in x.get("error", ""), x)
    os.environ["CSA_MOCK_TOKEN"] = "mock-token"
    srv.shutdown()
else:
    print("  (skipped API pull tests: set CSA_MOCK_PORT)")
# permissions + export + delete
s, x = call("GET", "/api/vcr/stats", token=VT); check("staff default: no VCR access", s == 403)
s, x = call("GET", "/api/vcr/users/export.csv", token=PVT, raw=True); check("no VCR access for ProLearn-only viewer", s == 403)
s, x = call("GET", "/api/vcr/users/export.csv?role=student", token=mgl["token"], raw=True); check("manager can export users", s == 200 and b"ana@uni.edu.au" in x and b"ben@gmail.com" not in x)
s, x = call("POST", "/api/vcr/import", {}, token=mgl["token"]); check("manager cannot import (view only)", s == 403)
s, x = call("DELETE", "/api/vcr/users/%d" % ben["id"], token=T); s2, y = call("GET", "/api/vcr/users", token=T); check("remove a person", s == 200 and y["total"] == (7 if mock_port else 4) - 1, y["total"])

# ---- Import (multipart) using the user's real yearly files
import uuid
def upload(path, fields, token, url="/api/coursera/import"):
    boundary = uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode()
    with open(path, "rb") as f:
        content = f.read()
    body += ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n" % (boundary, path.split("/")[-1])).encode() + content + ("\r\n--%s--\r\n" % boundary).encode()
    req = urllib.request.Request(BASE + url, data=body, method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=" + boundary, "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

full25, full26 = sys.argv[3], sys.argv[4]
s, x = call("POST", "/api/admin/demo", {"scope": "coursera", "action": "clear", "confirm": "nope"}, token=T); check("clear needs confirm", s == 400)
s, x = call("POST", "/api/admin/demo", {"scope": "coursera", "action": "clear", "confirm": "CONFIRM"}, token=T); check("clear coursera", s == 200, x)
s, m = call("GET", "/api/coursera/data?kind=courses", token=T); check("empty after clear", m["entities"] == [])
s, pv = upload(full25, {"dry_run": "1"}, T)
check("2025 preview finds 15 cyber courses", s == 200 and len(pv["plan"]["suggested"]) == 15 and len(pv["plan"]["other"]) > 20, (s, pv if s != 200 else len(pv["plan"]["suggested"])))
check("2025 preview rows", pv["rows_to_import"] == 434, pv["rows_to_import"])
s, d1 = upload(full25, {"dry_run": "0", "include_courses": json.dumps([c["course_id"] for c in pv["plan"]["suggested"]])}, T); check("2025 import", s == 200 and d1["courses_added"] == 15, d1)
s, pv2 = upload(full26, {"dry_run": "1"}, T)
check("2026 preview: 15 tracked + 3 new", len(pv2["plan"]["tracked"]) == 15 and len(pv2["plan"]["suggested"]) == 3, (len(pv2["plan"]["tracked"]), len(pv2["plan"]["suggested"])))
s, d2 = upload(full26, {"dry_run": "0", "include_courses": json.dumps([c["course_id"] for c in pv2["plan"]["tracked"] + pv2["plan"]["suggested"]])}, T); check("2026 import", s == 200 and d2["courses_added"] == 3, d2)
s, m = call("GET", "/api/coursera/data?kind=courses", token=T)
ess = [e for e in m["entities"] if e["name"] == "Cyber Security: Essentials"][0]
check("same result as bundled data", len(m["entities"]) == 18 and ess["cum"]["enrollments"][m["dates"].index("2026-07-27")] == 5276)
s, d3 = upload(full26, {"dry_run": "0"}, T); check("re-upload is idempotent", s == 200 and d3["courses_added"] == 0)
s, cl = call("GET", "/api/coursera/courses", token=T); check("no duplicate weeks", sum(c["weeks"] for c in cl) == 1123, sum(c["weeks"] for c in cl))
s, x = upload(sys.argv[0], {"dry_run": "1"}, T); check("bad file rejected", s == 400, x)
s, x = call("POST", "/api/admin/demo", {"scope": "coursera", "action": "clear", "confirm": "CONFIRM"}, token=T)
s, x = call("POST", "/api/admin/demo", {"scope": "coursera", "action": "load", "confirm": "CONFIRM"}, token=T); check("reload bundled data", s == 200, x)
s, sysinfo = call("GET", "/api/admin/system", token=T); check("system info", s == 200 and sysinfo["counts"]["cs_courses"] == 18 and sysinfo["counts"]["cs_weekly"] == 1123 and sysinfo["counts"]["cs_specs"] == 9 and sysinfo["counts"]["cs_reports"] == 2 and sysinfo["counts"]["pl_courses"] == 1, sysinfo)
print("\n%d failure(s)" % len(fails), fails)
sys.exit(1 if fails else 0)
