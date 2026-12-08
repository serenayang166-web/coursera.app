"""Per-user module permissions.

Each module has an access level (none < view < edit < manage) and a separate download right.
Admins always have everything. For managers and staff the role gives defaults, and an admin can override
them per person (stored as JSON in staff.permissions). The account module itself is admin-only.
"""
import json

LEVELS = ("none", "view", "edit", "manage")
MODULES = {
    "coursera": {"label": "Coursera Monitoring", "levels": ("none", "view", "edit"),
                 "help": {"view": "See dashboards and tables", "edit": "Upload data and PDFs, manage courses, executive reports, AI insights",
                          "download": "Export CSV files and download reports"}},
    "prolearn": {"label": "ProLearn Monitoring", "levels": ("none", "view", "edit"),
                 "help": {"view": "See enrolments, completion and student lists", "edit": "Create courses, upload Moodle files, set who counts as a student",
                          "download": "Export student lists (CSV)"}},
    "vcr": {"label": "Virtual Cyber Range Monitoring", "levels": ("none", "view", "edit"),
            "help": {"view": "See free-simulation sign-ups, growth and audience charts", "edit": "Import CSV files, run a sync, remove people, see the CSA connection",
                     "download": "Export the user list (CSV)"}},
}
ROLE_DEFAULTS = {
    "manager": {"coursera": {"level": "view", "download": True}, "prolearn": {"level": "view", "download": True},
                "vcr": {"level": "view", "download": True}},
    "member": {"coursera": {"level": "view", "download": False}, "prolearn": {"level": "none", "download": False},
               "vcr": {"level": "none", "download": False}},
}
ADMIN = {m: {"level": spec["levels"][-1], "download": True} for m, spec in MODULES.items()}


def clean(perms):
    """Validate a permissions dict from the client. Unknown modules/levels are rejected."""
    if perms is None:
        return None
    if not isinstance(perms, dict):
        raise ValueError("Permissions must be an object.")
    out = {}
    for m, v in perms.items():
        if m not in MODULES or not isinstance(v, dict):
            raise ValueError("Unknown module: %s" % m)
        level = v.get("level", "none")
        if level not in MODULES[m]["levels"]:
            raise ValueError("Invalid access level for %s." % MODULES[m]["label"])
        out[m] = {"level": level, "download": bool(v.get("download")) and level != "none"}
    return out


def effective(row):
    """Effective permissions for a staff row (role + stored overrides)."""
    if row.get("role") == "admin":
        return {m: dict(v) for m, v in ADMIN.items()}
    base = {m: dict(v) for m, v in ROLE_DEFAULTS.get(row.get("role"), ROLE_DEFAULTS["member"]).items()}
    try:
        stored = json.loads(row.get("permissions") or "null")
        stored = clean({k: v for k, v in stored.items() if k in MODULES}) if stored else {}
    except (ValueError, TypeError):
        stored = {}
    base.update(stored)
    return base


def allows(perms, module, level="view"):
    p = perms.get(module) or {"level": "none"}
    return LEVELS.index(p["level"]) >= LEVELS.index(level)


def describe():
    return {"modules": {k: {"label": v["label"], "levels": list(v["levels"]), "help": v["help"]} for k, v in MODULES.items()},
            "role_defaults": {**ROLE_DEFAULTS, "admin": ADMIN}}
