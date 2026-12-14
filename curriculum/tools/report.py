#!/usr/bin/env python3
"""Báo cáo thay đổi cho mỗi lần phát hành chương trình đào tạo.

Với mỗi tag <ngành>-<phiên bản> trong git, so với tag trước của cùng ngành, rồi viết:
    <out>/reports/<tag>.html   trang báo cáo (công khai: chỉ ghi số sinh viên, không ghi tên)
    <out>/reports/<tag>.json   cùng nội dung cho máy đọc
    <out>/reports/index.html   lịch sử mọi lần phát hành
Mỗi lần build đều dựng lại cả lịch sử từ git, nên báo cáo cũ không mất khi Pages deploy lại.

Với --tag và --release-notes, ghi thêm báo cáo của tag đó dạng Markdown để làm nội dung GitHub Release.

Cách dùng (trong thư mục curriculum/):
    python tools/report.py --out site
    python tools/report.py --out site --tag cs-2026.3 --release-notes release-notes.md
"""
import argparse
import json
import os
import re
import subprocess
from html import escape
from pathlib import Path

import diff as difftool
import impact
import yaml

TAG_RE = re.compile(r"^([a-z]+)-(\d{4}\.\d+)$")
RISK_CLASS = {"không đổi": "none", "thấp": "low", "trung bình": "mid", "cao": "high"}
TYPE_LABEL = {"added": "Thêm môn", "removed": "Bỏ môn", "moved": "Đổi kỳ", "prerequisites-changed": "Đổi quan hệ",
              "rules-changed": "Đổi quy định", "electives-changed": "Đổi tự chọn"}


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, encoding="utf-8", check=True).stdout.strip()


def releases(data):
    """{ngành: [(phiên bản, tag)]} theo thứ tự phiên bản. Bỏ tag không khớp version trong file."""
    out = {}
    for tag in git("tag", "--list").split():
        m = TAG_RE.match(tag)
        if not m:
            continue
        prog = impact.git_yaml(tag, data / "programs" / f"{m[1]}.yaml")
        if prog and str(prog.get("version")) == m[2]:
            out.setdefault(m[1], []).append((m[2], tag))
    for tags in out.values():
        tags.sort(key=lambda x: tuple(int(p) for p in x[0].split(".")))
    return out


def subscribers(tag):
    """Danh sách người nhận để đếm sinh viên bị ảnh hưởng. Workflow publish đặt SUBSCRIBERS_FILE khi có secret
    SUBSCRIBERS_YAML (email thật không nằm trong Git); không có thì đọc file giả trong repo tại tag."""
    path = os.environ.get("SUBSCRIBERS_FILE")
    if path and Path(path).is_file():
        return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return impact.git_yaml(tag, Path("subscribers.yaml")) or {}


def build(data, slug, tag, prev):
    new = impact.git_yaml(tag, data / "programs" / f"{slug}.yaml")
    cat_new = impact.git_yaml(tag, data / "catalog.yaml")
    subs = subscribers(tag)
    commit = git("rev-list", "-n1", tag)
    meta = {"tag": tag, "previous_tag": prev, "name": new.get("name", new["program"]),
            "date": git("log", "-1", "--format=%cs", tag), "commit": commit}
    if prev is None:
        return {**meta, "first_release": True, "program": new["program"], "to_version": new["version"],
                "total_credits": new["rules"]["total_credits"],
                "course_count": len(difftool.term_map(new))}
    old = impact.git_yaml(prev, data / "programs" / f"{slug}.yaml")
    cat_old = impact.git_yaml(prev, data / "catalog.yaml") or cat_new
    r = impact.assess(old, new, cat_old, cat_new, subs.get("students", []))
    st = r.pop("students")
    r["students"] = {"direct": len(st["direct"]), "indirect": len(st["indirect"])}
    r["validation"] = [i for i in sorted(impact.program_issues(new, impact.course_index(cat_new), "new")) if i[0] == "error"]
    return {**meta, **r, "first_release": False}


# ---------------------------------------------------------------- Markdown (GitHub Release)


