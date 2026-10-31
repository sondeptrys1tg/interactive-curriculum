#!/usr/bin/env python3
"""Tài liệu chương trình đào tạo theo mẫu Program Specification của khoa, dạng HTML để in ra PDF (tools/pdf.py).

Nối ba nguồn bằng mã môn:
    data/programs/<ngành>.yaml   cấu trúc: kỳ nào học môn nào, nhóm tự chọn, quan hệ môn
    data/catalog.yaml            tên, tín chỉ, lý thuyết/thực hành, song hành
    data/course-details.yaml     đề cương: mô tả, mục tiêu, CLO, nội dung, đánh giá, tài liệu

Kết quả:
    <out>/handbook/<ngành>.html  bìa, mục lục, cấu trúc chương trình, lộ trình theo năm,
                                 tự chọn, rồi mỗi môn một trang "COURSE SYLLABUS"

Cách dùng (trong thư mục curriculum/):
    python tools/handbook.py --data data --out site
"""
import argparse
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from export import build_program, credit_text, load_yaml

KIND = {"prerequisite": "Prerequisite", "previous": "Previous", "corequisite": "Co-requisite"}
CATALOG_KEYS = {"prerequisites": "prerequisite", "previous": "previous", "corequisites": "corequisite"}
DEGREE = {
    "CS": "Bachelor of Science in Computer Science",
    "CE": "Bachelor of Engineering in Information Technology (Computer Engineering)",
    "NE": "Bachelor of Engineering in Information Technology (Networking Engineering)",
    "DS": "Bachelor of Science in Data Science",
}
HEADER = ("<p class=\"org\">VIETNAM NATIONAL UNIVERSITY HCMC<br>INTERNATIONAL UNIVERSITY<br>"
          "School of Computer Science and Engineering</p>")

STYLE = """
@page { size: A4; margin: 20mm 18mm 20mm; @bottom-center { content: counter(page); font: 10pt "Times New Roman", serif; } }
@page :first { @bottom-center { content: none; } }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 820px; padding: 24px 16px; font: 11.5pt/1.4 "Times New Roman", Times, serif; color: #000; background: #fff; }
h1 { font-size: 13pt; margin: 18px 0 8px; text-transform: uppercase; }
h2 { font-size: 12pt; margin: 14px 0 6px; }
a { color: inherit; text-decoration: none; }
.org { text-align: center; font-weight: bold; margin: 0 0 6px; }
.cover { min-height: 245mm; display: flex; flex-direction: column; justify-content: space-between; text-align: center; border: 3px double #000; padding: 28mm 14mm; }
.cover .org { font-size: 14pt; }
.cover .title { font-size: 22pt; font-weight: bold; margin: 0; }
.cover .level { font-size: 13pt; font-weight: bold; margin: 6px 0; }
.cover .degree { font-size: 17pt; font-weight: bold; text-transform: uppercase; margin: 0; }
.cover .date { font-size: 12pt; }
.section, .syllabus { break-before: page; }
.toc p { margin: 3px 0; } .toc .subs { columns: 2; column-gap: 24px; padding-left: 18px; font-size: 10.5pt; }
.toc .subs p { break-inside: avoid; margin: 1px 0; }
table { border-collapse: collapse; width: 100%; margin: 6px 0 12px; font-size: 10.5pt; }
th, td { border: 1px solid #000; padding: 3px 6px; text-align: left; vertical-align: top; }
th { background: #e7e6e6; }
tr { break-inside: avoid; }
td.num, th.num { text-align: center; white-space: nowrap; width: 1%; }
table.year { break-inside: avoid; table-layout: fixed; } .year > tbody > tr > td { padding: 0 4px 0 0; border: 0; } .year table { margin: 0; }
.total td { font-weight: bold; }
.syllabus .head { text-align: center; margin-bottom: 10px; }
.syllabus .head .t { font-weight: bold; font-size: 13pt; margin: 8px 0 4px; }
.syllabus .head p { margin: 2px 0; }
.info th { width: 30%; background: #fff; font-weight: normal; }
.info ul, .info ol { margin: 0; padding-left: 18px; }
.draft { display: inline-block; font: bold 9pt system-ui, sans-serif; color: #9a6700; border: 1px solid #9a6700; border-radius: 4px; padding: 0 5px; }
.note { border: 1px solid #9a6700; background: #fff8c5; padding: 6px 10px; font-size: 10.5pt; }
.small { font-size: 10pt; }
"""


