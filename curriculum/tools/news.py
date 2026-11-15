#!/usr/bin/env python3
"""Tin tức phát hành trên GitHub Pages, kèm RSS, JSON Feed và khung nhúng (thay cho WordPress).

Mỗi tag <ngành>-<phiên bản> là một bài tin: tóm tắt thay đổi, số sinh viên bị ảnh hưởng, lộ trình,
nút tải PDF. Mỗi lần build đều dựng lại mọi bài từ git (giống report.py), nên bài cũ không mất.

    <out>/tin-tuc/<tag>.html     bài tin của một lần phát hành
    <out>/tin-tuc/index.html     danh sách bài, link RSS và mã nhúng cho các bên khác
    <out>/feed.xml               RSS 2.0 mọi ngành;  feed-<ngành>.xml  RSS một ngành
    <out>/news.json              JSON Feed 1.1 (https://jsonfeed.org) cho app hoặc hệ thống khác
    <out>/embed.html             danh sách gọn để nhúng bằng iframe;  embed-<ngành>.html  một ngành

Nội dung công khai: chỉ ghi số sinh viên, không ghi tên hay email.

Cách dùng (trong thư mục curriculum/, sau export.py và report.py):
    python tools/news.py --data data --out site --site-url https://<user>.github.io/<repo>/
"""
import argparse
import json
from datetime import datetime, timezone
from email.utils import format_datetime
from html import escape
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import report as rp
from diff import describe
from export import build_program, load_yaml
from wordpress import roadmap_html

EMBED_ITEMS = 5
NEWS_STYLE = """
.lead{font-size:1.05rem}.notice{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.btns{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0}
.btn{display:inline-block;padding:8px 14px;border-radius:8px;border:1px solid var(--accent);text-decoration:none}
.btn.primary{background:var(--accent);color:var(--bg)}
figure{margin:0;overflow-x:auto}figure th[colspan]{padding-top:14px;color:var(--fg)}
.items{list-style:none;padding:0;margin:0}.items li{padding:12px 0;border-bottom:1px solid var(--line)}
.items a.t{font-weight:600}.items p{margin:4px 0 0;color:var(--muted);font-size:.92rem}
pre{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px;overflow-x:auto;font-size:.85rem}
"""


def news_page(title, body, feed=None, embed=False):
    """Trang theo phong cách báo cáo; embed: nền trong suốt, link mở tab mới, không điều hướng."""
    head_extra = (f"<link rel=\"alternate\" type=\"application/rss+xml\" title=\"{escape(title)}\" href=\"{escape(feed)}\">"
                  if feed else "")
    if embed:
        head_extra += "<base target=\"_blank\">"
        extra_css = "body{background:transparent;padding:8px 4px}main{max-width:none}"
    else:
        extra_css = ""
    html = rp.page(title, body)
    return html.replace("</style>", NEWS_STYLE + extra_css + "</style>" + head_extra, 1)


def summary(r):
    """Một đoạn văn bản thường cho RSS, JSON Feed và danh sách bài."""
    if r["first_release"]:
        return (f"Phiên bản đầu tiên của {r['name']}: {r['course_count']} môn bắt buộc, "
                f"{r['total_credits']} tín chỉ.")
    lines = [describe(c) for c in r["changes"]]
    head = (f"So với phiên bản {r['from_version']}: {len(r['changes'])} thay đổi, mức ảnh hưởng {r['risk']}."
            if lines else f"So với phiên bản {r['from_version']}: không đổi môn học hay quy định.")
    more = f" và {len(lines) - 3} thay đổi khác" if len(lines) > 3 else ""
    return head + (" " + "; ".join(lines[:3]) + more + "." if lines else "")


