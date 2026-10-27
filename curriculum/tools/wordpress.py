#!/usr/bin/env python3
"""Đăng phiên bản curriculum lên website WordPress qua REST API (có sẵn từ WordPress 4.7).

Mỗi lần publish tag <ngành>-<phiên bản>:
    1. Tải PDF diễn giải từng môn (site/pdf/<ngành>.pdf) lên thư viện Media.
    2. Tạo hoặc cập nhật BÀI VIẾT tin tức của phiên bản: tóm tắt thay đổi, lộ trình, nút tải PDF.
    3. Tạo hoặc cập nhật TRANG cố định chuong-trinh-<ngành>, luôn là phiên bản mới nhất.
Chạy lại cùng tag thì sửa bài cũ, không tạo bài trùng (tìm theo slug).

Cấu hình bằng biến môi trường; thiếu thì bỏ qua, không lỗi (giống các kênh thông báo):
    WP_URL            địa chỉ website, ví dụ https://it.hcmiu.edu.vn
    WP_USER           tài khoản (nên là Editor riêng cho hệ thống)
    WP_APP_PASSWORD   Application Password của tài khoản đó (Users → Profile → Application Passwords)
    WP_STATUS         publish (mặc định) hoặc draft để khoa duyệt trước khi đăng

Kết quả ghi vào --out (JSON: post_url, page_url, pdf_url) để bước gửi thông báo gắn link bài viết.

Cách dùng (trong thư mục curriculum/, sau handbook.py, pdf.py, report.py):
    python tools/wordpress.py --data data --site site --tag cs-2026.4 --out wordpress.json
    python tools/wordpress.py ... --dry-run   # in nội dung sẽ đăng, không gọi API
"""
import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from html import escape
from pathlib import Path

from diff import describe
from export import build_program, credit_text, load_yaml


class WordPress:
    """Gọi REST API qua ?rest_route= để chạy được cả khi website chưa bật đường dẫn đẹp (permalink)."""

    def __init__(self, url, user, password):
        self.base = url.rstrip("/") + "/"
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}", "User-Agent": "interactive-curriculum"}

    def call(self, method, route, params=None, body=None, headers=None):
        query = {"rest_route": route, **(params or {})}
        url = self.base + "?" + urllib.parse.urlencode(query)
        data, hdrs = body, {**self.headers, **(headers or {})}
        if isinstance(body, dict):
            data, hdrs["Content-Type"] = json.dumps(body).encode(), "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {route}: HTTP {e.code}: {e.read()[:300].decode(errors='replace')}") from None

    def find(self, kind, slug):
        status = "inherit" if kind == "media" else "publish,future,draft,pending,private"
        found = self.call("GET", f"/wp/v2/{kind}", {"slug": slug, "status": status, "context": "edit"})
        return found[0] if found else None

    def upsert(self, kind, slug, fields):
        old = self.find(kind, slug)
        route = f"/wp/v2/{kind}/{old['id']}" if old else f"/wp/v2/{kind}"
        return self.call("POST", route, body={**fields, "slug": slug}), bool(old)

    def upload_pdf(self, path, slug, title):
        old = self.find("media", slug)
        if old:  # thay file cũ bằng bản mới
            self.call("DELETE", f"/wp/v2/media/{old['id']}", {"force": "true"})
        media = self.call("POST", "/wp/v2/media", body=path.read_bytes(), headers={
            "Content-Type": "application/pdf", "Content-Disposition": f"attachment; filename={slug}.pdf"})
        self.call("POST", f"/wp/v2/media/{media['id']}", body={"title": title, "slug": slug})
        return media["source_url"]


def roadmap_html(built):
    rows = []
    for t in built["terms"]:
        rows.append(f"<tr><th colspan=\"2\">{escape(t['label'])}</th><th>{t['credits']} TC</th></tr>")
        for c in t["courses"]:
            if "slot" in c:
                rows.append(f"<tr><td></td><td><em>{escape(c['label'])}</em></td><td>{c['credits']} TC</td></tr>")
            else:
                rows.append(f"<tr><td>{escape(c['code'])}</td><td>{escape(c['name'])}</td><td>{credit_text(c)}</td></tr>")
    return "<figure class=\"wp-block-table\"><table>" + "".join(rows) + "</table></figure>"