def relations_for(prog, catalog_courses):
    """[(môn cần, môn đích, loại)] từ quan hệ của ngành và quan hệ chung trong catalog, bỏ trùng."""
    rels = {(r["from"], r["to"], r["type"]) for r in prog.get("relations", [])}
    for c in catalog_courses.values():
        for key, kind in CATALOG_KEYS.items():
            for other in c.get(key, []):
                rels.add((other, c["code"], kind))
    return sorted(rels)


def course_sections(built, courses):
    """Thứ tự các mục môn: theo kỳ trong lộ trình, rồi các môn tự chọn. Mỗi môn kèm nơi xuất hiện."""
    order, where, kind = [], {}, {}
    for t in built["terms"]:
        for c in t["courses"]:
            if "code" in c:
                if c["code"] not in where:
                    order.append(c["code"])
                where.setdefault(c["code"], []).append(t["label"])
                kind[c["code"]] = "Compulsory"
    for g in built["electives"]:
        for c in g["courses"]:
            if c["code"] not in where:
                order.append(c["code"])
                kind[c["code"]] = f"Elective ({g['group']})"
            where.setdefault(c["code"], [])
    return [c for c in order if c in courses], where, kind


def link(code, names=None):
    name = f" {escape(names[code])}" if names and code in names else ""
    return f"<a href=\"#{escape(code)}\">{escape(code)}</a>{name}"


def term_table(t):
    rows = ["<table><tr><th>Subject ID</th><th>" + escape(t["label"]) + ("" if t["kind"] != "summer" else " (summer)")
            + "</th><th class=\"num\">Credits</th></tr>"]
    for c in t["courses"]:
        if "slot" in c:
            rows.append(f"<tr><td></td><td><i>{escape(c['label'])}</i></td><td class=\"num\">{c['credits']}</td></tr>")
        else:
            rows.append(f"<tr><td>{link(c['code'])}</td><td>{escape(c['name'])}</td><td class=\"num\">{c['credits']}</td></tr>")
    rows.append(f"<tr class=\"total\"><td></td><td>Total</td><td class=\"num\">{t['credits']}</td></tr></table>")
    return "".join(rows)


def ul(items, ordered=False):
    tag = "ol" if ordered else "ul"
    return f"<{tag}>" + "".join(f"<li>{escape(str(i))}</li>" for i in items) + f"</{tag}>"


