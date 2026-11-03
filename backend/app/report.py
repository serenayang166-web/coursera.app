"""Coursera executive report: compare two dates, write the narrative, export Word + PDF.

Every figure comes from the same matrices as the dashboards (coursera.course_matrix / spec_matrix), so the report
always matches All Courses / All Specialisations for the chosen dates.
Generated files are stored in the database (cs_report_files) and listed on the Executive report page.
Re-generating the same report date overwrites that date's files instead of creating copies.
"""
import datetime as dt
import io
import json
import os

from starlette.responses import Response
from starlette.routing import Route

from .core import ApiError, api, now_iso, parse_date
from .coursera import METRICS, course_matrix, spec_matrix

BRAND = "Cyber Skills Academy"
RED = "D6001C"
LOGO = os.path.join(os.path.dirname(__file__), "assets", "logo.png")
NEW_COURSE_DAYS = 182          # a course whose first data week is this recent counts as a new launch
MIN_ENROL_FOR_COMPLETION = 100  # ignore tiny courses in the completion-rate ranking


def pct(n, d):
    return 100.0 * n / d if d else None


def long_date(iso):
    d = parse_date(iso)
    return "%d %s %d" % (d.day, d.strftime("%B"), d.year) if d else "-"


def short_date(iso):
    d = parse_date(iso)
    return "%d %s" % (d.day, d.strftime("%B")) if d else "-"


def nice_name(e):
    """'Cyber Security: Digital Forensics' -> 'Digital Forensics'; other course names are kept in full."""
    name = e["name"]
    if name.lower().startswith("cyber security: "):
        name = name[len("cyber security: "):]
    return name.replace(" - ", " – ")


def at(e, i):
    """Cumulative values of an entity at date index i (None before its first data point)."""
    j = max([k for k in range(i + 1) if e["has"][k]], default=None)
    if j is None:
        return None
    return {m: e["cum"][m][j] or 0 for m in METRICS}


def real_dates(m):
    return [d for i, d in enumerate(m["dates"]) if any(e["has"][i] for e in m["entities"])]


def options(ctx):
    with ctx.db.tx() as c:
        cm, sm = course_matrix(c), spec_matrix(c)
        hist = history(c)
    cd, sd = real_dates(cm), real_dates(sm)
    last = hist[0] if hist else None
    cur = cd[-1] if cd else None
    prev = None
    if cd:
        if last and last["course_date"] in cd and last["course_date"] < cur:
            prev = last["course_date"]   # default comparison = the previous report
        else:
            target = (parse_date(cur) - dt.timedelta(days=35)).isoformat()
            prev = max([d for d in cd if d <= target], default=cd[0])
    return {"course_dates": cd, "spec_dates": sd, "defaults": {"course_date": cur, "prev_date": prev,
            "spec_date": sd[-1] if sd else None, "spec_prev_date": sd[-2] if len(sd) > 1 else None},
            "history": hist}


