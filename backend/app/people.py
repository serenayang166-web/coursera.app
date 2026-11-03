"""Sign-in, the people list used by pickers, and the admin-only Account & Permission Management module."""
import json
import re

from starlette.routing import Route

from . import auth, permissions
from .core import ApiError, ROLES, api, clean_enum, clean_num, clean_text, now_iso

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLE_LABEL = {"admin": "Admin", "manager": "Manager", "member": "Staff"}


def audit(c, ctx, action, target=None, detail=None, actor=None):
    ip = ctx.request.client.host if ctx and ctx.request.client else None
    c.insert("audit_log", {"actor": actor or (ctx.actor if ctx and ctx.user else "system"), "action": action, "target": target,
                           "detail": (detail or "")[:500] or None, "ip": ip, "created_at": now_iso()})


def user_payload(u):
    return {"id": u["id"], "name": u["name"], "username": u["username"], "role": u["role"], "email": u.get("email"),
            "must_change_password": bool(u.get("must_change_password")), "perms": permissions.effective(u)}


# ============================================================ auth
def login(ctx):
    b = ctx.body
    username = (clean_text(b.get("username"), 120) or "").lower()
    password = b.get("password") or ""
    ip = ctx.request.client.host if ctx.request.client else "?"
    key = (ip, username)
    if auth.throttle.blocked(key):
        with ctx.db.tx() as c:
            audit(c, ctx, "login_blocked", username, "Too many failed attempts", actor=username or "?")
        raise ApiError("Too many failed attempts. Try again in 15 minutes.", 429)
    row = ctx.db.one("SELECT * FROM staff WHERE LOWER(username) = ? OR LOWER(email) = ?", (username, username))
    if not row or row["status"] != "active" or not auth.verify_password(password, row["password_hash"]):
        auth.throttle.fail(key)
        with ctx.db.tx() as c:
            audit(c, ctx, "login_failed", username, None, actor=username or "?")
        raise ApiError("Incorrect username or password.", 401)
    auth.throttle.clear(key)
    with ctx.db.tx() as c:
        c.ex("UPDATE staff SET last_login = ? WHERE id = ?", (now_iso(), row["id"]))
        audit(c, ctx, "login", row["username"], None, actor=row["name"])
    return {"token": auth.make_token(row), "user": user_payload(row)}


def me(ctx):
    return {"user": user_payload(ctx.user)}


def change_password(ctx):
    """Change own password; on first sign-in the user also confirms their email. Returns a fresh token."""
    b = ctx.body
    row = ctx.db.one("SELECT * FROM staff WHERE id = ?", (ctx.user["id"],))
    if not auth.verify_password(b.get("current") or "", row["password_hash"]):
        raise ApiError("Current password is incorrect.", 400)
    problem = auth.check_password_policy(b.get("new") or "")
    if problem:
        raise ApiError(problem)
    if b.get("new") == b.get("current"):
        raise ApiError("Choose a password different from the current one.")
    email = clean_text(b.get("email"), 200) if "email" in b else row["email"]
    if not email or not EMAIL_RE.match(email):
        raise ApiError("Please enter a valid email address.")
    with ctx.db.tx() as c:
        if c.one("SELECT id FROM staff WHERE LOWER(email) = LOWER(?) AND id <> ?", (email, row["id"])):
            raise ApiError("That email is already used by another account.", 409)
        epoch = int(row["session_epoch"] or 0) + 1
        c.ex("UPDATE staff SET password_hash = ?, must_change_password = 0, email = ?, session_epoch = ? WHERE id = ?",
             (auth.hash_password(b["new"]), email, epoch, row["id"]))
        audit(c, ctx, "password_changed", row["username"], "Changed own password")
        row = c.one("SELECT * FROM staff WHERE id = ?", (row["id"],))
    return {"ok": True, "token": auth.make_token(row), "user": user_payload(row)}


# ============================================================ people list (for assignee / owner pickers)
def list_staff(ctx):
    rows = ctx.db.q("SELECT id, username, name, email, title, department, role, status, weekly_capacity_hrs, skills, "
                    "last_login, password_hash IS NOT NULL AS has_login FROM staff ORDER BY status, name")
    admin = ctx.user["role"] == "admin"
    for r in rows:
        r["has_login"] = bool(r["has_login"])
        if not admin:
            r.pop("last_login", None)
    return rows