def article(r, item, prog, newer):
    slug, tag = item["program"], r["tag"]
    p = [f"<p class=\"meta\"><a href=\"index.html\">← Tin tức</a> · <a href=\"../{slug}.html\">Trang ngành</a></p>",
         f"<h1>{escape(item['title'])}</h1>",
         f"<p class=\"meta\">{item['date'][:10]} · tag <code>{escape(tag)}</code></p>"]
    if newer:
        p.append(f"<p class=\"notice\">Đã có phiên bản mới hơn: <a href=\"{escape(newer['tag'])}.html\">"
                 f"{escape(newer['title'])}</a>.</p>")
    p.append(f"<p class=\"lead\">Khoa công bố chương trình đào tạo <strong>{escape(prog['name'])}</strong> "
             f"phiên bản <strong>{escape(prog['version'])}</strong>, tổng {prog['rules']['total_credits']} tín chỉ.</p>")

    p.append("<h2>Thay đổi</h2>")
    if r["first_release"]:
        p.append("<p>Đây là phiên bản đầu tiên được công bố trên hệ thống.</p>")
    else:
        p.append(f"<p>So với phiên bản {escape(r['from_version'])}, mức ảnh hưởng: {rp.badge(r['risk'])}</p>")
        items = [describe(c) for c in r["changes"]] or ["Không có thay đổi về môn học hay quy định."]
        p.append("<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>")
        if r["downstream_courses"]:
            codes = ", ".join(d["course"] for d in r["downstream_courses"])
            p.append(f"<p>Môn bị kéo theo qua chuỗi tiên quyết: {escape(codes)}.</p>")
        p.append(f"<p>{r['students']['direct']} sinh viên có môn bị đổi trong kế hoạch học đã nhận email riêng; "
                 f"{r['students']['indirect']} sinh viên có môn bị kéo theo.</p>")

    btns = []
    if not newer:  # trên Pages chỉ có PDF của phiên bản mới nhất
        btns.append(f"<a class=\"btn primary\" href=\"../pdf/{slug}.pdf\">Tải PDF diễn giải từng môn</a>")
    btns.append(f"<a class=\"btn\" href=\"../reports/{escape(tag)}.html\">Báo cáo thay đổi đầy đủ</a>")
    if not newer:
        btns.append(f"<a class=\"btn\" href=\"../{slug}.html\">Bản web và JSON</a>")
    p.append("<div class=\"btns\">" + "".join(btns) + "</div>")

    p.append("<h2>Lộ trình theo học kỳ</h2>")
    p.append(roadmap_html(prog))
    return news_page(item["title"], "".join(p), feed="../feed.xml")


def item_list(items, base):
    """Danh sách bài; base là đường dẫn từ trang đang viết tới thư mục tin-tuc/."""
    if not items:
        return "<p>Chưa có bài nào.</p>"
    return "<ul class=\"items\">" + "".join(
        f"<li><span class=\"meta\">{it['date'][:10]}</span><br><a class=\"t\" href=\"{base}{escape(it['tag'])}.html\">"
        f"{escape(it['title'])}</a><p>{escape(it['summary'])}</p></li>" for it in items) + "</ul>"


def index_page(items, programs, site_url):
    abs_ = site_url or "<địa chỉ Pages>/"
    feeds = " · ".join([f"<a href=\"../feed.xml\">RSS mọi ngành</a>"]
                       + [f"<a href=\"../feed-{s}.xml\">RSS {escape(n)}</a>" for s, n in programs]
                       + ["<a href=\"../news.json\">JSON Feed</a>"])
    snippet = (f"<iframe src=\"{abs_}embed.html\" title=\"Tin tức chương trình đào tạo\"\n"
               f"        style=\"width:100%;height:420px;border:0\" loading=\"lazy\"></iframe>")
    body = ("<p class=\"meta\"><a href=\"../index.html\">← Tất cả ngành</a> · "
            "<a href=\"../reports/index.html\">Lịch sử phát hành</a></p>"
            "<h1>Tin tức chương trình đào tạo</h1>"
            f"<p class=\"meta\">{feeds}</p>"
            + item_list(items, "")
            + "<h2>Nhúng vào website khác</h2>"
            "<p><b>RSS</b>: dán link <code>" + escape(abs_) + "feed.xml</code> (hoặc <code>feed-&lt;ngành&gt;.xml</code>) "
            "vào block RSS của WordPress, block RSS của Moodle, hoặc dịch vụ tự động hóa (Zapier, Make).</p>"
            "<p><b>Khung nhúng</b>: chèn đoạn sau vào trang (Google Sites: Nhúng → Mã nhúng). Một ngành thì đổi "
            "<code>embed.html</code> thành <code>embed-&lt;ngành&gt;.html</code>.</p>"
            f"<pre>{escape(snippet)}</pre>"
            "<p><b>JSON</b>: app đọc <code>" + escape(abs_) + "news.json</code> (chuẩn JSON Feed 1.1); "
            "trường <code>_curriculum</code> có ngành, phiên bản, mức ảnh hưởng, số thay đổi.</p>")
    return news_page("Tin tức chương trình đào tạo", body, feed="../feed.xml")


def embed_page(items, title):
    body = item_list(items[:EMBED_ITEMS], "tin-tuc/") + "<p class=\"meta\"><a href=\"tin-tuc/index.html\">Tất cả tin →</a></p>"
    return news_page(title, body, feed="feed.xml", embed=True)


def rss(items, title, site_url, self_name):
    def tag(name, value):
        return f"<{name}>{xml_escape(value)}</{name}>"

    now = format_datetime(datetime.now(timezone.utc))
    entries = []
    for it in items:
        entries.append("<item>" + tag("title", it["title"]) + tag("link", it["url"])
                       + f"<guid isPermaLink=\"true\">{xml_escape(it['url'])}</guid>"
                       + tag("pubDate", format_datetime(datetime.fromisoformat(it["date"])))
                       + tag("category", it["program_name"]) + tag("description", it["summary"]) + "</item>")
    return ("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
            "<rss version=\"2.0\" xmlns:atom=\"http://www.w3.org/2005/Atom\"><channel>"
            + tag("title", title) + tag("link", f"{site_url}tin-tuc/index.html")
            + tag("description", "Thông báo mỗi lần phát hành phiên bản chương trình đào tạo")
            + "<language>vi</language>" + tag("lastBuildDate", now)
            + f"<atom:link href=\"{xml_escape(site_url + self_name)}\" rel=\"self\" type=\"application/rss+xml\"/>"
            + "".join(entries) + "</channel></rss>\n")