def syllabus(code, c, d, where, kind, needs, unlocks, names):
    official = d.get("status") == "official"
    badge = "" if official else " <span class=\"draft\">Bản nháp</span>"
    credits = f"Number of credits: {c['credits']}"
    if "theory" in c and "lab" in c:
        credits += f"<br>Lecture: {c['theory']}<br>Laboratory: {c['lab']}"
    if c.get("counts_toward_total") is False:
        credits += "<br>Not counted toward the total credits"
    prereq = "<br>".join(f"{KIND[k]}: {link(a, names)}" for a, k in needs) or "None"
    if d.get("prerequisites_text"):
        prereq += f"<br><span class=\"small\">Syllabus: {escape(d['prerequisites_text'])}</span>"
    rows = [
        ("Course designation", escape(d.get("description", "")) or "<i>Chưa có mô tả.</i>"),
        ("Semester(s) in which the course is taught", escape(", ".join(where)) or "Elective, any semester"),
        ("Relation to curriculum", escape(kind)),
        ("Credit points", credits),
        ("Required and recommended prerequisites for joining the course", prereq),
    ]
    if unlocks:
        rows.append(("Required for", ", ".join(link(b, names) for b in unlocks)))
    if d.get("objectives"):
        rows.append(("Course objectives", escape(d["objectives"])))
    if d.get("outcomes"):
        rows.append(("Course learning outcomes", ul([f"CLO {i}. {o}" for i, o in enumerate(d["outcomes"], 1)])))
    if d.get("topics"):
        rows.append(("Content", ul(d["topics"])))
    if d.get("assessment"):
        rows.append(("Examination forms", escape(d["assessment"])))
    if d.get("reading"):
        rows.append(("Reading list", ul(d["reading"], ordered=True)))
    if official and d.get("source"):
        rows.append(("Source", f"<span class=\"small\">{escape(d['source'])}</span>"))
    table = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows)
    return (f"<section class=\"syllabus\" id=\"{escape(code)}\"><div class=\"head\">{HEADER}"
            f"<p class=\"t\">COURSE SYLLABUS{badge}</p>"
            f"<p>Course Name: <b>{escape(c['name'])}</b></p><p>Course Code: <b>{escape(code)}</b></p></div>"
            f"<h2>1. General information</h2><table class=\"info\">{table}</table></section>")


