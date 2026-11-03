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
s, acc = call("GET", "/api/accounts", token=T); check("accounts list (Coursera is the only module)", s == 200 and len(acc["accounts"]) == 1 and set(acc["modules"]) == {"coursera"}, acc.get("modules"))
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
check("effective permissions returned", mt["user"]["perms"] == {"coursera": {"level": "none", "download": False}}, mt["user"]["perms"])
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
s, sysinfo = call("GET", "/api/admin/system", token=T); check("system info", s == 200 and sysinfo["counts"]["cs_courses"] == 18 and sysinfo["counts"]["cs_weekly"] == 1123 and sysinfo["counts"]["cs_specs"] == 9 and sysinfo["counts"]["cs_reports"] == 2, sysinfo)
print("\n%d failure(s)" % len(fails), fails)
sys.exit(1 if fails else 0)