def build(c, b):
    cm, sm = course_matrix(c), spec_matrix(c)
    cd, sd = real_dates(cm), real_dates(sm)
    cur_d, prev_d = b.get("course_date"), b.get("prev_date")
    if cur_d not in cd or prev_d not in cd:
        raise ApiError("Choose report dates that have course data.")
    if prev_d >= cur_d:
        raise ApiError("The comparison date must be before the report date.")
    ci, pi = cm["dates"].index(cur_d), cm["dates"].index(prev_d)
    courses, totals_c, totals_p = [], {m: 0 for m in METRICS}, {m: 0 for m in METRICS}
    for e in cm["entities"]:
        now, before = at(e, ci), at(e, pi)
        if not now:
            continue
        for m in METRICS:
            totals_c[m] += now[m]
            totals_p[m] += before[m] if before else 0
        new = bool(e["first_date"]) and (parse_date(cur_d) - parse_date(e["first_date"])).days <= NEW_COURSE_DAYS
        courses.append({"name": nice_name(e), "full_name": e["name"], "now": now, "before": before, "new": new,
                        "growth": now["enrollments"] - (before["enrollments"] if before else 0),
                        "completion_rate": pct(now["completions"], now["enrollments"]), "started_rate": pct(now["starters"], now["enrollments"])})
    existing = [x for x in courses if x["before"] and not x["new"]]
    declined = [x for x in existing if x["growth"] < 0]
    flat = [x for x in existing if x["growth"] == 0]
    d_enr = totals_c["enrollments"] - totals_p["enrollments"]
    g_pct = pct(d_enr, totals_p["enrollments"])
    sr_c, sr_p = pct(totals_c["starters"], totals_c["enrollments"]), pct(totals_p["starters"], totals_p["enrollments"])
    cr_c, cr_p = pct(totals_c["completions"], totals_c["enrollments"]), pct(totals_p["completions"], totals_p["enrollments"])

    def r0(v):
        return None if v is None else int(round(v))

    def move(a, b_):
        a, b_ = r0(a), r0(b_)
        return "increased" if b_ > a else "decreased" if b_ < a else "remained"

    # ---------------- narrative
    if d_enr > 0 and (g_pct or 0) >= 5:
        opener = "continued to demonstrate strong growth"
    elif d_enr > 0:
        opener = "continued to grow"
    elif d_enr == 0:
        opener = "remained stable"
    else:
        opener = "recorded a decline in enrolments"
    p1 = ("The Coursera %s %s during the latest reporting period. Total enrolments %s to %s, representing %s of %s enrolments (%s%.1f%%) "
          "compared with the previous report.") % (
        BRAND, opener, "increased" if d_enr >= 0 else "decreased", format(totals_c["enrollments"], ","),
        "an increase" if d_enr >= 0 else "a decrease", format(abs(d_enr), ","), "+" if d_enr >= 0 else "-", abs(g_pct or 0))
    if not declined and not flat:
        p1 += " Importantly, all courses recorded positive enrolment growth, with no negative trends observed across the portfolio."
    elif declined:
        p1 += " %d course%s recorded fewer cumulative enrolments: %s." % (len(declined), "" if len(declined) == 1 else "s", ", ".join(x["name"] for x in declined))
    else:
        p1 += " %d course%s recorded no new enrolments: %s." % (len(flat), "" if len(flat) == 1 else "s", ", ".join(x["name"] for x in flat))
    up_s, up_c = r0(sr_c) - r0(sr_p), r0(cr_c) - r0(cr_p)
    tone = "also improved" if up_s >= 0 and up_c >= 0 and (up_s + up_c) > 0 else "remained steady" if up_s == 0 and up_c == 0 else "was mixed" if (up_s >= 0) != (up_c >= 0) else "softened"
    p2 = "Learner engagement %s. The overall Started Rate %s from %d%% to %d%%, while the Completion Rate %s from %d%% to %d%%%s." % (
        tone, move(sr_p, sr_c), r0(sr_p), r0(sr_c), move(cr_p, cr_c), r0(cr_p), r0(cr_c),
        ", indicating continued improvements in learner conversion and course completion" if up_s >= 0 and up_c >= 0 and (up_s + up_c) > 0 else "")
    if move(sr_p, sr_c) == "remained":
        p2 = p2.replace("remained from %d%% to %d%%" % (r0(sr_p), r0(sr_c)), "remained at %d%%" % r0(sr_c))
    if move(cr_p, cr_c) == "remained":
        p2 = p2.replace("remained from %d%% to %d%%" % (r0(cr_p), r0(cr_c)), "remained at %d%%" % r0(cr_c))

    def signed(v):
        return ("+" if v >= 0 else "-") + format(abs(v), ",")
    kpis = [
        ["Unique Visitors", format(totals_p["visitors"], ","), format(totals_c["visitors"], ","), signed(totals_c["visitors"] - totals_p["visitors"])],
        ["Total Enrolments", format(totals_p["enrollments"], ","), format(totals_c["enrollments"], ","), "%s (%s%.1f%%)" % (signed(d_enr), "+" if d_enr >= 0 else "-", abs(g_pct or 0))],
        ["Started", format(totals_p["starters"], ","), format(totals_c["starters"], ","), signed(totals_c["starters"] - totals_p["starters"])],
        ["Completed", format(totals_p["completions"], ","), format(totals_c["completions"], ","), signed(totals_c["completions"] - totals_p["completions"])],
        ["Started Rate", "%d%%" % r0(sr_p), "%d%%" % r0(sr_c), "0%" if up_s == 0 else "%s%d%%" % ("+" if up_s > 0 else "-", abs(up_s))],
        ["Completion Rate", "%d%%" % r0(cr_p), "%d%%" % r0(cr_c), "0%" if up_c == 0 else "%s%d%%" % ("+" if up_c > 0 else "-", abs(up_c))],
    ]
    k = totals_c["enrollments"] / 1000.0
    highlights = []
    highlights.append("All courses recorded positive enrolment growth." if not declined and not flat else
                      "%d of %d existing courses recorded enrolment growth." % (len(existing) - len(declined) - len(flat), len(existing)))
    highlights.append("Portfolio enrolments surpassed %s learners." % ("%.1fK" % (int(k * 10) / 10.0) if k >= 1 else format(totals_c["enrollments"], ",")))
    if up_s > 0 and up_c > 0:
        highlights.append("Learner engagement continued to improve with higher Started and Completion rates.")
    elif up_s >= 0 and up_c >= 0:
        highlights.append("Started and Completion rates held steady or improved.")
    else:
        word = lambda v: "unchanged" if v == 0 else ("up %d point%s" % (v, "" if v == 1 else "s") if v > 0 else "down %d point%s" % (-v, "" if v == -1 else "s"))
        highlights.append("Started Rate %s and Completion Rate %s; learner engagement should be monitored." % (word(up_s), word(up_c)))
    highlights.append("No decline was observed across any existing course." if not declined else "Declines: %s." % ", ".join(x["name"] for x in declined))
    top_growth = sorted([x for x in courses if not x["new"]], key=lambda x: -x["growth"])[:5]
    top_completion = sorted([x for x in courses if not x["new"] and x["now"]["enrollments"] >= MIN_ENROL_FOR_COMPLETION and x["completion_rate"] is not None],
                            key=lambda x: -x["completion_rate"])[:5]
    new_courses = sorted([x for x in courses if x["new"]], key=lambda x: -x["now"]["enrollments"])
    new_total = sum(x["now"]["enrollments"] for x in new_courses)
    new_text = None
    if new_courses:
        lead = new_courses[0]
        new_text = "The %s newly launched course%s %s accumulated %s enrolments shortly after launch%s." % (
            {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}.get(len(new_courses), str(len(new_courses))), "" if len(new_courses) == 1 else "s",
            "has" if len(new_courses) == 1 else "have", format(new_total, ","),
            ", with %s accounting for approximately %d%% of all new-course enrolments" % (lead["name"], r0(pct(lead["now"]["enrollments"], new_total))) if len(new_courses) > 1 and new_total else "")

    # ---------------- specialisations
    specs = []
    sp_d, sp_prev = b.get("spec_date"), b.get("spec_prev_date") or None
    if sp_d:
        if sp_d not in sd:
            raise ApiError("Choose a specialisation date that has a snapshot.")
        if sp_prev and (sp_prev not in sd or sp_prev >= sp_d):
            raise ApiError("The specialisation comparison date must be an earlier snapshot.")
        si = sm["dates"].index(sp_d)
        spi = sm["dates"].index(sp_prev) if sp_prev else None
        for e in sm["entities"]:
            now = at(e, si)
            if not now:
                continue
            before = at(e, spi) if spi is not None else None
            rows = []
            for label, key in (("Unique Visitors", "visitors"), ("Enrolled In Specialization", "enrollments"), ("Completed 1+ Courses", "starters"), ("Completed Specialization", "completions")):
                fmt_v = lambda r: format(r[key], ",") if r and r[key] is not None else None
                chg = signed(now[key] - before[key]) if before and now[key] is not None and before[key] is not None else None
                rows.append([label, fmt_v(before), fmt_v(now) or "–", chg])
            for label, num, den in (("Conversion Rate (enrolled / visitors)", "enrollments", "visitors"), ("Completion Rate (completed / enrolled)", "completions", "enrollments")):
                rate_of = lambda r: pct(r[num], r[den]) if r and r[num] is not None and r[den] else None
                a, z = rate_of(before), rate_of(now)
                rows.append([label, "%.1f%%" % a if a is not None else None, "%.1f%%" % z if z is not None else "–", "%+.1f pp" % (z - a) if a is not None and z is not None else None])
            if before and before["enrollments"]:
                d = now["enrollments"] - before["enrollments"]
                txt = "Specialisation enrolments %s by %s (%s%.1f%%) since %s." % ("grew" if d >= 0 else "fell", format(abs(d), ","), "+" if d >= 0 else "-", abs(pct(d, before["enrollments"])), long_date(sp_prev))
            else:
                txt = "Snapshot as at %s. Continued marketing activities and learner progression are expected to drive further growth." % long_date(sp_d)
            title = e["name"] if e["name"].lower().endswith(("specialisation", "specialization")) else e["name"] + " Specialisation"
            specs.append({"name": e["name"], "title": title, "rows": rows, "text": txt})
    return {
        "title": "Coursera %s Report" % BRAND, "course_date": cur_d, "prev_date": prev_d, "spec_date": sp_d, "spec_prev_date": sp_prev,
        "subtitle": "Report date %s – compared with the previous report of %s" % (long_date(cur_d), long_date(prev_d)),
        "summary": [p1, p2], "kpi_head": ["KPI", "Previous Report (%s)" % short_date(prev_d), "Current Report (%s)" % short_date(cur_d), "Change"], "kpis": kpis,
        "highlights": highlights,
        "top_growth": [[str(i + 1), x["name"], signed(x["growth"])] for i, x in enumerate(top_growth)],
        "top_completion": [[str(i + 1), x["name"], "%d%%" % r0(x["completion_rate"])] for i, x in enumerate(top_completion)],
        "new_courses": [[x["name"], format(x["now"]["enrollments"], ","), format(x["now"]["starters"], ","), format(x["now"]["completions"], ",")] for x in new_courses],
        "new_text": new_text, "specs": specs,
        "totals": {"current": totals_c, "previous": totals_p},
    }


