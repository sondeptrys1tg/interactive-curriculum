#!/usr/bin/env python3
"""Gửi thông báo khi một phiên bản curriculum được publish.

- Kênh chung (MS Teams, Telegram): một tin tóm tắt changelog và link trang curriculum.
- Email: gửi riêng cho từng sinh viên BỊ ẢNH HƯỞNG, tức là có trong kế hoạch học một môn
  nằm trong affected_courses của changes.json. Phiên bản đầu tiên (không có changes.json)
  thì gửi cho mọi sinh viên của ngành.

Kênh nào chưa cấu hình (thiếu biến môi trường) thì bỏ qua, không lỗi:
    TEAMS_WEBHOOK_URL                      webhook của Workflows trong một kênh Teams
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID   bot Telegram và nhóm/kênh nhận tin
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM   máy chủ gửi email

Cách dùng:
    python tools/notify.py --program cs --version 2026.2 --changes changes.json \\
        --subscribers subscribers.yaml --site-url https://.../cs.html
    python tools/notify.py ... --dry-run   # chỉ in ra sẽ gửi gì, không gửi

Mã thoát 1 nếu một kênh đã cấu hình gửi thất bại sau 3 lần thử.
"""
import argparse
import json
import os
import smtplib
import socket
import sys
import time
import urllib.request
from email.message import EmailMessage
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from diff import describe  # noqa: E402


def load_changes(path):
    if path and Path(path).exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return None


def affected_students(subscribers, program, changes):
    students = [s for s in subscribers.get("students", []) if s["program"].lower() == program.lower()]
    if changes is None:
        return students
    affected = set(changes["affected_courses"])
    return [s for s in students if affected & set(s.get("plan", []))]


def summary_lines(program, version, changes):
    if changes is None:
        return [f"Phiên bản đầu tiên của chương trình {program.upper()}."]
    lines = [describe(c) for c in changes["changes"]]
    return lines or ["Không có thay đổi về môn học."]


def retry(fn, what, attempts=3):
    for i in range(attempts):
        try:
            fn()
            return True
        except Exception as e:  # mạng, webhook, SMTP: thử lại rồi báo lỗi
            print(f"  {what}: lần {i + 1} thất bại: {type(e).__name__}: {e}")
            if i < attempts - 1:
                time.sleep(2 ** i)
    return False


def post_json(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        if r.status >= 300:
            raise RuntimeError(f"HTTP {r.status}")


class SMTPv4(smtplib.SMTP):
    """Chỉ kết nối qua IPv4. Runner GitHub Actions không có IPv6, mà khi mọi địa chỉ đều lỗi
    thì Python chỉ báo lỗi IPv6 "Network is unreachable", che mất lỗi thật của IPv4."""

    def _get_socket(self, host, port, timeout):
        addr = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
        return socket.create_connection(addr, timeout, self.source_address)


def teams_payload(title, lines, url):
    body = [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True}]
    body += [{"type": "TextBlock", "text": f"- {l}", "wrap": True, "spacing": "None"} for l in lines]
    card = {"type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "version": "1.4", "body": body}
    if url:
        card["actions"] = [{"type": "Action.OpenUrl", "title": "Xem chương trình", "url": url}]
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--program", required=True, help="mã ngành như trong tag, ví dụ cs")
    ap.add_argument("--version", required=True)
    ap.add_argument("--changes", help="changes.json từ diff.py; bỏ trống nếu là phiên bản đầu tiên")
    ap.add_argument("--subscribers", default="subscribers.yaml")
    ap.add_argument("--site-url", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    changes = load_changes(args.changes)
    with open(args.subscribers, encoding="utf-8") as f:
        subscribers = yaml.safe_load(f)
    students = affected_students(subscribers, args.program, changes)

    title = f"Chương trình {args.program.upper()} {args.version} đã được công bố"
    lines = summary_lines(args.program, args.version, changes)
    lines.append(f"{len(students)} sinh viên bị ảnh hưởng sẽ nhận email riêng.")
    text = "\n".join([title, *[f"- {l}" for l in lines]] + ([args.site_url] if args.site_url else []))
    print(text)

    # Bỏ khoảng trắng và xuống dòng thừa khi dán secret vào GitHub.
    env = {k: v.strip() for k, v in os.environ.items()}
    failed = []

    if env.get("TEAMS_WEBHOOK_URL"):
        print("MS Teams: gửi tin tóm tắt.")
        if not args.dry_run and not retry(lambda: post_json(env["TEAMS_WEBHOOK_URL"], teams_payload(title, lines, args.site_url)), "Teams"):
            failed.append("Teams")
    else:
        print("MS Teams: bỏ qua (chưa có TEAMS_WEBHOOK_URL).")

    if env.get("TELEGRAM_BOT_TOKEN") and env.get("TELEGRAM_CHAT_ID"):
        print("Telegram: gửi tin tóm tắt.")
        url = f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN']}/sendMessage"
        if not args.dry_run and not retry(lambda: post_json(url, {"chat_id": env["TELEGRAM_CHAT_ID"], "text": text}), "Telegram"):
            failed.append("Telegram")
    else:
        print("Telegram: bỏ qua (chưa có TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).")

    smtp_keys = ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM")
    if all(env.get(k) for k in smtp_keys):
        print(f"Email: gửi cho {len(students)} sinh viên bị ảnh hưởng.")
        for s in students:
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = title, env["MAIL_FROM"], s["email"]
            mine = sorted(set(s.get("plan", [])) & set(changes["affected_courses"])) if changes else []
            intro = f"Chào {s['name']},\n\n" + (
                f"Thay đổi này liên quan tới các môn trong kế hoạch học của bạn: {', '.join(mine)}.\n\n" if mine else "")
            msg.set_content(intro + text + "\n")
            if args.dry_run:
                print(f"  - {s['email']}")
                continue

            def send(msg=msg):
                with SMTPv4(env["SMTP_HOST"], int(env.get("SMTP_PORT") or 587), timeout=30) as smtp:
                    smtp.starttls()
                    smtp.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
                    smtp.send_message(msg)
            if not retry(send, f"Email {s['email']}"):
                failed.append(f"Email {s['email']}")
    else:
        print(f"Email: bỏ qua (chưa có {', '.join(smtp_keys)}).")

    if failed:
        print(f"Gửi thất bại: {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
