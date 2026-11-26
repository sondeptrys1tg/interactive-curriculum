#!/usr/bin/env python3
"""Xuất curriculum thành trang web tĩnh và JSON để deploy (GitHub Pages) và để app đọc.

Cách dùng:
    python tools/export.py --data data --out site

Kết quả:
    site/index.html          danh sách các ngành
    site/<ngành>.html        lộ trình từng kỳ, nhóm tự chọn, quan hệ môn
    site/<ngành>.json        cùng nội dung, kèm thông tin môn đầy đủ
    site/catalog.json        danh mục môn
Tin tức, RSS và khung nhúng do tools/news.py viết (chạy sau report.py).
"""
import argparse
import json
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import yaml

LABEL = {"prerequisite": "tiên quyết", "previous": "học trước", "corequisite": "song hành"}


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def course_info(code, courses):
    c = courses[code]
    info = {"code": code, "name": c["name"], "credits": c["credits"]}
    for key in ("theory", "lab"):
        if key in c:
            info[key] = c[key]
    if c.get("counts_toward_total") is False:
        info["counts_toward_total"] = False
    return info


def build_program(prog, courses):
    terms = []
    for t in sorted(prog["terms"], key=lambda t: t["term"]):
        items = []
        for item in t["courses"]:
            if isinstance(item, dict):
                items.append({"slot": item["slot"], "label": item.get("label", item["slot"]), "credits": item["credits"]})
            else:
                items.append(course_info(item, courses))
        terms.append({
            "term": t["term"],
            "label": t.get("label", f"Kỳ {t['term']}"),
            "kind": t.get("kind", "main"),
            "credits": sum(i["credits"] for i in items if i.get("counts_toward_total", True)),
            "courses": items,
        })
    electives = []
    for g in prog.get("electives", []):
        entry = {k: v for k, v in g.items() if k != "courses"}
        entry["courses"] = [course_info(c, courses) for c in g.get("courses", [])]
        electives.append(entry)
    return {
        "program": prog["program"],
        "name": prog.get("name", prog["program"]),
        "version": prog["version"],
        "source": prog.get("source"),
        "rules": prog["rules"],
        "terms": terms,
        "electives": electives,
        "relations": prog.get("relations", []),
    }


STYLE = """
:root { color-scheme: light dark; --fg:#1b1f24; --muted:#59636e; --bg:#fff; --card:#f6f8fa; --line:#d1d9e0; --accent:#0969da; }
@media (prefers-color-scheme: dark) { :root { --fg:#e6edf3; --muted:#9198a1; --bg:#0d1117; --card:#151b23; --line:#3d444d; --accent:#4493f8; } }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 1100px; padding: 24px 16px 48px; font: 15px/1.5 system-ui, sans-serif; color: var(--fg); background: var(--bg); }
a { color: var(--accent); }
h1 { margin: 0 0 4px; font-size: 26px; }
.meta { color: var(--muted); margin: 0 0 24px; }
.grid { display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(250px, 100%), 1fr)); }
.term { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 12px; }
.term h3 { margin: 0 0 8px; font-size: 15px; display: flex; justify-content: space-between; gap: 8px; }
.term h3 span { color: var(--muted); font-weight: 400; white-space: nowrap; }
.summer { border-style: dashed; }
ul { margin: 0; padding: 0; list-style: none; }
li { padding: 3px 0; border-top: 1px solid var(--line); display: flex; justify-content: space-between; gap: 8px; }
li:first-child { border-top: 0; }
code { font-size: 13px; }
.slot { font-style: italic; color: var(--muted); }
.cr { color: var(--muted); white-space: nowrap; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--line); }
.wrap { overflow-x: auto; }
"""


def page(title, body):
    return (f"<!doctype html><html lang=\"vi\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{escape(title)}</title><style>{STYLE}</style>"
            f"<link rel=\"alternate\" type=\"application/rss+xml\" title=\"Tin tức chương trình đào tạo\" href=\"feed.xml\">"
            f"</head><body>{body}</body></html>\n")


def credit_text(c):
    if "theory" in c and "lab" in c:
        return f"{c['credits']} TC ({c['theory']},{c['lab']})"
    return f"{c['credits']} TC"


