#!/usr/bin/env python3
"""Gửi thông báo khi một phiên bản curriculum được publish.

- Kênh chung (MS Teams, Telegram, Zalo): một tin tóm tắt changelog, link bài viết, PDF và trang curriculum.
- Email riêng, nội dung theo từng người (subscribers.yaml):
    sinh viên có môn bị đổi trong kế hoạch học (trực tiếp), hoặc có môn bị kéo theo vì cần một môn vừa đổi
    (gián tiếp, cần --report); giảng viên phụ trách môn bị đổi, bị kéo theo hoặc đổi đề cương (cần --report
    cho hai trường hợp sau). Mỗi email chỉ liệt kê thay đổi liên quan tới người nhận.
  Phiên bản đầu tiên (không có changes.json) thì gửi cho mọi sinh viên của ngành.
  --report là JSON của `bundle.py compare` (môn bị kéo theo, đề cương đổi).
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
    SMTP_STARTTLS=0                        tắt STARTTLS (chỉ cho máy chủ thử như Mailpit trong CI)

--channels giới hạn các kênh được gửi. Khi publish gửi qua Delivery Service (tools/send_notifications.sh),
dịch vụ lo email, Telegram, Teams; notify.py chỉ còn gửi Zalo (--channels zalo).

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


DETAIL_LABEL = {"description": "mô tả", "objectives": "mục tiêu", "outcomes": "CLO", "topics": "nội dung",
                "prerequisites_text": "điều kiện ghi trong đề cương", "assessment": "đánh giá", "reading": "tài liệu",
                "status": "trạng thái", "source": "nguồn"}


def course_lines(code, changes, pulled, details, with_details):
    """Các dòng thay đổi liên quan tới một môn."""
    lines = [describe(c) for c in (changes or {}).get("changes", []) if c.get("course") == code]
    if code in pulled and not lines:
        lines.append(f"{code} cần (trực tiếp hoặc qua chuỗi tiên quyết) một môn vừa bị đổi, nên lịch học có thể bị ảnh hưởng")
    if with_details and code in details:
        lines.append(f"Đề cương {code} được cập nhật: {', '.join(DETAIL_LABEL.get(f, f) for f in details[code]['fields'])}")
    return lines


def personal_emails(subscribers, program, changes, report):
    """[(người nhận, loại, các dòng thay đổi liên quan)] cho sinh viên và giảng viên."""
    report = report or {}
    affected = set((changes or {}).get("affected_courses", []))
    pulled = {d["course"] for d in report.get("downstream_courses", [])}
    details = {d["course"]: d for d in report.get("details_changes", [])}
    out = []
    for s in subscribers.get("students", []):
        if s["program"].lower() != program.lower():
            continue
        plan = set(s.get("plan", []))
        if changes is None:
            out.append((s, "sinh viên", []))
            continue
        mine = sorted(plan & (affected | pulled))
        if mine:
            kind = "sinh viên" if plan & affected else "sinh viên (gián tiếp)"
            out.append((s, kind, [l for c in mine for l in course_lines(c, changes, pulled, details, False)]))
    if changes is not None:
        for t in subscribers.get("teachers", []):
            mine = sorted(set(t.get("courses", [])) & (affected | pulled | set(details)))
            if mine:
                out.append((t, "giảng viên", [l for c in mine for l in course_lines(c, changes, pulled, details, True)]))
    return out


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
    with urllib.request.urlopen(req, timeout=20) as r:  # nosec B310
        if r.status >= 300:
            raise RuntimeError(f"HTTP {r.status}")


CHANNELS = ("teams", "telegram", "zalo", "email")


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
    with urllib.request.urlopen(req, timeout=20) as r:  # nosec B310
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
    with urllib.request.urlopen(req, timeout=20) as r:  # nosec B310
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
    ap.add_argument("--report", help="JSON của bundle.py compare: thêm sinh viên gián tiếp và giảng viên có môn đổi đề cương")
    ap.add_argument("--site-url", default="")
    ap.add_argument("--article-url", default="", help="bài viết trên website (WordPress)")
    ap.add_argument("--pdf-url", default="", help="PDF diễn giải từng môn")
    ap.add_argument("--channels", default=",".join(CHANNELS),
                    help=f"các kênh được gửi, cách nhau dấu phẩy (mặc định: {','.join(CHANNELS)})")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    chans = {c.strip() for c in args.channels.split(",") if c.strip()}
    unknown = chans - set(CHANNELS)
    if unknown:
        ap.error(f"kênh không có: {', '.join(sorted(unknown))}")

    changes = load_changes(args.changes)
    with open(args.subscribers, encoding="utf-8") as f:
        subscribers = yaml.safe_load(f)
    students = affected_students(subscribers, args.program, changes)
    report = load_changes(args.report)
    emails = personal_emails(subscribers, args.program, changes, report)
    n_teachers = sum(1 for _, kind, _ in emails if kind == "giảng viên")

    title = f"Chương trình {args.program.upper()} {args.version} đã được công bố"
    lines = summary_lines(args.program, args.version, changes)
    lines.append(f"{len(emails) - n_teachers} sinh viên và {n_teachers} giảng viên liên quan sẽ nhận email riêng.")
    links = [f"{label}: {url}" for label, url in (("Bài viết", args.article_url), ("PDF diễn giải từng môn", args.pdf_url),
                                                  ("Trang chương trình", args.site_url)) if url]
    text = "\n".join([title, *[f"- {l}" for l in lines], *links])
    print(text)

    # Bỏ khoảng trắng và xuống dòng thừa khi dán secret vào GitHub.
    env = {k: v.strip() for k, v in os.environ.items()}
    failed = []

    if "teams" not in chans:
        print("MS Teams: không gửi ở đây (--channels).")
    elif env.get("TEAMS_WEBHOOK_URL"):
        print("MS Teams: gửi tin tóm tắt.")
        if not args.dry_run and not retry(lambda: post_json(env["TEAMS_WEBHOOK_URL"], teams_payload(title, lines + links, args.site_url)), "Teams"):
            failed.append("Teams")
    else:
        print("MS Teams: bỏ qua (chưa có TEAMS_WEBHOOK_URL).")

    if "telegram" not in chans:
        print("Telegram: không gửi ở đây (--channels).")
    elif env.get("TELEGRAM_BOT_TOKEN") and env.get("TELEGRAM_CHAT_ID"):
        print("Telegram: gửi tin tóm tắt.")
        url = f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN']}/sendMessage"
        if not args.dry_run and not retry(lambda: post_json(url, {"chat_id": env["TELEGRAM_CHAT_ID"], "text": text}), "Telegram"):
            failed.append("Telegram")
    else:
        print("Telegram: bỏ qua (chưa có TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).")

    zalo_auth = env.get("ZALO_ACCESS_TOKEN") or all(env.get(k) for k in ("ZALO_APP_ID", "ZALO_APP_SECRET", "ZALO_REFRESH_TOKEN"))
    zalo_ids = [u.strip() for u in env.get("ZALO_USER_IDS", "").split(",") if u.strip()]
    zalo_students = [s for s in students if s.get("zalo_id")]
    if "zalo" not in chans:
        print("Zalo: không gửi ở đây (--channels).")
    elif zalo_auth and (zalo_ids or zalo_students):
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
    if "email" not in chans:
        print("Email: không gửi ở đây (--channels).")
    elif all(env.get(k) for k in smtp_keys) or args.dry_run:
        print(f"Email: gửi riêng cho {len(emails)} người.")
        for person, kind, mine in emails:
            msg = EmailMessage()
            teacher = kind == "giảng viên"
            subject = (f"[{args.program.upper()} {args.version}] Thay đổi liên quan tới môn thầy/cô phụ trách" if teacher
                       else f"[{args.program.upper()} {args.version}] Thay đổi trong kế hoạch học của bạn" if mine else title)
            msg["Subject"], msg["From"], msg["To"] = subject, env.get("MAIL_FROM", "dry-run"), person["email"]
            greet = f"Kính gửi thầy/cô {person['name']}," if teacher else f"Chào {person['name']},"
            mine_text = ("Thay đổi liên quan tới " + ("các môn thầy/cô phụ trách" if teacher else "kế hoạch học của bạn")
                         + ":\n" + "\n".join(f"- {l}" for l in mine) + "\n\n") if mine else ""
            msg.set_content(f"{greet}\n\n{mine_text}Toàn bộ thay đổi của phiên bản:\n{text}\n")
            if args.dry_run:
                print(f"  - {kind}: {person['email']}" + "".join(f"\n      {l}" for l in mine))
                continue

            def send(msg=msg):
                with SMTPv4(env["SMTP_HOST"], int(env.get("SMTP_PORT") or 587), timeout=30) as smtp:
                    if env.get("SMTP_STARTTLS", "1") != "0":
                        smtp.starttls()
                    smtp.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
                    smtp.send_message(msg)
            if not retry(send, f"Email {person['email']}"):
                failed.append(f"Email {person['email']}")
    else:
        print(f"Email: bỏ qua (chưa có {', '.join(smtp_keys)}).")

    if failed:
        print(f"Gửi thất bại: {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