def changes_html(report):
    if not report or report.get("first_release"):
        return "<p>Đây là phiên bản đầu tiên được công bố trên hệ thống.</p>"
    items = [describe(c) for c in report.get("changes", [])] or ["Không có thay đổi về môn học."]
    return (f"<p>So với phiên bản {escape(report['from_version'])}, mức ảnh hưởng: <strong>{escape(report['risk'])}</strong>.</p>"
            "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>")


def button(url, label):
    return (f"<div class=\"wp-block-buttons\"><div class=\"wp-block-button\">"
            f"<a class=\"wp-block-button__link\" href=\"{escape(url)}\">{escape(label)}</a></div></div>")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    ap.add_argument("--site", default="site", help="thư mục đã build (có pdf/ và reports/)")
    ap.add_argument("--tag", required=True, help="tag đang publish, ví dụ cs-2026.4")
    ap.add_argument("--site-url", default="", help="địa chỉ trang Pages, để gắn link bản web")
    ap.add_argument("--out", help="ghi link kết quả (JSON) vào file này")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    slug, version = args.tag.split("-", 1)
    data, site = Path(args.data), Path(args.site)
    catalog = load_yaml(data / "catalog.yaml")
    built = build_program(load_yaml(data / "programs" / f"{slug}.yaml"), {c["code"]: c for c in catalog["courses"]})
    report_file = site / "reports" / f"{args.tag}.json"
    report = json.loads(report_file.read_text(encoding="utf-8")) if report_file.exists() else None
    pdf = site / "pdf" / f"{slug}.pdf"
    key = args.tag.replace(".", "-")   # WordPress bỏ dấu chấm trong slug

    env = {k: os.environ.get(k, "").strip() for k in ("WP_URL", "WP_USER", "WP_APP_PASSWORD", "WP_STATUS")}
    if not all(env[k] for k in ("WP_URL", "WP_USER", "WP_APP_PASSWORD")) and not args.dry_run:
        print("WordPress: bỏ qua (chưa có WP_URL, WP_USER, WP_APP_PASSWORD).")
        return
    status = env["WP_STATUS"] or "publish"

    title = f"Công bố chương trình đào tạo {built['name']} phiên bản {version}"
    web = f"{args.site_url}{slug}.html" if args.site_url else ""

    def post_body(pdf_url):
        return "".join([
            f"<p>Khoa công bố chương trình đào tạo <strong>{escape(built['name'])}</strong> phiên bản "
            f"<strong>{escape(version)}</strong>, tổng {built['rules']['total_credits']} tín chỉ.</p>",
            "<h2>Thay đổi</h2>", changes_html(report),
            button(pdf_url, "Tải PDF diễn giải từng môn") if pdf_url else "",
            "<h2>Lộ trình theo học kỳ</h2>", roadmap_html(built),
            f"<p>Bản web và dữ liệu JSON: <a href=\"{escape(web)}\">{escape(web)}</a></p>" if web else "",
        ])

    if args.dry_run:
        print(f"[dry-run] Media: {pdf} → {key}-pdf.pdf")
        print(f"[dry-run] Bài viết chuong-trinh-{key} ({status}): {title}")
        print(f"[dry-run] Trang chuong-trinh-{slug}")
        print(post_body("<pdf-url>"))
        return

    wp = WordPress(env["WP_URL"], env["WP_USER"], env["WP_APP_PASSWORD"])
    pdf_url = wp.upload_pdf(pdf, f"{key}-pdf", f"{built['name']} {version} (PDF)") if pdf.exists() else ""
    print(f"WordPress: PDF {pdf_url or 'không có (chưa chạy pdf.py)'}")
    post, existed = wp.upsert("posts", f"chuong-trinh-{key}", {"title": title, "content": post_body(pdf_url), "status": status})
    print(f"WordPress: bài viết {'cập nhật' if existed else 'tạo mới'} {post['link']}")
    page, existed = wp.upsert("pages", f"chuong-trinh-{slug}", {
        "title": f"Chương trình đào tạo {built['name']}",
        "content": (f"<p>Phiên bản hiện hành: <strong>{escape(version)}</strong> "
                    f"(<a href=\"{escape(post['link'])}\">thông báo</a>).</p>"
                    + (button(pdf_url, "Tải PDF diễn giải từng môn") if pdf_url else "") + roadmap_html(built)),
        "status": status})
    print(f"WordPress: trang {'cập nhật' if existed else 'tạo mới'} {page['link']}")
    if args.out:
        Path(args.out).write_text(json.dumps({"post_url": post["link"], "page_url": page["link"], "pdf_url": pdf_url},
                                             ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(f"WordPress: lỗi {e}")