# ============================================================ documents
def to_docx(r):
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    red = RGBColor.from_string(RED)
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Cm(2.2)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    st = doc.styles["Normal"]
    st.font.name = "Segoe UI"
    st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Segoe UI")
    if os.path.exists(LOGO):
        doc.add_picture(LOGO, width=Cm(4.2))
    t = doc.add_paragraph()
    run = t.add_run(r["title"])
    run.bold, run.font.size, run.font.color.rgb = True, Pt(20), red
    sub = doc.add_paragraph()
    sr = sub.add_run(r["subtitle"])
    sr.font.size, sr.font.color.rgb = Pt(10), RGBColor(0x5D, 0x6B, 0x7D)

    def heading(text, level=1):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(14 if level == 1 else 8)
        p.paragraph_format.space_after = Pt(4)
        rr = p.add_run(text)
        rr.bold, rr.font.size = True, Pt(14 if level == 1 else 11.5)
        rr.font.color.rgb = red if level == 1 else RGBColor(0x1B, 0x24, 0x30)

    def shade(cell, hex_color):
        tc = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), hex_color)
        tc.append(shd)

    def table(head, rows, widths=None):
        tb = doc.add_table(rows=1, cols=len(head))
        tb.style = "Table Grid"
        tb.alignment = WD_TABLE_ALIGNMENT.LEFT
        for i, h in enumerate(head):
            cell = tb.rows[0].cells[i]
            cell.text = ""
            rr = cell.paragraphs[0].add_run(h)
            rr.bold, rr.font.color.rgb, rr.font.size = True, RGBColor(0xFF, 0xFF, 0xFF), Pt(9.5)
            shade(cell, RED)
        for n, row in enumerate(rows):
            cells = tb.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = ""
                rr = cells[i].paragraphs[0].add_run("" if v is None else str(v))
                rr.font.size = Pt(9.5)
                if n % 2:
                    shade(cells[i], "FBEFF1")
        if widths:
            for row in tb.rows:
                for i, w in enumerate(widths):
                    row.cells[i].width = Cm(w)
        doc.add_paragraph()

    heading("Executive Summary")
    for p in r["summary"]:
        doc.add_paragraph(p)
    heading("Key Performance Indicators")
    table(r["kpi_head"], r["kpis"], [4.2, 4.2, 4.2, 4.0])
    heading("Portfolio Highlights")
    heading("Overall Performance", 2)
    for hl in r["highlights"]:
        doc.add_paragraph(hl, style="List Bullet")
    heading("Top 5 Fastest Growing Courses", 2)
    table(["Rank", "Course", "New Enrolments"], r["top_growth"], [1.5, 10.0, 4.0])
    heading("Top 5 Highest Completion Rates", 2)
    table(["Rank", "Course", "Completion Rate"], r["top_completion"], [1.5, 10.0, 4.0])
    if r["new_courses"]:
        heading("New Course Launch")
        doc.add_paragraph("The %d most recently launched course%s %s begun generating learner activity." % (
            len(r["new_courses"]), "" if len(r["new_courses"]) == 1 else "s", "has" if len(r["new_courses"]) == 1 else "have"))
        table(["Course", "Enrolments", "Started", "Completed"], r["new_courses"], [8.5, 2.6, 2.4, 2.6])
        if r["new_text"]:
            doc.add_paragraph(r["new_text"])
    for s in r["specs"]:
        heading(s["title"])
        has_prev = any(row[1] for row in s["rows"])
        if has_prev:
            table(["Metric", "Previous (%s)" % short_date(r["spec_prev_date"]), "Current (%s)" % short_date(r["spec_date"]), "Change"], s["rows"], [6.2, 3.4, 3.4, 3.0])
        else:
            table(["Metric", "Current (%s)" % short_date(r["spec_date"])], [[row[0], row[2]] for row in s["rows"]], [7.0, 5.0])
        doc.add_paragraph(s["text"])
    foot = doc.add_paragraph()
    fr = foot.add_run("Generated by %s on %s from Coursera partner data. Unique visitors are the sum of weekly unique visitors." % (BRAND, long_date(dt.date.today().isoformat())))
    fr.font.size, fr.font.color.rgb = Pt(8.5), RGBColor(0x8A, 0x97, 0xA8)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def to_pdf(r):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    red = colors.HexColor("#" + RED)
    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=14.5, alignment=TA_LEFT, spaceAfter=6)
    h1 = ParagraphStyle("h1", parent=body, fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=red, spaceBefore=12, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=body, fontName="Helvetica-Bold", fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4)
    title = ParagraphStyle("t", parent=body, fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=red, spaceAfter=2)
    small = ParagraphStyle("s", parent=body, fontSize=9, textColor=colors.HexColor("#5D6B7D"))
    cellst = ParagraphStyle("c", parent=body, fontSize=9, leading=12, spaceAfter=0)
    headst = ParagraphStyle("ch", parent=cellst, fontName="Helvetica-Bold", textColor=colors.white)
    esc = lambda s: (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def table(head, rows, widths):
        data = [[Paragraph(esc(h), headst) for h in head]] + [[Paragraph(esc("" if v is None else str(v)), cellst) for v in row] for row in rows]
        t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), red), ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E3D3D6")),
                               ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FBEFF1")]),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        return [t, Spacer(1, 8)]
    flow = []
    if os.path.exists(LOGO):
        img = Image(LOGO, width=4.2 * cm, height=4.2 * cm * 117 / 199)
        img.hAlign = "LEFT"
        flow += [img, Spacer(1, 8)]
    flow += [Paragraph(esc(r["title"]), title), Paragraph(esc(r["subtitle"]), small), Spacer(1, 6)]
    flow.append(Paragraph("Executive Summary", h1))
    flow += [Paragraph(esc(p), body) for p in r["summary"]]
    flow.append(Paragraph("Key Performance Indicators", h1))
    flow += table(r["kpi_head"], r["kpis"], [4.3, 4.2, 4.2, 4.0])
    flow.append(Paragraph("Portfolio Highlights", h1))
    flow.append(Paragraph("Overall Performance", h2))
    flow.append(ListFlowable([ListItem(Paragraph(esc(x), body), leftIndent=12) for x in r["highlights"]], bulletType="bullet", start="•", leftIndent=12))
    flow.append(Paragraph("Top 5 Fastest Growing Courses", h2))
    flow += table(["Rank", "Course", "New Enrolments"], r["top_growth"], [1.6, 11.0, 4.0])
    flow.append(Paragraph("Top 5 Highest Completion Rates", h2))
    flow += table(["Rank", "Course", "Completion Rate"], r["top_completion"], [1.6, 11.0, 4.0])
    if r["new_courses"]:
        flow.append(Paragraph("New Course Launch", h1))
        flow.append(Paragraph("The %d most recently launched course%s %s begun generating learner activity." % (
            len(r["new_courses"]), "" if len(r["new_courses"]) == 1 else "s", "has" if len(r["new_courses"]) == 1 else "have"), body))
        flow += table(["Course", "Enrolments", "Started", "Completed"], r["new_courses"], [9.2, 2.6, 2.4, 2.6])
        if r["new_text"]:
            flow.append(Paragraph(esc(r["new_text"]), body))
    for s in r["specs"]:
        flow.append(Paragraph(esc(s["title"]), h1))
        if any(row[1] for row in s["rows"]):
            flow += table(["Metric", "Previous (%s)" % short_date(r["spec_prev_date"]), "Current (%s)" % short_date(r["spec_date"]), "Change"], s["rows"], [6.4, 3.6, 3.6, 3.0])
        else:
            flow += table(["Metric", "Current (%s)" % short_date(r["spec_date"])], [[row[0], row[2]] for row in s["rows"]], [7.0, 5.0])
        flow.append(Paragraph(esc(s["text"]), body))
    flow += [Spacer(1, 10), Paragraph(esc("Generated by %s on %s from Coursera partner data. Unique visitors are the sum of weekly unique visitors." % (BRAND, long_date(dt.date.today().isoformat()))), small)]
    buf = io.BytesIO()

    def page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(red)
        canvas.rect(0, A4[1] - 8, A4[0], 8, fill=1, stroke=0)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#8A97A8"))
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, "%s – page %d" % (r["title"], doc.page))
        canvas.restoreState()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=2 * cm,
                      title=r["title"], author=BRAND).build(flow, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


# ============================================================ file storage
def history(c):
    """One row per report date (the latest generation), newest first, with its two files."""
    rows = c.q("SELECT r.id, r.course_date, r.prev_date, r.spec_date, r.spec_prev_date, r.created_by, r.created_at, "
               "r.docx_file_id, r.pdf_file_id, d.name AS docx_name, d.size AS docx_size, p.name AS pdf_name, p.size AS pdf_size "
               "FROM cs_reports r LEFT JOIN cs_report_files d ON d.id = r.docx_file_id LEFT JOIN cs_report_files p ON p.id = r.pdf_file_id "
               "ORDER BY r.id DESC LIMIT 200")
    seen, out = set(), []
    for r in rows:
        if r["course_date"] not in seen and r["docx_name"]:
            seen.add(r["course_date"])
            out.append(r)
    return out[:30]


def save_file(c, name, ext, mime, data, actor):
    """Create the file, or overwrite it when a file with the same name already exists."""
    existing = c.one("SELECT id FROM cs_report_files WHERE LOWER(name) = LOWER(?)", (name,))
    if existing:
        c.ex("DELETE FROM cs_report_files WHERE id = ?", (existing["id"],))
        c.insert_many("cs_report_files", [{"id": existing["id"], "name": name, "ext": ext, "mime": mime, "size": len(data), "data": data,
                                           "created_by": actor, "created_at": now_iso(), "updated_at": now_iso()}])
        return existing["id"]
    return c.insert("cs_report_files", {"name": name, "ext": ext, "mime": mime, "size": len(data), "data": data,
                                        "created_by": actor, "created_at": now_iso(), "updated_at": now_iso()})


def move_legacy_reports(db, c):
    """Once: copy reports generated by earlier versions out of the old Knowledge Base tables."""
    if not (db.table_exists(c, "kb_files") and db.table_exists(c, "kb_blobs")):
        return 0
    moved = 0
    for r in c.q("SELECT id, docx_file_id, pdf_file_id FROM cs_reports"):
        new = {}
        for col in ("docx_file_id", "pdf_file_id"):
            f = c.one("SELECT f.name, f.ext, f.mime, b.data FROM kb_files f JOIN kb_blobs b ON b.file_id = f.id WHERE f.id = ?", (r[col],)) if r[col] else None
            if f:
                data = bytes(f["data"])
                new[col] = save_file(c, f["name"], f["ext"] or col[:4], f["mime"] or "application/octet-stream", data, "migration")
            else:
                new[col] = None
        c.ex("UPDATE cs_reports SET docx_file_id = ?, pdf_file_id = ? WHERE id = ?", (new["docx_file_id"], new["pdf_file_id"], r["id"]))
        moved += 1
    return moved


def download_file(ctx):
    ctx.need_download("coursera")
    with ctx.db.tx() as c:
        f = c.one("SELECT name, mime, data FROM cs_report_files WHERE id = ?", (int(ctx.params["id"]),))
    if not f:
        raise ApiError("File not found.", 404)
    import re
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", f["name"])
    return Response(bytes(f["data"]), media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % ascii_name, "X-Content-Type-Options": "nosniff",
                             "Content-Security-Policy": "default-src 'none'; sandbox", "Cache-Control": "private, no-store"})