def render_program(p, built_at):
    parts = ["<p><a href=\"index.html\">← Tất cả ngành</a></p>",
             f"<h1>{escape(p['name'])}</h1>",
             (f"<p class=\"meta\">Phiên bản {escape(p['version'])} · {p['rules']['total_credits']} tín chỉ · "
              f"<a href=\"{escape(p['program'].lower())}.json\">JSON</a> · "
              f"<a href=\"pdf/{escape(p['program'].lower())}.pdf\">PDF diễn giải từng môn</a> · "
              f"<a href=\"xlsx/{escape(p['program'].lower())}.xlsx\">File Excel để sửa</a> · cập nhật {built_at}</p>"),
             "<h2>Lộ trình</h2><div class=\"grid\">"]
    for t in p["terms"]:
        cls = "term summer" if t["kind"] == "summer" else "term"
        rows = []
        for c in t["courses"]:
            if "slot" in c:
                rows.append(f"<li><span class=\"slot\">{escape(c['label'])}</span><span class=\"cr\">{c['credits']} TC</span></li>")
            else:
                rows.append(f"<li><span><code>{escape(c['code'])}</code> {escape(c['name'])}</span>"
                            f"<span class=\"cr\">{credit_text(c)}</span></li>")
        parts.append(f"<section class=\"{cls}\"><h3>{escape(t['label'])}<span>{t['credits']} TC</span></h3>"
                     f"<ul>{''.join(rows)}</ul></section>")
    parts.append("</div>")

    for g in p["electives"]:
        title = "Tự chọn tự do" if g["kind"] == "free" else f"Nhóm tự chọn: {g['group']}"
        parts.append(f"<h2>{escape(title)}</h2>")
        if g.get("note"):
            parts.append(f"<p class=\"meta\">{escape(g['note'])}</p>")
        if g["courses"]:
            rows = "".join(f"<li><span><code>{escape(c['code'])}</code> {escape(c['name'])}</span>"
                           f"<span class=\"cr\">{credit_text(c)}</span></li>" for c in g["courses"])
            parts.append(f"<div class=\"term\"><ul>{rows}</ul></div>")

    if p["relations"]:
        parts.append("<h2>Quan hệ môn</h2><div class=\"wrap\"><table><tr><th>Môn</th><th>Cần</th><th>Loại</th><th>Đã đối chiếu</th></tr>")
        for r in p["relations"]:
            parts.append(f"<tr><td><code>{escape(r['to'])}</code></td><td><code>{escape(r['from'])}</code></td>"
                         f"<td>{LABEL[r['type']]}</td><td>{'có' if r.get('verified', True) else 'chưa'}</td></tr>")
        parts.append("</table></div>")
    return page(f"{p['name']} {p['version']}", "".join(parts))


def render_index(programs, built_at):
    rows = "".join(f"<li><a href=\"{escape(p['program'].lower())}.html\">{escape(p['name'])}</a>"
                   f"<span class=\"cr\">{escape(p['version'])} · {p['rules']['total_credits']} TC</span></li>"
                   for p in programs)
    body = (f"<h1>Chương trình đào tạo</h1><p class=\"meta\">Cập nhật {built_at} · "
            f"<a href=\"tin-tuc/index.html\">Tin tức</a> · <a href=\"feed.xml\">RSS</a> · "
            f"<a href=\"reports/index.html\">Lịch sử phát hành và báo cáo thay đổi</a></p>"
            f"<div class=\"term\"><ul>{rows}</ul></div>")
    return page("Chương trình đào tạo", body)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="site")
    args = ap.parse_args()

    data, out = Path(args.data), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    catalog = load_yaml(data / "catalog.yaml")
    courses = {c["code"]: c for c in catalog["courses"]}
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    programs = []
    for path in sorted((data / "programs").glob("*.yaml")):
        p = build_program(load_yaml(path), courses)
        programs.append(p)
        slug = path.stem
        (out / f"{slug}.json").write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / f"{slug}.html").write_text(render_program(p, built_at), encoding="utf-8")

    (out / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "index.html").write_text(render_index(programs, built_at), encoding="utf-8")
    print(f"Đã xuất {len(programs)} ngành vào {out}/")


if __name__ == "__main__":
    main()