def render(prog, catalog, details, built_at):
    courses = {c["code"]: c for c in catalog["courses"]}
    built = build_program(prog, courses)
    names = {code: c["name"] for code, c in courses.items()}
    defaults = details.get("defaults", {})
    info = details.get("courses", {})
    order, where, kind = course_sections(built, courses)
    rels = relations_for(prog, courses)
    drafts = [c for c in order if {**defaults, **info.get(c, {})}.get("status", "draft") != "official"]
    rules = built["rules"]
    degree = DEGREE.get(built["program"].upper(), f"Bachelor in {built['name']}")
    compulsory = sum(t["credits"] for t in built["terms"])

    parts = [
        "<section class=\"cover\">",
        "<p class=\"org\">VIETNAM NATIONAL UNIVERSITY – HO CHI MINH CITY<br>INTERNATIONAL UNIVERSITY<br>"
        "School of Computer Science and Engineering</p>",
        "<div><p class=\"title\">PROGRAM SPECIFICATION</p><p class=\"level\">PROGRAM LEVEL</p>"
        f"<p class=\"degree\">{escape(degree)}</p></div>",
        f"<p class=\"date\">Version {escape(built['version'])}<br>{built_at}</p>",
        "</section>",
    ]

    toc = [("structure", "1. PROGRAM STRUCTURE"), ("curriculum", "2. CURRICULUM"),
           ("electives", "3. ELECTIVE COURSES"), ("courses", "4. COURSE SPECIFICATION")]
    parts.append("<section class=\"section toc\"><h1>Table of contents</h1>")
    for anchor, title in toc:
        parts.append(f"<p><a href=\"#{anchor}\">{title}</a></p>")
        if anchor == "courses":
            parts.append("<div class=\"subs\">" + "".join(
                f"<p><a href=\"#{escape(c)}\">{escape(c)} {escape(names[c])}</a></p>" for c in order) + "</div>")
    parts.append("</section>")

    parts.append("<section class=\"section\" id=\"structure\"><h1>1. Program structure</h1><table>")
    parts.append(f"<tr><th>Total credits for graduation</th><td>{rules['total_credits']}</td></tr>")
    parts.append(f"<tr><th>Credits in the roadmap (incl. elective slots)</th><td>{compulsory}</td></tr>")
    parts.append(f"<tr><th>Credits per main semester</th><td>{rules['min_credits_per_term']} – {rules['max_credits_per_term']}</td></tr>")
    if "max_credits_summer" in rules:
        parts.append(f"<tr><th>Maximum credits in summer semester</th><td>{rules['max_credits_summer']}</td></tr>")
    thesis = rules.get("thesis")
    if thesis:
        extra = "; ".join(thesis.get("other", []))
        parts.append(f"<tr><th>Thesis requirement</th><td>{link(thesis['course'], names)}: at least "
                     f"{thesis['min_accumulated_credits']} accumulated credits{'; ' + escape(extra) if extra else ''}</td></tr>")
    parts.append(f"<tr><th>Source</th><td>{escape(built.get('source') or '')}</td></tr></table>")
    if drafts:
        parts.append(f"<p class=\"note\">{len(drafts)}/{len(order)} môn chưa có đề cương chính thức, đang dùng mô tả "
                     f"<b>bản nháp</b> (đánh dấu <span class=\"draft\">Bản nháp</span>).</p>")
    parts.append("</section>")

    parts.append("<section class=\"section\" id=\"curriculum\"><h1>2. Curriculum</h1>"
                 f"<p>{escape(degree)}, version {escape(built['version'])}.</p>")
    years = {}   # các kỳ cùng một năm học đặt cạnh nhau, như bảng CURRICULUM của khoa
    for t in built["terms"]:
        m = re.match(r"(Year \d+)", t["label"])
        years.setdefault(m[1] if m else t["label"], []).append(t)
    for terms in years.values():
        cells = "".join(f"<td>{term_table(t)}</td>" for t in terms)
        parts.append(f"<table class=\"year\"><tr>{cells}</tr></table>")
    parts.append("</section>")

    parts.append("<section class=\"section\" id=\"electives\"><h1>3. Elective courses</h1>")
    for g in built["electives"]:
        title = "Free electives" if g["kind"] == "free" else f"Elective group: {g['group']}"
        parts.append(f"<h2>{escape(title)}</h2>")
        if g.get("note"):
            parts.append(f"<p>{escape(g['note'])}</p>")
        if g["courses"]:
            parts.append("<table><tr><th>Subject ID</th><th>Course</th><th class=\"num\">Credits (Lec, Lab)</th></tr>"
                         + "".join(f"<tr><td>{link(c['code'])}</td><td>{escape(c['name'])}</td>"
                                   f"<td class=\"num\">{credit_text(c)}</td></tr>" for c in g["courses"]) + "</table>")
    parts.append("</section>")

    parts.append("<div id=\"courses\"></div>")
    for code in order:
        d = {**defaults, **info.get(code, {})}
        needs = [(a, k) for a, b, k in rels if b == code]
        unlocks = sorted({b for a, b, k in rels if a == code and b in where})
        parts.append(syllabus(code, courses[code], d, where[code], kind[code], needs, unlocks, names))

    title = f"{built['name']} {built['version']}: Program Specification"
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{escape(title)}</title><style>{STYLE}</style></head><body>{''.join(parts)}</body></html>\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="site")
    args = ap.parse_args()

    data, out = Path(args.data), Path(args.out) / "handbook"
    out.mkdir(parents=True, exist_ok=True)
    catalog = load_yaml(data / "catalog.yaml")
    details_file = data / "course-details.yaml"
    details = load_yaml(details_file) if details_file.exists() else {}
    unknown = set(details.get("courses", {})) - {c["code"] for c in catalog["courses"]}
    if unknown:
        raise SystemExit(f"course-details.yaml có mã môn không nằm trong catalog: {', '.join(sorted(unknown))}")
    built_at = datetime.now(timezone.utc).strftime("%m/%Y")
    paths = sorted((data / "programs").glob("*.yaml"))
    for path in paths:
        (out / f"{path.stem}.html").write_text(render(load_yaml(path), catalog, details, built_at), encoding="utf-8")
    print(f"Đã viết tài liệu {len(paths)} ngành vào {out}/")


if __name__ == "__main__":
    main()
