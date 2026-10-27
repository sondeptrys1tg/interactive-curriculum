#!/usr/bin/env python3
"""Tài liệu chương trình đào tạo có diễn giải từng môn, dạng HTML để in ra PDF (tools/pdf.py).

Nối hai nguồn bằng mã môn:
    data/programs/<ngành>.yaml   cấu trúc: kỳ nào học môn nào, nhóm tự chọn, quan hệ môn
    data/catalog.yaml            tên, tín chỉ, lý thuyết/thực hành, song hành
    data/course-details.yaml     mô tả, nội dung chính, trạng thái bản nháp / chính thức

Kết quả:
    <out>/handbook/<ngành>.html  bìa, tổng quan, lộ trình, rồi mỗi môn một mục

Cách dùng (trong thư mục curriculum/):
    python tools/handbook.py --data data --out site
"""
import argparse
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from export import build_program, credit_text, load_yaml

KIND = {"prerequisite": "Tiên quyết (phải đạt)", "previous": "Học trước", "corequisite": "Song hành"}
CATALOG_KEYS = {"prerequisites": "prerequisite", "previous": "previous", "corequisites": "corequisite"}

STYLE = """
@page { size: A4; margin: 18mm 16mm 20mm; @bottom-center { content: counter(page) " / " counter(pages); font: 9pt system-ui, sans-serif; color: #59636e; } }
@page :first { @bottom-center { content: none; } }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 820px; padding: 24px 16px; font: 11pt/1.5 system-ui, "Segoe UI", Roboto, sans-serif; color: #1b1f24; background: #fff; }
h1 { font-size: 26pt; margin: 0 0 8px; } h2 { font-size: 16pt; margin: 0 0 10px; border-bottom: 2px solid #0969da; padding-bottom: 4px; }
h3 { font-size: 12.5pt; margin: 0 0 4px; }
a { color: #0969da; text-decoration: none; }
.cover { min-height: 240mm; display: flex; flex-direction: column; justify-content: center; }
.cover .sub { font-size: 14pt; color: #59636e; }
.cover dl { margin-top: 32px; display: grid; grid-template-columns: max-content 1fr; gap: 6px 16px; }
.cover dt { color: #59636e; } .cover dd { margin: 0; font-weight: 600; }
.section { break-before: page; }
.note { background: #fff8c5; border: 1px solid #d4a72c; border-radius: 6px; padding: 8px 12px; font-size: 10pt; }
table { border-collapse: collapse; width: 100%; font-size: 10pt; margin-bottom: 12px; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid #d1d9e0; vertical-align: top; }
th { background: #f6f8fa; } tr { break-inside: avoid; }
td.num { text-align: right; white-space: nowrap; }
.term-title { background: #eef3fb; font-weight: 600; }
.course { border: 1px solid #d1d9e0; border-radius: 6px; padding: 10px 14px; margin: 0 0 10px; break-inside: avoid; }
.course .meta { color: #59636e; font-size: 9.5pt; margin-bottom: 6px; }
.course ul { margin: 4px 0 0; padding-left: 18px; }
.rel { font-size: 9.5pt; margin-top: 6px; }
.badge { display: inline-block; font-size: 8pt; font-weight: 600; padding: 0 6px; border-radius: 999px; border: 1px solid #9a6700; color: #9a6700; vertical-align: middle; }
code { font-size: 9.5pt; }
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
    order, where = [], {}
    for t in built["terms"]:
        for c in t["courses"]:
            if "code" in c:
                if c["code"] not in where:
                    order.append(c["code"])
                where.setdefault(c["code"], []).append(t["label"])
    for g in built["electives"]:
        label = f"Tự chọn nhóm {g['group']}"
        for c in g["courses"]:
            if c["code"] not in where:
                order.append(c["code"])
            where.setdefault(c["code"], []).append(label)
    return [c for c in order if c in courses], where


def link(code, names):
    return f"<a href=\"#{escape(code)}\"><code>{escape(code)}</code></a> {escape(names.get(code, ''))}"


def render(prog, catalog, details, built_at):
    courses = {c["code"]: c for c in catalog["courses"]}
    built = build_program(prog, courses)
    names = {code: c["name"] for code, c in courses.items()}
    defaults = details.get("defaults", {})
    info = details.get("courses", {})
    order, where = course_sections(built, courses)
    rels = [r for r in relations_for(prog, courses) if r[0] in where or r[1] in where]
    drafts = [c for c in order if {**defaults, **info.get(c, {})}.get("status", "draft") != "official"]
    rules = built["rules"]

    parts = [
        "<section class=\"cover\">",
        f"<p class=\"sub\">Chương trình đào tạo</p><h1>{escape(built['name'])}</h1>",
        f"<p class=\"sub\">Phiên bản {escape(built['version'])}</p>",
        "<dl>",
        f"<dt>Tổng tín chỉ</dt><dd>{rules['total_credits']}</dd>",
        f"<dt>Số học kỳ</dt><dd>{len(built['terms'])}</dd>",
        f"<dt>Số môn được diễn giải</dt><dd>{len(order)}</dd>",
        f"<dt>Nguồn</dt><dd>{escape(built.get('source') or '')}</dd>",
        f"<dt>Ngày xuất</dt><dd>{built_at}</dd>",
        "</dl></section>",
    ]

    parts.append("<section class=\"section\"><h2>1. Tổng quan và quy định</h2><table>")
    parts.append(f"<tr><th>Tổng tín chỉ tốt nghiệp</th><td>{rules['total_credits']}</td></tr>")
    parts.append(f"<tr><th>Tín chỉ mỗi kỳ chính</th><td>{rules['min_credits_per_term']} đến {rules['max_credits_per_term']}</td></tr>")
    if "max_credits_summer" in rules:
        parts.append(f"<tr><th>Tín chỉ tối đa kỳ hè</th><td>{rules['max_credits_summer']}</td></tr>")
    thesis = rules.get("thesis")
    if thesis:
        extra = "; ".join(thesis.get("other", []))
        parts.append(f"<tr><th>Điều kiện làm luận văn</th><td>{link(thesis['course'], names)}: tích lũy tối thiểu "
                     f"{thesis['min_accumulated_credits']} tín chỉ{'; ' + escape(extra) if extra else ''}</td></tr>")
    parts.append("</table>")
    if drafts:
        parts.append(f"<p class=\"note\">{len(drafts)}/{len(order)} môn đang dùng mô tả <b>bản nháp</b> "
                     f"(đánh dấu <span class=\"badge\">Bản nháp</span>), chờ thay bằng đề cương chính thức của khoa.</p>")
    parts.append("</section>")

    parts.append("<section class=\"section\"><h2>2. Lộ trình theo học kỳ</h2><table>"
                 "<tr><th>Mã môn</th><th>Tên môn</th><th class=\"num\">Tín chỉ (LT,TH)</th></tr>")
    for t in built["terms"]:
        summer = " (kỳ hè)" if t["kind"] == "summer" else ""
        parts.append(f"<tr class=\"term-title\"><td colspan=\"2\">{escape(t['label'])}{summer}</td>"
                     f"<td class=\"num\">{t['credits']} TC</td></tr>")
        for c in t["courses"]:
            if "slot" in c:
                parts.append(f"<tr><td></td><td><i>{escape(c['label'])}</i></td><td class=\"num\">{c['credits']} TC</td></tr>")
            else:
                parts.append(f"<tr><td>{link(c['code'], {})}</td><td>{escape(c['name'])}</td>"
                             f"<td class=\"num\">{credit_text(c)}</td></tr>")
    parts.append("</table>")
    for g in built["electives"]:
        title = "Tự chọn tự do" if g["kind"] == "free" else f"Nhóm tự chọn {g['group']}"
        parts.append(f"<h3>{escape(title)}</h3>")
        if g.get("note"):
            parts.append(f"<p>{escape(g['note'])}</p>")
        if g["courses"]:
            parts.append("<table>" + "".join(f"<tr><td>{link(c['code'], {})}</td><td>{escape(c['name'])}</td>"
                                             f"<td class=\"num\">{credit_text(c)}</td></tr>" for c in g["courses"]) + "</table>")
    parts.append("</section>")

    parts.append("<section class=\"section\"><h2>3. Diễn giải từng môn học</h2>")
    for code in order:
        c = courses[code]
        d = {**defaults, **info.get(code, {})}
        badge = "" if d.get("status") == "official" else " <span class=\"badge\">Bản nháp</span>"
        theory_lab = f" (lý thuyết {c['theory']}, thực hành {c['lab']})" if "theory" in c and "lab" in c else ""
        pt = " · không tính vào tổng tín chỉ" if c.get("counts_toward_total") is False else ""
        parts.append(f"<article class=\"course\" id=\"{escape(code)}\"><h3><code>{escape(code)}</code> "
                     f"{escape(c['name'])}{badge}</h3>"
                     f"<div class=\"meta\">{c['credits']} tín chỉ{theory_lab} · {escape(', '.join(where[code]))}{pt}</div>")
        if d.get("description"):
            parts.append(f"<p>{escape(d['description'])}</p>")
        else:
            parts.append("<p><i>Chưa có mô tả.</i></p>")
        if d.get("topics"):
            parts.append("<b>Nội dung chính</b><ul>" + "".join(f"<li>{escape(t)}</li>" for t in d["topics"]) + "</ul>")
        needs = [(a, k) for a, b, k in rels if b == code]
        unlocks = [(b, k) for a, b, k in rels if a == code and b in where]
        if needs:
            parts.append("<div class=\"rel\"><b>Điều kiện:</b> " + "; ".join(
                f"{KIND[k]}: {link(a, names)}" for a, k in needs) + "</div>")
        if unlocks:
            parts.append("<div class=\"rel\"><b>Là điều kiện cho:</b> " + ", ".join(link(b, names) for b, _ in unlocks) + "</div>")
        if d.get("status") == "official" and d.get("source"):
            parts.append(f"<div class=\"rel\">Nguồn: {escape(d['source'])}</div>")
        parts.append("</article>")
    parts.append("</section>")

    title = f"{built['name']} {built['version']}: chương trình đào tạo"
    return (f"<!doctype html><html lang=\"vi\"><head><meta charset=\"utf-8\">"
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
    built_at = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    paths = sorted((data / "programs").glob("*.yaml"))
    for path in paths:
        (out / f"{path.stem}.html").write_text(render(load_yaml(path), catalog, details, built_at), encoding="utf-8")
    print(f"Đã viết tài liệu {len(paths)} ngành vào {out}/")


if __name__ == "__main__":
    main()
