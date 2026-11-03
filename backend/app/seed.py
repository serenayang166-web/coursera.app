"""Starting data: the bundled Coursera exports (real data, 18 Cyber Security courses) and the specialisation names."""
import os

from .core import now_iso

SEED_DIR = os.environ.get("SEED_DATA_DIR") or os.path.join(os.path.dirname(__file__), "..", "..", "seed_data")
SEED_FILES = ("coursera_2025_csa.csv", "coursera_2026_csa.xlsx")  # order matters: later files win on overlapping weeks

# The Cyber Skills Academy specialisations on Coursera. Figures come from uploaded "Specialization Overview Dashboard" PDFs.
SPECIALISATIONS = ("Leadership", "Manager Certificate", "Essentials for Governance, Risk & Compliance", "DevOps",
                   "Data & Identity Security", "Essentials for AI", "Data, Privacy and AI Security", "Essentials for Forensics",
                   "AI-Powered Cybersecurity")


def seed_courses(c):
    """Load the bundled Coursera exports (real data, CSA courses only)."""
    from .coursera import import_file
    for fn in SEED_FILES:
        path = os.path.join(SEED_DIR, fn)
        if os.path.exists(path):
            import_file(c, path, "initial load")


def seed_specs(c):
    """Create the real specialisation list (names only, no figures) and remove the old demo placeholders."""
    c.ex("DELETE FROM cs_spec_snapshots WHERE spec_pk IN (SELECT id FROM cs_specs WHERE is_demo = 1)")
    c.ex("DELETE FROM cs_specs WHERE is_demo = 1")
    have = {r["name"].lower() for r in c.q("SELECT name FROM cs_specs")}
    for name in SPECIALISATIONS:
        if name.lower() not in have:
            c.insert("cs_specs", {"name": name, "spec_id": None, "is_demo": 0, "created_at": now_iso(), "notes": None})


def clear_scope(c, scope):
    if scope == "coursera":
        for t in ("cs_weekly", "cs_import_log", "cs_insights", "cs_courses", "cs_spec_snapshots", "cs_specs", "cs_pdf_uploads"):
            c.ex("DELETE FROM %s" % t)