# ============================================================ account management (admin only)
def account_row(r):
    return {"id": r["id"], "username": r["username"], "name": r["name"], "email": r["email"], "title": r["title"],
            "department": r["department"], "role": r["role"], "role_label": ROLE_LABEL.get(r["role"], r["role"]),
            "status": r["status"], "has_login": bool(r["password_hash"]), "must_change_password": bool(r["must_change_password"]),
            "last_login": r["last_login"], "created_at": r["created_at"], "weekly_capacity_hrs": r["weekly_capacity_hrs"],
            "hourly_rate": r["hourly_rate"], "skills": r["skills"],
            "custom_permissions": bool(r["permissions"]) and r["role"] != "admin", "perms": permissions.effective(r)}


def list_accounts(ctx):
    rows = ctx.db.q("SELECT * FROM staff ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'manager' THEN 1 ELSE 2 END, name")
    return {"accounts": [account_row(r) for r in rows], **permissions.describe()}


def suggest_username(c, name):
    parts = re.sub(r"[^a-z ]", "", (name or "").lower()).split()
    base = ".".join([parts[0], parts[-1]]) if len(parts) > 1 else (parts[0] if parts else "user")
    if len(base) < 3:
        base = (base + ".user")[:60]
    u, n = base, 1
    while c.one("SELECT id FROM staff WHERE LOWER(username) = ?", (u,)):
        n += 1
        u = "%s%d" % (base, n)
    return u


def clean_account(c, b, current=None):
    name = clean_text(b.get("name"), 200)
    if not name:
        raise ApiError("Full name is required.")
    email = clean_text(b.get("email"), 200)
    if not email or not EMAIL_RE.match(email):
        raise ApiError("A valid email address is required.")
    username = (clean_text(b.get("username"), 60) or "").lower() or suggest_username(c, name)
    if not re.match(r"^[a-z0-9._-]{3,60}$", username):
        raise ApiError("Username must be 3-60 characters: letters, numbers, dot, dash or underscore.")
    cid = current["id"] if current else -1
    if c.one("SELECT id FROM staff WHERE LOWER(username) = ? AND id <> ?", (username, cid)):
        raise ApiError("That username is already taken.", 409)
    if c.one("SELECT id FROM staff WHERE LOWER(email) = LOWER(?) AND id <> ?", (email, cid)):
        raise ApiError("That email is already used by another account.", 409)
    try:
        perms = permissions.clean(b.get("permissions")) if b.get("permissions") else None
    except ValueError as e:
        raise ApiError(str(e))
    return {
        "name": name, "email": email, "username": username,
        "title": clean_text(b.get("title"), 200), "department": clean_text(b.get("department"), 200),
        "role": clean_enum(b.get("role"), ROLES, "member", "Role"),
        "status": clean_enum(b.get("status"), ("active", "inactive"), "active", "Status"),
        "weekly_capacity_hrs": clean_num(b.get("weekly_capacity_hrs"), 0, 80, 37.5, name="Weekly capacity"),
        "hourly_rate": clean_num(b.get("hourly_rate"), 0, 10000, 0, name="Hourly rate"),
        "skills": clean_text(b.get("skills"), 500),
        "permissions": json.dumps(perms) if perms else None,
    }


def create_account(ctx):
    b = ctx.body
    with ctx.db.tx() as c:
        data = clean_account(c, b)
        temp = None
        if b.get("can_sign_in", True):
            pw = b.get("password")
            if pw:
                problem = auth.check_password_policy(pw)
                if problem:
                    raise ApiError(problem)
            else:
                pw = temp = auth.generate_password()
            data["password_hash"], data["must_change_password"] = auth.hash_password(pw), 1
        data.update(created_at=now_iso(), session_epoch=0)
        sid = c.insert("staff", data)
        audit(c, ctx, "account_created", data["username"], "Role %s%s" % (ROLE_LABEL[data["role"]], ", custom permissions" if data["permissions"] else ""))
    return {"id": sid, "username": data["username"], "temp_password": temp}


def guard_last_admin(c, sid, new_role, new_status):
    cur = c.one("SELECT role, status FROM staff WHERE id = ?", (sid,))
    if cur and cur["role"] == "admin" and cur["status"] == "active" and (new_role != "admin" or new_status != "active"):
        if c.one("SELECT COUNT(*) AS n FROM staff WHERE role = 'admin' AND status = 'active'")["n"] <= 1:
            raise ApiError("There must be at least one active admin.")


