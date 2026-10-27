#!/usr/bin/env python3
"""Xuất PDF từ trang đã build, bằng Chrome/Chromium headless (runner ubuntu-latest có sẵn Chrome).

Kết quả:
    <site>/pdf/<ngành>.pdf          chương trình đào tạo có diễn giải từng môn (từ handbook/<ngành>.html),
                                    luôn là bản mới nhất nên link cố định dùng được cho web, WordPress
    <site>/pdf/<tag>-thay-doi.pdf   báo cáo thay đổi của tag đang phát hành (nếu có --tag)

Cách dùng (trong thư mục curriculum/, sau handbook.py và report.py):
    python tools/pdf.py --site site
    python tools/pdf.py --site site --tag cs-2026.4
Đường dẫn trình duyệt: biến CHROME, nếu không có thì tìm chrome-headless-shell, google-chrome, chromium trong PATH.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BROWSERS = ("chrome-headless-shell", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")
WINDOWS = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
           r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


def find_chrome():
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    for name in BROWSERS:
        if path := shutil.which(name):
            return path
    for path in WINDOWS:
        if Path(path).exists():
            return path
    sys.exit("Không tìm thấy Chrome/Chromium. Đặt biến CHROME trỏ tới trình duyệt.")


def to_pdf(chrome, html, pdf):
    with tempfile.TemporaryDirectory() as profile:
        # Tắt các kết nối nền (cập nhật, đồng bộ) để Chrome không treo khi mạng bị chặn.
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                        "--no-first-run", "--disable-background-networking", "--disable-component-update", "--disable-sync",
                        f"--user-data-dir={profile}", f"--print-to-pdf={pdf.resolve()}", html.resolve().as_uri()],
                       check=True, capture_output=True, timeout=120)
    if not pdf.exists() or pdf.stat().st_size == 0:
        raise RuntimeError(f"Chrome không tạo được {pdf}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    ap.add_argument("--site", default="site")
    ap.add_argument("--tag", help="tag đang phát hành, để xuất thêm báo cáo thay đổi")
    args = ap.parse_args()

    site = Path(args.site)
    out = site / "pdf"
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(site / "handbook" / f"{p.stem}.html", out / f"{p.stem}.pdf") for p in sorted(Path(args.data, "programs").glob("*.yaml"))]
    if args.tag:
        jobs.append((site / "reports" / f"{args.tag}.html", out / f"{args.tag}-thay-doi.pdf"))

    chrome = find_chrome()
    for html, pdf in jobs:
        if not html.exists():
            sys.exit(f"Thiếu {html}: chạy handbook.py và report.py trước.")
        to_pdf(chrome, html, pdf)
        print(f"{pdf} ({pdf.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
