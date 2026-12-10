"""Cyber Skills Academy – application entry point (Starlette)."""
import logging
import os
import secrets

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route
from starlette.staticfiles import StaticFiles

from . import auth, coursera, people, prolearn, report, seed, vcr
from .core import ApiError, api, now_iso
from .db import DB, get_setting, set_setting

log = logging.getLogger("csa-hub")
FRONTEND = os.environ.get("FRONTEND_DIR") or os.path.join(os.path.dirname(__file__), "..", "..", "frontend")


def bootstrap(db):
    """Create tables, a session secret, the admin account and (optionally) demo data."""
    db.init_schema()
    with db.tx() as c:
        secret = os.environ.get("SECRET_KEY") or get_setting(c, "jwt_secret")
        if not secret:
            secret = auth.new_secret()
            set_setting(c, "jwt_secret", secret)
        auth.init_secret(secret)
        if not c.one("SELECT id FROM staff WHERE role = 'admin' LIMIT 1"):
            username = os.environ.get("ADMIN_USERNAME", "admin")
            password = os.environ.get("ADMIN_PASSWORD")
            generated = not password
            if generated:
                password = secrets.token_urlsafe(12) + "aA1"
            c.insert("staff", {"username": username.lower(), "email": os.environ.get("ADMIN_EMAIL"), "name": "Administrator",
                               "title": "System administrator", "department": "IT", "role": "admin", "status": "active",
                               "weekly_capacity_hrs": 37.5, "hourly_rate": 0, "password_hash": auth.hash_password(password),
                               "must_change_password": 1 if generated else 0, "created_at": now_iso()})
            if generated:
                log.warning("=" * 70)
                log.warning("FIRST RUN: admin account created. Username: %s  Password: %s", username, password)
                log.warning("Change it after signing in. Set ADMIN_PASSWORD to choose your own next time.")
                log.warning("=" * 70)
        if get_setting(c, "reports_moved") is None:  # v3: reports used to live in the (removed) Knowledge Base
            n = report.move_legacy_reports(db, c)
            set_setting(c, "reports_moved", now_iso())
            if n:
                log.info("Moved %d executive report(s) out of the old Knowledge Base tables.", n)
        if get_setting(c, "specs_seeded") is None:  # real specialisation names; also removes old demo specialisations
            seed.seed_specs(c)
            set_setting(c, "specs_seeded", now_iso())
        if get_setting(c, "courses_seeded") is None:
            seed.seed_courses(c)
            set_setting(c, "courses_seeded", now_iso())
            log.info("Bundled Coursera data loaded.")


# ---------------------------------------------------------------- admin: demo data management
def demo_action(ctx):
    ctx.need("admin")
    b = ctx.body
    scope = b.get("scope")
    action = b.get("action")
    if scope != "coursera" or action not in ("clear", "load"):
        raise ApiError("Invalid request.")
    if b.get("confirm") != "CONFIRM":
        raise ApiError("Type CONFIRM to proceed.")
    with ctx.db.tx() as c:
        if action == "clear":
            seed.clear_scope(c, scope)
        else:
            if c.one("SELECT id FROM cs_courses LIMIT 1"):
                raise ApiError("Clear existing Coursera data first.")
            seed.seed_courses(c)
            seed.seed_specs(c)
    return {"ok": True}


def system_info(ctx):
    with ctx.db.tx() as c:
        counts = {t: c.one("SELECT COUNT(*) AS n FROM %s" % t)["n"] for t in
                  ("cs_courses", "cs_weekly", "cs_specs", "cs_spec_snapshots", "cs_reports", "staff", "pl_courses", "pl_snapshots", "vcr_users")}
        counts["report_bytes"] = c.one("SELECT COALESCE(SUM(size), 0) AS n FROM cs_report_files")["n"]
        demo_staff = c.one("SELECT COUNT(*) AS n FROM staff WHERE username LIKE 'demo.%'")["n"]
    from . import ai
    return {"counts": counts, "demo_staff": demo_staff, "database": ctx.db.kind,
            "ai_enabled": ai.enabled(), "ai_model": ai.model() if ai.enabled() else None}


def health(ctx):
    ctx.db.one("SELECT 1 AS ok")
    return {"status": "ok"}


async def not_found(request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "Not found."}, status_code=404)
    return FileResponse(os.path.join(FRONTEND, "index.html"))


async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    if "content-security-policy" not in resp.headers:  # file responses set a stricter one of their own
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                                                   "frame-src 'self' blob:; object-src 'none'; style-src 'self' 'unsafe-inline'; "
                                                   "script-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif "cache-control" not in resp.headers:  # front-end files: browsers must re-check them, so a new deploy shows at once
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def create_app(database_url=None):
    from starlette.middleware.base import BaseHTTPMiddleware
    db = DB(database_url)
    bootstrap(db)
    routes = [
        Route("/api/health", api(health, public=True), methods=["GET"]),
        Route("/api/admin/system", api(system_info, ("admin",)), methods=["GET"]),
        Route("/api/admin/demo", api(demo_action, ("admin",)), methods=["POST"]),
        *people.routes, *coursera.routes, *report.routes, *prolearn.routes, *vcr.routes,
    ]
    import contextlib
    import threading

    @contextlib.asynccontextmanager
    async def lifespan(_app):  # background pull from csa.mq.edu.au (Virtual Cyber Range), when configured
        stop = threading.Event()
        t = threading.Thread(target=vcr.scheduler, args=(db, stop), name="vcr-sync", daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()

    app = Starlette(routes=routes, middleware=[Middleware(GZipMiddleware, minimum_size=1000),
                                               Middleware(BaseHTTPMiddleware, dispatch=security_headers)],
                    exception_handlers={404: not_found}, lifespan=lifespan)
    app.state.db = db
    from starlette.routing import Mount
    app.router.routes.append(Mount("/", app=StaticFiles(directory=FRONTEND, html=True), name="static"))
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
app = create_app() if os.environ.get("CSA_HUB_NO_AUTOSTART") != "1" else None
