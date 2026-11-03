"""Request plumbing: context object, auth guard, error handling, validation helpers."""
import datetime as dt
import json
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import auth, permissions

ROLES = ("admin", "manager", "member")


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


class Ctx:
    def __init__(self, request, body, files, user, db):
        self.request, self.body, self.files, self.user, self.db = request, body or {}, files or {}, user, db
        self.params = request.path_params
        self.query = dict(request.query_params)

    def need(self, *roles):
        if not self.user or self.user["role"] not in roles:
            raise ApiError("You do not have permission to do that.", 403)

    def can(self, module, level="view"):
        return bool(self.user) and permissions.allows(self.user["perms"], module, level)

    def need_perm(self, module, level="view"):
        if not self.can(module, level):
            label = permissions.MODULES[module]["label"]
            raise ApiError("Your account does not have %s access to %s." % (level, label), 403)

    def can_download(self, module):
        return bool(self.user) and self.can(module, "view") and bool(self.user["perms"].get(module, {}).get("download"))

    def need_download(self, module):
        if not self.can_download(module):
            raise ApiError("Your account is not allowed to download from %s." % permissions.MODULES[module]["label"], 403)

    @property
    def actor(self):
        return self.user["name"] if self.user else "system"

    @property
    def is_admin(self):
        return bool(self.user) and self.user["role"] == "admin"


def api(fn, roles=None, public=False, module=None, level="view"):
    """Wrap a sync handler `fn(ctx)`; parse body, authenticate, check role/module permission, run in a worker thread."""

    async def handler(request):
        try:
            body, files, file_lists = None, {}, {}
            ctype = request.headers.get("content-type", "")
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                if ctype.startswith("multipart/"):
                    form = await request.form()
                    body = {}
                    for k, v in form.multi_items():
                        if hasattr(v, "read"):
                            item = (v.filename, await v.read())
                            files.setdefault(k, item)
                            file_lists.setdefault(k, []).append(item)
                        else:
                            body[k] = v
                else:
                    raw = await request.body()
                    if raw.strip():
                        try:
                            body = json.loads(raw)
                        except ValueError:
                            raise ApiError("Invalid JSON body.")
                        if not isinstance(body, dict):
                            raise ApiError("JSON body must be an object.")
            db = request.app.state.db

            def run():
                user = None
                if not public:
                    user = load_user(db, request)
                    if roles and user["role"] not in roles:
                        raise ApiError("You do not have permission to do that.", 403)
                ctx = Ctx(request, body, files, user, db)
                ctx.file_lists = file_lists
                if module:
                    ctx.need_perm(module, level)
                return fn(ctx)

            result = await run_in_threadpool(run)
            if isinstance(result, tuple):
                return JSONResponse(result[0], status_code=result[1])
            if hasattr(result, "status_code"):
                return result
            return JSONResponse(result if result is not None else {"ok": True})
        except ApiError as e:
            return JSONResponse({"error": e.message}, status_code=e.status)

    return handler


def load_user(db, request):
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise ApiError("Not signed in.", 401)
    claims = auth.read_token(header[7:])
    if not claims:
        raise ApiError("Session expired. Please sign in again.", 401)
    row = db.one("SELECT id, username, name, email, role, status, must_change_password, permissions, session_epoch, "
                 "password_hash IS NOT NULL AS has_login FROM staff WHERE id = ?", (int(claims["sub"]),))
    if not row or row["status"] != "active" or not row["has_login"]:
        raise ApiError("Account is not active.", 401)
    if int(claims.get("ep", 0)) != int(row["session_epoch"] or 0):
        raise ApiError("You were signed out. Please sign in again.", 401)
    row["perms"] = permissions.effective(row)
    return row


# ---------------- validation helpers ----------------
def today():
    return dt.date.today()


def iso(d):
    return d.isoformat() if d else None


def parse_date(s):
    if not s:
        return None
    if isinstance(s, dt.date):
        return s
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        raise ApiError("Invalid date: %s (use YYYY-MM-DD)." % s)


def clean_text(v, maxlen=2000):
    if v is None:
        return None
    v = str(v).strip()
    return v[:maxlen] if v else None


def clean_num(v, lo=None, hi=None, default=None, integer=False, name="value"):
    if v is None or v == "":
        return default
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ApiError("%s must be a number." % name)
    if lo is not None and n < lo:
        raise ApiError("%s must be at least %s." % (name, lo))
    if hi is not None and n > hi:
        raise ApiError("%s must be at most %s." % (name, hi))
    return int(n) if integer else n


def clean_enum(v, allowed, default=None, name="value"):
    if v is None or v == "":
        return default
    if v not in allowed:
        raise ApiError("%s must be one of: %s." % (name, ", ".join(allowed)))
    return v


def now_iso():
    return dt.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
