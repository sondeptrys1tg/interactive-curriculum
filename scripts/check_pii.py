#!/usr/bin/env python3
"""Chặn dữ liệu cá nhân thật lọt vào Git (chạy trong CI, job curriculum). Chỉ dùng thư viện chuẩn.

1. File người nhận (*subscribers*.yaml/yml/json, kể cả fixtures): mọi email phải thuộc tên miền dành cho thử
   (example.com/.org/.net, *.test, *.invalid, *.example, localhost). Danh sách thật để trong secret SUBSCRIBERS_YAML.
2. Mọi file khác: không có địa chỉ hộp thư công cộng (gmail, yahoo, outlook, hotmail, icloud, live) trừ vài địa chỉ
   giả đã biết trong test, và không có địa chỉ ở tên miền trường học (*.edu, *.edu.vn...): tài khoản thử dùng .test,
   email thật đặt qua biến môi trường (PORTAL_ADMINS, PORTAL_DEMO_MEMBERS) hoặc file .env.

    python scripts/check_pii.py            # quét các file Git đang theo dõi; thoát 1 nếu có vi phạm

Lưu ý: script chỉ chặn từ nay về sau. Email đã commit trước đây vẫn nằm trong lịch sử Git cho tới khi viết lại lịch sử.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
TEST_DOMAINS = re.compile(r"(^|\.)(example\.(com|org|net)|test|invalid|example|localhost)$", re.IGNORECASE)
WEBMAIL = re.compile(r"^(gmail|googlemail|yahoo|outlook|hotmail|icloud|live)\.", re.IGNORECASE)
SCHOOL = re.compile(r"(^|\.)edu(\.[a-z]{2})?$", re.IGNORECASE)
# Địa chỉ giả cố ý dùng trong test (kiểm tra che email, từ chối tên miền lạ)
KNOWN_FAKE = {"a@gmail.com", "sinhvien@gmail.com", "s***@gmail.com"}
SUBSCRIBER_FILE = re.compile(r"subscribers[^/]*\.(ya?ml|json)$", re.IGNORECASE)


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout.decode()
    return [p for p in out.split("\0") if p]


def scan(path, text):
    problems = []
    strict = bool(SUBSCRIBER_FILE.search(path))
    for n, line in enumerate(text.splitlines(), 1):
        for m in EMAIL.finditer(line):
            addr, domain = m[0], m[1].lower()
            if strict and not TEST_DOMAINS.search(domain):
                problems.append(f"{path}:{n}: email {addr} không thuộc tên miền thử; danh sách thật để trong secret SUBSCRIBERS_YAML")
            elif not strict and WEBMAIL.match(domain) and addr.lower() not in KNOWN_FAKE:
                problems.append(f"{path}:{n}: địa chỉ hộp thư cá nhân {addr}; dùng tên miền example.com hoặc .test")
            elif not strict and SCHOOL.search(domain):
                problems.append(f"{path}:{n}: địa chỉ ở tên miền trường {addr}; dùng tên miền .test, email thật đặt "
                                "qua biến môi trường hoặc file .env")
    return problems


def main():
    problems = []
    for path in tracked():
        p = Path(path)
        if not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        problems += scan(path, text)
    for line in problems:
        print(f"::error::{line}" if "GITHUB_ACTIONS" in os.environ else line)
    print("Không thấy dữ liệu cá nhân thật." if not problems else f"{len(problems)} chỗ có dữ liệu cá nhân thật.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