def to_markdown(r, site_url=""):
    if r["first_release"]:
        return (f"## Báo cáo phát hành {r['tag']}\n\nPhiên bản đầu tiên của {r['program']}: "
                f"{r['course_count']} môn bắt buộc, {r['total_credits']} tín chỉ.\n")
    lines = [f"## Báo cáo thay đổi {r['program']} {r['from_version']} → {r['to_version']}", "",
             f"**Rủi ro: {r['risk']}**" + (f" ({'; '.join(r['reasons'])})" if r["reasons"] else ""), "",
             "| Chỉ số | Giá trị |", "|---|---|",
             f"| Số thay đổi | {len(r['changes'])} |",
             f"| Môn bị đổi | {len(r['affected_courses'])} |",
             f"| Môn bị kéo theo | {len(r['downstream_courses'])} |",
             f"| Sinh viên ảnh hưởng trực tiếp / gián tiếp | {r['students']['direct']} / {r['students']['indirect']} |",
             f"| Lỗi khi kiểm tra bản mới | {len(r['validation'])} |", ""]
    body = impact.to_markdown({**r, "reasons": [], "students": {"direct": [], "indirect": []}})
    lines += body.splitlines()[2:]   # bỏ dòng tiêu đề và lý do đã có ở trên
    if site_url:
        lines += ["", f"Báo cáo đầy đủ: {site_url}reports/{r['tag']}.html"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- HTML

STYLE = """
:root{--bg:#fff;--fg:#1d2433;--muted:#5d6678;--line:#e3e6ec;--card:#f6f7f9;--accent:#2457c5;
--none:#5d6678;--low:#1f7a4d;--mid:#a86400;--high:#b42318}
@media (prefers-color-scheme:dark){:root{--bg:#14171c;--fg:#e6e8ec;--muted:#9aa3b2;--line:#2a2f38;--card:#1c2027;
--accent:#7aa2ff;--none:#9aa3b2;--low:#5fd08f;--mid:#f0b453;--high:#ff7b72}}
*{box-sizing:border-box}body{margin:0;padding:24px 16px 48px;background:var(--bg);color:var(--fg);
font:15px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}main{max-width:960px;margin:0 auto}
a{color:var(--accent)}h1{font-size:1.6rem;margin:.2em 0}h2{font-size:1.15rem;margin:1.8em 0 .6em}
.meta{color:var(--muted);font-size:.9rem}code{font-size:.92em}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-weight:600;border:1px solid currentColor}
.none{color:var(--none)}.low{color:var(--low)}.mid{color:var(--mid)}.high{color:var(--high)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:16px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.card b{display:block;font-size:1.5rem;font-variant-numeric:tabular-nums}.card span{color:var(--muted);font-size:.85rem}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.93rem}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600}td.num{text-align:right;font-variant-numeric:tabular-nums}
ul{padding-left:1.2em}
"""


def page(title, body):
    return (f"<!doctype html><html lang=\"vi\"><head><meta charset=\"utf-8\">"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{escape(title)}</title>"
            f"<style>{STYLE}</style></head><body><main>{body}</main></body></html>\n")


def badge(risk):
    return f"<span class=\"badge {RISK_CLASS.get(risk, 'none')}\">Rủi ro: {escape(risk)}</span>"


def change_row(c):
    course = escape(c.get("course", "—"))
    if c["type"] == "moved":
        before, after = f"kỳ {c['from_term']}", f"kỳ {c['to_term']}"
    elif c["type"] == "added":
        before, after = "—", f"kỳ {c['term']}"
    elif c["type"] == "removed":
        before, after = f"kỳ {c['term']}", "—"
    elif c["type"] == "prerequisites-changed":
        before, after = ", ".join(c["before"]) or "không có", ", ".join(c["after"]) or "không có"
    elif c["type"] == "rules-changed":
        keys = sorted(k for k in c["after"].keys() | c["before"].keys() if c["before"].get(k) != c["after"].get(k))
        before = "; ".join(f"{k}: {c['before'].get(k)}" for k in keys)
        after = "; ".join(f"{k}: {c['after'].get(k)}" for k in keys)
    else:
        before, after = "", ""
    return (f"<tr><td>{TYPE_LABEL.get(c['type'], c['type'])}</td><td><code>{course}</code></td>"
            f"<td>{escape(str(before))}</td><td>{escape(str(after))}</td></tr>")


def render_report(r, slug, standalone=False, extra=""):
    """standalone: báo cáo đứng riêng (so hai file JSON bằng bundle.py), không có link điều hướng, commit, email."""
    nav = "" if standalone else (
        f"<p class=\"meta\"><a href=\"index.html\">← Lịch sử phát hành</a> · "
        f"<a href=\"../{slug}.html\">Trang ngành</a> · <a href=\"{escape(r['tag'])}.json\">JSON</a></p>")
    commit = f" · commit <code>{r['commit'][:7]}</code>" if r.get("commit") else ""
    if r["first_release"]:
        body = (f"{nav}<h1>{escape(r['name'])} {escape(r['to_version'])}</h1>"
                f"<p class=\"meta\">Tag <code>{escape(r['tag'])}</code> · {r['date']} · commit <code>{r['commit'][:7]}</code></p>"
                f"<p>Phiên bản đầu tiên được phát hành: {r['course_count']} môn bắt buộc, {r['total_credits']} tín chỉ.</p>")
        return page(f"Báo cáo {r['tag']}", body)

    p = [nav, f"<h1>{escape(r['name'])}: {escape(r['from_version'])} → {escape(r['to_version'])}</h1>",
         f"<p class=\"meta\">{'Bản' if standalone else 'Tag'} <code>{escape(r['tag'])}</code> so với <code>{escape(r['previous_tag'])}</code> · "
         f"{r['date']}{commit}</p>",
         f"<p>{badge(r['risk'])}</p>"]
    if r["reasons"]:
        p.append(f"<p class=\"meta\">Lý do: {escape('; '.join(r['reasons']))}.</p>")
    cards = [(len(r["changes"]), "thay đổi"), (len(r["affected_courses"]), "môn bị đổi"),
             (len(r["downstream_courses"]), "môn bị kéo theo"), (r["students"]["direct"], "sinh viên trực tiếp"),
             (r["students"]["indirect"], "sinh viên gián tiếp"), (len(r["validation"]), "lỗi khi kiểm tra")]
    p.append("<div class=\"cards\">" + "".join(f"<div class=\"card\"><b>{n}</b><span>{label}</span></div>" for n, label in cards) + "</div>")

    p.append("<h2>Thay đổi</h2>")
    if r["changes"]:
        p.append("<div class=\"wrap\"><table><tr><th>Loại</th><th>Môn</th><th>Trước</th><th>Sau</th></tr>"
                 + "".join(change_row(c) for c in r["changes"]) + "</table></div>")
    else:
        p.append("<p>Không có thay đổi về môn học hay quy định (chỉ đổi phiên bản hoặc ghi chú).</p>")

    if r["downstream_courses"]:
        items = "".join(f"<li><code>{escape(d['course'])}</code> "
                        f"({'kỳ ' + str(d['term']) if d['term'] else 'tự chọn'})</li>" for d in r["downstream_courses"])
        p.append(f"<h2>Môn bị kéo theo</h2><p class=\"meta\">Các môn cần, trực tiếp hoặc qua chuỗi tiên quyết, "
                 f"một môn vừa bị đổi.</p><ul>{items}</ul>")
    if r["term_credits"]:
        rows = "".join(f"<tr><td>Kỳ {t['term']}</td><td class=\"num\">{t['before']}</td><td class=\"num\">{t['after']}</td>"
                       f"<td class=\"num\">{t['after'] - t['before']:+d}</td></tr>" for t in r["term_credits"])
        p.append("<h2>Tín chỉ từng kỳ</h2><div class=\"wrap\"><table><tr><th>Kỳ</th><th>Trước</th><th>Sau</th>"
                 f"<th>Chênh</th></tr>{rows}</table></div>")
    p.append("<h2>Kiểm tra</h2>")
    p.append("<p>Bản mới không có lỗi nào.</p>" if not r["validation"] else
             "<ul>" + "".join(f"<li>{escape(m)}</li>" for _, m in r["validation"]) + "</ul>")
    for title, key in (("Lỗi hoặc cảnh báo mới xuất hiện", "new_issues"), ("Đã sửa so với bản trước", "fixed_issues")):
        if r[key]:
            p.append(f"<p><b>{title}</b></p><ul>" + "".join(f"<li>{escape(i['message'])}</li>" for i in r[key]) + "</ul>")
    sent = "chưa gửi thông báo" if standalone else "đã nhận email"
    p.append(f"<h2>Sinh viên</h2><p>{r['students']['direct']} sinh viên có môn bị đổi trong kế hoạch học ({sent}), "
             f"{r['students']['indirect']} sinh viên có môn bị kéo theo. Trang công khai chỉ ghi số lượng.</p>")
    p.append(extra)
    return page(f"Báo cáo {r['tag']}", "".join(p))


def render_index(reports):
    rows = []
    for r in sorted(reports, key=lambda r: (r["date"], r["tag"]), reverse=True):
        risk = "phiên bản đầu" if r["first_release"] else r["risk"]
        n = "—" if r["first_release"] else str(len(r["changes"]))
        rows.append(f"<tr><td><a href=\"{escape(r['tag'])}.html\"><code>{escape(r['tag'])}</code></a></td>"
                    f"<td>{escape(r['name'])}</td><td>{r['date']}</td><td class=\"num\">{n}</td>"
                    f"<td><span class=\"{RISK_CLASS.get(risk, 'none')}\">{escape(risk)}</span></td></tr>")
    body = ("<p class=\"meta\"><a href=\"../index.html\">← Tất cả ngành</a></p><h1>Lịch sử phát hành</h1>"
            "<p class=\"meta\">Mỗi dòng là một lần gắn tag, so với lần phát hành trước của cùng ngành.</p>"
            "<div class=\"wrap\"><table><tr><th>Tag</th><th>Ngành</th><th>Ngày</th><th>Thay đổi</th><th>Rủi ro</th></tr>"
            + "".join(rows) + "</table></div>")
    return page("Lịch sử phát hành", body)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="site")
    ap.add_argument("--tag", help="tag đang phát hành, để ghi release notes")
    ap.add_argument("--release-notes", help="file Markdown cho GitHub Release của --tag")
    ap.add_argument("--site-url", default="", help="địa chỉ trang Pages, để gắn link trong release notes")
    args = ap.parse_args()

    data, out = Path(args.data), Path(args.out) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    reports = []
    for slug, tags in releases(data).items():
        prev = None
        for _, tag in tags:
            r = build(data, slug, tag, prev)
            reports.append(r)
            (out / f"{tag}.json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
            (out / f"{tag}.html").write_text(render_report(r, slug), encoding="utf-8")
            if tag == args.tag and args.release_notes:
                Path(args.release_notes).write_text(to_markdown(r, args.site_url), encoding="utf-8")
            prev = tag
    (out / "index.html").write_text(render_index(reports), encoding="utf-8")
    print(f"Đã viết {len(reports)} báo cáo vào {out}/")


if __name__ == "__main__":
    main()