def json_feed(items, site_url):
    return {
        "version": "https://jsonfeed.org/version/1.1",
        "title": "Tin tức chương trình đào tạo",
        "home_page_url": f"{site_url}tin-tuc/index.html",
        "feed_url": f"{site_url}news.json",
        "language": "vi",
        "items": [{
            "id": it["url"], "url": it["url"], "title": it["title"], "summary": it["summary"],
            "content_text": it["summary"], "date_published": it["date"], "tags": [it["program_name"]],
            "_curriculum": {"program": it["program"], "version": it["version"], "tag": it["tag"],
                            "risk": it["risk"], "changes": it["changes"],
                            "students_direct": it["students_direct"], "students_indirect": it["students_indirect"],
                            "report_url": f"{site_url}reports/{it['tag']}.html"},
        } for it in items],
    }


def collect(data, site):
    """Mọi bài tin, mới nhất trước, kèm chương trình ở đúng tag để vẽ lộ trình."""
    current_catalog = load_yaml(data / "catalog.yaml")
    out = []
    for slug, tags in rp.releases(data).items():
        prev, chain = None, []
        for version, tag in tags:
            f = site / "reports" / f"{tag}.json"
            r = json.loads(f.read_text(encoding="utf-8")) if f.exists() else rp.build(data, slug, tag, prev)
            prog_yaml = rp.impact.git_yaml(tag, data / "programs" / f"{slug}.yaml")
            catalog = rp.impact.git_yaml(tag, data / "catalog.yaml") or current_catalog
            prog = build_program(prog_yaml, {c["code"]: c for c in catalog["courses"]})
            item = {"program": slug, "program_name": prog["name"], "version": version, "tag": tag,
                    "title": f"Công bố chương trình đào tạo {prog['name']} phiên bản {version}",
                    "date": rp.git("log", "-1", "--format=%cI", tag), "summary": summary(r),
                    "risk": "phiên bản đầu" if r["first_release"] else r["risk"],
                    "changes": 0 if r["first_release"] else len(r["changes"]),
                    "students_direct": 0 if r["first_release"] else r["students"]["direct"],
                    "students_indirect": 0 if r["first_release"] else r["students"]["indirect"]}
            chain.append((item, r, prog))
            prev = tag
        for i, (item, r, prog) in enumerate(chain):
            newer = chain[-1][0] if i < len(chain) - 1 else None
            out.append((item, r, prog, newer))
    out.sort(key=lambda x: (x[0]["date"], x[0]["tag"]), reverse=True)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="site")
    ap.add_argument("--site-url", default="", help="địa chỉ trang Pages, kết thúc bằng /; RSS cần link tuyệt đối")
    args = ap.parse_args()

    data, site = Path(args.data), Path(args.out)
    site_url = args.site_url if not args.site_url or args.site_url.endswith("/") else args.site_url + "/"
    if not site_url:
        print("Cảnh báo: không có --site-url, link trong RSS và JSON Feed là link tương đối.")
    news = site / "tin-tuc"
    news.mkdir(parents=True, exist_ok=True)

    entries = collect(data, site)
    items = []
    for item, r, prog, newer in entries:
        item["url"] = f"{site_url}tin-tuc/{item['tag']}.html"
        (news / f"{item['tag']}.html").write_text(article(r, item, prog, newer), encoding="utf-8")
        items.append(item)

    programs = sorted({(it["program"], it["program_name"]) for it in items})
    (news / "index.html").write_text(index_page(items, programs, site_url), encoding="utf-8")
    title = "Tin tức chương trình đào tạo"
    (site / "feed.xml").write_text(rss(items, title, site_url, "feed.xml"), encoding="utf-8")
    (site / "embed.html").write_text(embed_page(items, title), encoding="utf-8")
    for slug, name in programs:
        mine = [it for it in items if it["program"] == slug]
        (site / f"feed-{slug}.xml").write_text(rss(mine, f"{title}: {name}", site_url, f"feed-{slug}.xml"), encoding="utf-8")
        (site / f"embed-{slug}.html").write_text(embed_page(mine, f"{title}: {name}"), encoding="utf-8")
    (site / "news.json").write_text(json.dumps(json_feed(items, site_url), ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Đã viết {len(items)} bài tin, RSS, JSON Feed và khung nhúng vào {site}/")


if __name__ == "__main__":
    main()