def delete_report(ctx):
    ctx.need_perm("coursera", "edit")
    with ctx.db.tx() as c:
        r = c.one("SELECT course_date FROM cs_reports WHERE id = ?", (int(ctx.params["id"]),))
        if not r:
            raise ApiError("Report not found.", 404)
        for x in c.q("SELECT docx_file_id, pdf_file_id FROM cs_reports WHERE course_date = ?", (r["course_date"],)):
            for fid in (x["docx_file_id"], x["pdf_file_id"]):
                if fid:
                    c.ex("DELETE FROM cs_report_files WHERE id = ?", (fid,))
        c.ex("DELETE FROM cs_reports WHERE course_date = ?", (r["course_date"],))
    return {"ok": True}


def preview(ctx):
    ctx.need_perm("coursera", "edit")
    with ctx.db.tx() as c:
        return build(c, ctx.body)


def generate(ctx):
    ctx.need_perm("coursera", "edit")
    with ctx.db.tx() as c:
        r = build(c, ctx.body)
    docx_bytes, pdf_bytes = to_docx(r), to_pdf(r)
    base = "%s Coursera Report %s" % (BRAND, r["course_date"])
    with ctx.db.tx() as c:
        d_id = save_file(c, base + ".docx", "docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", docx_bytes, ctx.actor)
        p_id = save_file(c, base + ".pdf", "pdf", "application/pdf", pdf_bytes, ctx.actor)
        rid = c.insert("cs_reports", {"course_date": r["course_date"], "prev_date": r["prev_date"], "spec_date": r["spec_date"], "spec_prev_date": r["spec_prev_date"],
                                      "docx_file_id": d_id, "pdf_file_id": p_id, "totals": json.dumps(r["totals"]), "created_by": ctx.actor, "created_at": now_iso()})
    return {"id": rid, "docx_file_id": d_id, "pdf_file_id": p_id, "docx_name": base + ".docx", "pdf_name": base + ".pdf"}


def capi(fn):
    return api(fn, module="coursera")


routes = [
    Route("/api/coursera/report/options", capi(options), methods=["GET"]),
    Route("/api/coursera/report/preview", capi(preview), methods=["POST"]),
    Route("/api/coursera/report/generate", capi(generate), methods=["POST"]),
    Route("/api/coursera/report/files/{id:int}", capi(download_file), methods=["GET"]),
    Route("/api/coursera/report/{id:int}", capi(delete_report), methods=["DELETE"]),
]
