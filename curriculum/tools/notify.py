#!/usr/bin/env python3
"""Gửi thông báo khi một phiên bản curriculum được publish.

- Kênh chung (MS Teams, Telegram, Zalo): một tin tóm tắt changelog, link bài viết, PDF và trang curriculum.
- Email: gửi riêng cho từng sinh viên BỊ ẢNH HƯỞNG, tức là có trong kế hoạch học một môn
  nằm trong affected_courses của changes.json. Phiên bản đầu tiên (không có changes.json)
  thì gửi cho mọi sinh viên của ngành.
- Zalo: tin tóm tắt tới các user trong ZALO_USER_IDS (ví dụ cán bộ lớp), và tin riêng tới sinh viên bị
  ảnh hưởng có zalo_id trong subscribers.yaml. Zalo OA chỉ nhắn được cho người đã quan tâm OA và có
  tương tác gần đây; muốn nhắn không giới hạn phải dùng ZNS (trả phí, mẫu tin được Zalo duyệt).

Kênh nào chưa cấu hình (thiếu biến môi trường) thì bỏ qua, không lỗi:
    TEAMS_WEBHOOK_URL                      webhook của Workflows trong một kênh Teams
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID   bot Telegram và nhóm/kênh nhận tin
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM   máy chủ gửi email
    ZALO_ACCESS_TOKEN                      access token của Zalo Official Account (hết hạn sau ~25 giờ), hoặc
    ZALO_APP_ID, ZALO_APP_SECRET, ZALO_REFRESH_TOKEN   để tự lấy access token mới mỗi lần chạy.
        Refresh token chỉ dùng được một lần: token mới được ghi vào file ZALO_REFRESH_TOKEN_OUT
        (nếu đặt) để workflow lưu lại vào secret.
    ZALO_USER_IDS                          danh sách user id nhận tin tóm tắt, cách nhau dấu phẩy

Cách dùng:
    python tools/notify.py --program cs --version 2026.2 --changes changes.json \\
        --subscribers subscribers.yaml --site-url https://.../cs.html \\
        --article-url https://.../chuong-trinh-cs-2026-2/ --pdf-url https://.../pdf/cs.pdf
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
import urllib.parse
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


ZALO_OAUTH = "https://oauth.zaloapp.com/v4/oa/access_token"
ZALO_SEND = "https://openapi.zalo.me/v3.0/oa/message/cs"


def zalo_token(env):
    """Access token Zalo OA: dùng thẳng ZALO_ACCESS_TOKEN, hoặc đổi refresh token lấy token mới."""
    if env.get("ZALO_ACCESS_TOKEN"):
        return env["ZALO_ACCESS_TOKEN"]
    form = urllib.parse.urlencode({"app_id": env["ZALO_APP_ID"], "refresh_token": env["ZALO_REFRESH_TOKEN"],
                                   "grant_type": "refresh_token"}).encode()
    req = urllib.request.Request(ZALO_OAUTH, data=form, headers={
        "Content-Type": "application/x-www-form-urlencoded", "secret_key": env["ZALO_APP_SECRET"]})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)
    if "access_token" not in res:
        raise RuntimeError(f"Zalo không cấp token: {res}")
    if env.get("ZALO_REFRESH_TOKEN_OUT") and res.get("refresh_token"):
        Path(env["ZALO_REFRESH_TOKEN_OUT"]).write_text(res["refresh_token"], encoding="utf-8")
    return res["access_token"]


def zalo_send(token, user_id, text):
    body = {"recipient": {"user_id": user_id}, "message": {"text": text[:2000]}}
    req = urllib.request.Request(ZALO_SEND, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "access_token": token})
    with urllib.request.urlopen(req, timeout=20) as r:
        res = json.load(r)
    if res.get("error") != 0:   # Zalo trả HTTP 200 kể cả khi lỗi, mã lỗi nằm trong body
        raise RuntimeError(f"Zalo lỗi {res.get('error')}: {res.get('message')}")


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
    ap.add_argument("--article-url", default="", help="bài viết trên website (WordPress)")
    ap.add_argument("--pdf-url", default="", help="PDF diễn giải từng môn")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    changes = load_changes(args.changes)
    with open(args.subscribers, encoding="utf-8") as f:
        subscribers = yaml.safe_load(f)
    students = affected_students(subscribers, args.program, changes)

    title = f"Chương trình {args.program.upper()} {args.version} đã được công bố"
    lines = summary_lines(args.program, args.version, changes)
    lines.append(f"{len(students)} sinh viên bị ảnh hưởng sẽ nhận email riêng.")
    links = [f"{label}: {url}" for label, url in (("Bài viết", args.article_url), ("PDF diễn giải từng môn", args.pdf_url),
                                                  ("Trang chương trình", args.site_url)) if url]
    text = "\n".join([title, *[f"- {l}" for l in lines], *links])
    print(text)

    # Bỏ khoảng trắng và xuống dòng thừa khi dán secret vào GitHub.
    env = {k: v.strip() for k, v in os.environ.items()}
    failed = []

    if env.get("TEAMS_WEBHOOK_URL"):
        print("MS Teams: gửi tin tóm tắt.")
        if not args.dry_run and not retry(lambda: post_json(env["TEAMS_WEBHOOK_URL"], teams_payload(title, lines + links, args.site_url)), "Teams"):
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

    zalo_auth = env.get("ZALO_ACCESS_TOKEN") or all(env.get(k) for k in ("ZALO_APP_ID", "ZALO_APP_SECRET", "ZALO_REFRESH_TOKEN"))
    zalo_ids = [u.strip() for u in env.get("ZALO_USER_IDS", "").split(",") if u.strip()]
    zalo_students = [s for s in students if s.get("zalo_id")]
    if zalo_auth and (zalo_ids or zalo_students):
        print(f"Zalo: gửi tin tóm tắt cho {len(zalo_ids)} người, tin riêng cho {len(zalo_students)} sinh viên bị ảnh hưởng.")
        if not args.dry_run:
            token = None

            def get_token():
                nonlocal token
                token = zalo_token(env)
            if not retry(get_token, "Zalo token"):
                failed.append("Zalo")
            else:
                for uid in zalo_ids:
                    if not retry(lambda uid=uid: zalo_send(token, uid, text), f"Zalo {uid}"):
                        failed.append(f"Zalo {uid}")
                for s in zalo_students:
                    msg = f"Chào {s['name']}, chương trình học của bạn có thay đổi.\n\n{text}"
                    if not retry(lambda s=s, msg=msg: zalo_send(token, s["zalo_id"], msg), f"Zalo {s['id']}"):
                        failed.append(f"Zalo {s['id']}")
    else:
        print("Zalo: bỏ qua (chưa có ZALO_ACCESS_TOKEN hoặc ZALO_APP_ID/ZALO_APP_SECRET/ZALO_REFRESH_TOKEN, "
              "hoặc chưa có người nhận ZALO_USER_IDS / zalo_id).")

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