def update_account(ctx):
    sid = int(ctx.params["id"])
    with ctx.db.tx() as c:
        cur = c.one("SELECT * FROM staff WHERE id = ?", (sid,))
        if not cur:
            raise ApiError("Account not found.", 404)
        data = clean_account(c, ctx.body, cur)
        if sid == ctx.user["id"] and (data["role"] != "admin" or data["status"] != "active"):
            raise ApiError("You cannot demote or deactivate your own account.")
        guard_last_admin(c, sid, data["role"], data["status"])
        if "permissions" not in ctx.body:
            data["permissions"] = cur["permissions"]
        changes = [k for k in ("name", "email", "username", "role", "status", "permissions") if (data[k] or None) != (cur[k] or None)]
        if data["status"] != "active" or data["role"] != cur["role"] or data["permissions"] != cur["permissions"]:
            data["session_epoch"] = int(cur["session_epoch"] or 0) + 1  # force re-sign-in with the new rights
        c.ex("UPDATE staff SET %s WHERE id = ?" % ", ".join("%s = ?" % k for k in data), list(data.values()) + [sid])
        if changes:
            audit(c, ctx, "account_updated", data["username"], "Changed: " + ", ".join(changes))
    return {"id": sid}


def reset_password(ctx):
    sid = int(ctx.params["id"])
    temp = auth.generate_password()
    with ctx.db.tx() as c:
        cur = c.one("SELECT * FROM staff WHERE id = ?", (sid,))
        if not cur:
            raise ApiError("Account not found.", 404)
        c.ex("UPDATE staff SET password_hash = ?, must_change_password = 1, session_epoch = ? WHERE id = ?",
             (auth.hash_password(temp), int(cur["session_epoch"] or 0) + 1, sid))
        audit(c, ctx, "password_reset", cur["username"], "Temporary password issued; all sessions signed out")
    return {"temp_password": temp, "username": cur["username"]}


def remove_login(ctx):
    sid = int(ctx.params["id"])
    if sid == ctx.user["id"]:
        raise ApiError("You cannot remove your own sign-in.")
    with ctx.db.tx() as c:
        cur = c.one("SELECT * FROM staff WHERE id = ?", (sid,))
        if not cur:
            raise ApiError("Account not found.", 404)
        guard_last_admin(c, sid, "removed", "removed")
        c.ex("UPDATE staff SET password_hash = NULL, session_epoch = ? WHERE id = ?", (int(cur["session_epoch"] or 0) + 1, sid))
        audit(c, ctx, "login_removed", cur["username"], "Person kept for task assignment; cannot sign in")
    return {"ok": True}


def sign_out_everywhere(ctx):
    sid = int(ctx.params["id"])
    with ctx.db.tx() as c:
        cur = c.one("SELECT * FROM staff WHERE id = ?", (sid,))
        if not cur:
            raise ApiError("Account not found.", 404)
        c.ex("UPDATE staff SET session_epoch = ? WHERE id = ?", (int(cur["session_epoch"] or 0) + 1, sid))
        audit(c, ctx, "signed_out", cur["username"], "All sessions ended by an admin")
    return {"ok": True}


def delete_account(ctx):
    sid = int(ctx.params["id"])
    if sid == ctx.user["id"]:
        raise ApiError("You cannot delete your own account.")
    with ctx.db.tx() as c:
        cur = c.one("SELECT * FROM staff WHERE id = ?", (sid,))
        if not cur:
            raise ApiError("Account not found.", 404)
        guard_last_admin(c, sid, "deleted", "deleted")
        c.ex("DELETE FROM staff WHERE id = ?", (sid,))
        audit(c, ctx, "account_deleted", cur["username"], cur["name"])
    return {"ok": True}


def audit_list(ctx):
    limit = int(clean_num(ctx.query.get("limit"), 1, 1000, 200, True, "Limit"))
    return ctx.db.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT %d" % limit)


def username_hint(ctx):
    with ctx.db.tx() as c:
        return {"username": suggest_username(c, ctx.query.get("name", ""))}


ADMIN = ("admin",)
routes = [
    Route("/api/auth/login", api(login, public=True), methods=["POST"]),
    Route("/api/auth/me", api(me), methods=["GET"]),
    Route("/api/auth/change-password", api(change_password), methods=["POST"]),
    Route("/api/staff", api(list_staff), methods=["GET"]),
    Route("/api/accounts", api(list_accounts, ADMIN), methods=["GET"]),
    Route("/api/accounts", api(create_account, ADMIN), methods=["POST"]),
    Route("/api/accounts/username-hint", api(username_hint, ADMIN), methods=["GET"]),
    Route("/api/accounts/audit", api(audit_list, ADMIN), methods=["GET"]),
    Route("/api/accounts/{id:int}", api(update_account, ADMIN), methods=["PUT"]),
    Route("/api/accounts/{id:int}", api(delete_account, ADMIN), methods=["DELETE"]),
    Route("/api/accounts/{id:int}/reset-password", api(reset_password, ADMIN), methods=["POST"]),
    Route("/api/accounts/{id:int}/remove-login", api(remove_login, ADMIN), methods=["POST"]),
    Route("/api/accounts/{id:int}/sign-out", api(sign_out_everywhere, ADMIN), methods=["POST"]),
]
