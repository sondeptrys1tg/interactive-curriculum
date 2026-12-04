#!/usr/bin/env python3
"""Test end-to-end phần phân phối (12/2026) trên stack Docker Compose thật (compose.yaml + compose.test.yaml).

    docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait
    python tests/distribution_e2e.py           # chạy sau hoặc độc lập với tests/e2e.py

Các tình huống:
  1. Tự đăng ký trên /subscribe: email sai bị từ chối; thư xác nhận đi qua outbox; mở link (GET) KHÔNG xác nhận,
     chỉ bấm nút (POST) mới xác nhận; đăng ký lại bằng email đã có không đổi được lựa chọn của người đó.
  2. Khoa tự kết nối kênh: cấu hình sai bị từ chối; token được mã hóa trong DB và chỉ hiện dạng che; gửi thử.
  3. Phát hành cs-2026.2: đúng người theo chủ đề (theo dõi cả ngành, theo dõi môn bị kéo theo); người chưa xác nhận
     không nhận; Discord/Telegram đi bằng tài khoản của khoa; Zalo token hết hạn thì tự đổi bằng refresh token;
     Messenger token bị thu hồi thì tài khoản 'failing', tin CHỜ (không tăng số lần thử, không dead), khoa dán
     token mới thì tin đi ngay; email có List-Unsubscribe (RFC 8058).
  4. Ngành của khoa chưa kết nối Zalo: không tạo tin Zalo, báo trong unavailable_channels.
  5. Bản tin tuần: người chọn 'weekly' không nhận tin ngay; gom tuần ra đúng một thư; chạy lại không gửi thêm.
  6. Hủy một chạm (POST /unsubscribe), /metrics, ngắt kết nối kênh và nhật ký.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

import psycopg

HERE = Path(__file__).resolve().parent
SERVICE = HERE.parent
API = os.environ.get("API_URL", "http://localhost:8080")
MAILPIT = os.environ.get("MAILPIT_URL", "http://localhost:8025")
MOCK = os.environ.get("MOCK_URL", "http://localhost:9000")
MOCK_IN = "http://mock-chat:9000"        # địa chỉ máy chủ giả nhìn từ trong mạng compose
DB = os.environ.get("E2E_DATABASE_URL", "postgresql://delivery:delivery@localhost:5432/delivery")
SECRET, ADMIN = "test-secret", "test-admin"
ADMIN_H = {"Authorization": f"Bearer {ADMIN}"}
FACULTY = "cntt"

failures = []
results = {}


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


def http(method, url, body=None, headers=None, form=False):
    data, headers = None, dict(headers or {})
    if body is not None:
        if form:
            data = urlencode(body, doseq=True).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode(errors="replace")


def wait(cond, what, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.5)
    check(False, f"hết giờ chờ: {what}")
    return None


def inbox(to=None, subject=None):
    _, page = http("GET", f"{MAILPIT}/api/v1/messages?limit=500")
    return [m for m in page["messages"]
            if (to is None or any(t["Address"] == to for t in m["To"]))
            and (subject is None or subject.lower() in m["Subject"].lower())]


def mail_text(msg_id):
    _, m = http("GET", f"{MAILPIT}/api/v1/message/{msg_id}")
    return m["Text"]


def link(text, path):
    m = re.search(rf"(http\S+/{path}\?token=[\w-]+)", text)
    return m.group(1).replace("http://localhost:8080", API) if m else None


def send_event(program, version):
    cmd = [sys.executable, str(SERVICE / "send_event.py"), "event", "--url", f"{API}/events", "--program", program,
           "--version", version, "--changes", str(HERE / "fixtures" / "changes-cs-2026.2.json"),
           "--report", str(HERE / "fixtures" / "report-cs-2026.2.json"),
           "--site-url", f"https://example.test/{program}.html"]
    p = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, "DELIVERY_SECRET": SECRET}, check=False)
    out = p.stdout.strip()
    return json.loads(out.split(": ", 1)[1]) if out.startswith("HTTP 202") else {"error": out + p.stderr}


def signup(**form):
    return http("POST", f"{API}/subscribe", form, form=True)


def by_status(conn, tag):
    rows = conn.execute("SELECT channel, status, count(*) FROM deliveries WHERE event_id = %s GROUP BY 1, 2",
                        (tag,)).fetchall()
    out = {}
    for ch, st, n in rows:
        out.setdefault(ch, {})[st] = n
    return out


def confirm_by_mail(email):
    msgs = wait(lambda: inbox(email, "Xác nhận"), f"thư xác nhận tới {email}")
    url = link(mail_text(msgs[0]["ID"]), "confirm") if msgs else None
    token = url.split("token=")[1] if url else ""
    return url, token


def main():
    end = time.time() + 90
    while time.time() < end:
        try:
            if http("GET", f"{API}/healthz")[0] == 200:
                break
        except OSError:
            time.sleep(1)
    conn = psycopg.connect(DB, autocommit=True)
    conn.execute("TRUNCATE deliveries, digest_items, digest_runs, events, channel_accounts, program_faculties, "
                 "channel_audit")
    conn.execute("DELETE FROM subscribers WHERE id LIKE 'DIST-%' OR source = 'web'")
    http("POST", f"{MOCK}/admin/reset", {})
    http("DELETE", f"{MAILPIT}/api/v1/messages")

    print("1. Tự đăng ký và xác nhận hai bước")
    status, page = http("GET", f"{API}/subscribe")
    check(status == 200 and 'name="email"' in page.replace("name=email", 'name="email"'), "trang /subscribe mở được")
    status, page = signup(email="khong-phai-email", kind="follower", programs="cs", mode="all", frequency="now")
    check(status == 400 and "Email không hợp lệ" in page, "email sai → 400, báo lỗi trên form")
    status, _ = signup(email="theodoi@example.test", name="Người theo dõi", kind="follower", programs="cs",
                       mode="all", frequency="now")
    check(status == 202, "đăng ký người theo dõi cả ngành CS → 202")
    url, tok_follow = confirm_by_mail("theodoi@example.test")
    check(url is not None, "thư xác nhận có link /confirm")
    row = conn.execute("SELECT confirmed, source, channels FROM subscribers WHERE lower(email) = 'theodoi@example.test'"
                       ).fetchone()
    check(row == (False, "web", ["email"]), f"chưa xác nhận thì confirmed = false ({row})")
    status, page = http("GET", url)
    confirmed = conn.execute("SELECT confirmed FROM subscribers WHERE token = %s", (tok_follow,)).fetchone()[0]
    check(status == 200 and "<form method=post" in page and not confirmed,
          "mở link (GET, như trình quét link của hộp thư) KHÔNG xác nhận, chỉ hiện nút")
    status, page = http("POST", f"{API}/confirm", {"token": tok_follow}, form=True)
    confirmed = conn.execute("SELECT confirmed FROM subscribers WHERE token = %s", (tok_follow,)).fetchone()[0]
    check(status == 200 and confirmed, "bấm nút (POST) thì xác nhận")

    time.sleep(2.5)   # CONFIRM_COOLDOWN_SECONDS=2 trong compose.test.yaml
    status, _ = signup(email="TheoDoi@example.test", kind="follower", courses="MA001IU", mode="affected",
                       frequency="weekly")
    row = conn.execute("SELECT mode, frequency, courses FROM subscribers WHERE token = %s", (tok_follow,)).fetchone()
    check(status == 202 and row == ("all", "now", []),
          f"đăng ký lại bằng email đã có (khác hoa thường): không đổi lựa chọn của người đó ({row})")
    check(bool(wait(lambda: inbox("theodoi@example.test", "Link quản lý"), "thư link quản lý")),
          "người đã xác nhận nhận thư 'link quản lý' thay vì thư xác nhận")
    n = conn.execute("SELECT count(*) FROM subscribers WHERE lower(email) = 'theodoi@example.test'").fetchone()[0]
    check(n == 1, "không tạo người thứ hai")
    time.sleep(2.5)
    before = len(inbox("theodoi@example.test"))
    for _ in range(5):
        signup(email="theodoi@example.test", kind="follower", programs="cs", mode="all")
    time.sleep(1.5)
    extra = len(inbox("theodoi@example.test")) - before
    check(extra == 1, f"gửi form 5 lần liền: chỉ 1 thư (giới hạn 1 thư mỗi CONFIRM_COOLDOWN_SECONDS), thực tế {extra}")

    # Người theo dõi môn IT017IU (bị kéo theo trong cs-2026.2), sinh viên chọn bản tin tuần, người không xác nhận.
    signup(email="mon@example.test", kind="follower", courses="it017iu", mode="affected", frequency="now")
    signup(email="tuan@example.test", kind="student", program="cs", courses="IT013IU", mode="affected",
           frequency="weekly")
    signup(email="chuaxacnhan@example.test", kind="follower", programs="cs", mode="all", frequency="now")
    for email in ("mon@example.test", "tuan@example.test"):
        _, t = confirm_by_mail(email)
        http("POST", f"{API}/confirm", {"token": t}, form=True)
    courses = conn.execute("SELECT courses FROM subscribers WHERE lower(email) = 'mon@example.test'").fetchone()[0]
    check(courses == ["IT017IU"], f"mã môn chuẩn hóa chữ hoa ({courses})")

    print("2. Khoa tự kết nối tài khoản kênh")
    status, body = http("PUT", f"{API}/faculties/{FACULTY}/programs", {"programs": ["cs"]}, ADMIN_H)
    check(status == 200 and body["programs"] == ["cs"], "gán ngành CS cho khoa cntt")
    status, body = http("GET", f"{API}/faculties/{FACULTY}/channels")
    check(status == 401, "API kênh cần token quản trị")
    status, body = http("PUT", f"{API}/faculties/{FACULTY}/channels/teams", {"config": {}}, ADMIN_H)
    check(status == 400 and "Thiếu" in body["detail"], f"thiếu trường bắt buộc → 400 ({body})")
    status, body = http("PUT", f"{API}/faculties/{FACULTY}/channels/email",
                        {"config": {"host": "smtp.x", "port": 22, "mail_from": "a@b"}}, ADMIN_H)
    check(status == 400, "cổng SMTP lạ (22) → 400")
    status, body = http("PUT", f"{API}/faculties/Bad_Faculty/channels/discord", {"config": {}}, ADMIN_H)
    check(status in (400, 404), "mã khoa sai → từ chối")
    accounts = {
        "discord": {"webhooks": {"cs": f"{MOCK_IN}/discord/1/khoa-discord-token"}},
        "telegram": {"token": "khoa-telegram-token", "chat_id": "-200"},
        "zalo": {"access_token": "revoked", "refresh_token": "good-refresh", "app_id": "1", "app_secret": "s3cret"},
        "messenger": {"page_token": "revoked", "tag": "ACCOUNT_UPDATE"},
    }
    for ch, config in accounts.items():
        status, body = http("PUT", f"{API}/faculties/{FACULTY}/channels/{ch}", {"config": config, "actor": "duyet@khoa"},
                            ADMIN_H)
        check(status == 200, f"kết nối {ch} ({body if status != 200 else 'ok'})")
    raw = " ".join(r[0] for r in conn.execute("SELECT config FROM channel_accounts").fetchall())
    check("khoa-telegram-token" not in raw and "khoa-discord-token" not in raw and "s3cret" not in raw,
          "token lưu trong DB đã mã hóa (không thấy bản rõ)")
    status, body = http("GET", f"{API}/faculties/{FACULTY}/channels", headers=ADMIN_H)
    text = json.dumps(body)
    check(status == 200 and "khoa-telegram-token" not in text and "s3cret" not in text and body["encryption"],
          "danh sách kênh chỉ hiện dạng che")
    connected = sorted(c["channel"] for c in body["channels"] if c["connected"])
    check(connected == ["discord", "messenger", "telegram", "zalo"], f"4 kênh đã kết nối ({connected})")
    status, body = http("POST", f"{API}/faculties/{FACULTY}/channels/discord/test", {"actor": "duyet@khoa"}, ADMIN_H)
    check(status == 200 and body["ok"], f"gửi thử Discord thành công ({body})")
    status, body = http("POST", f"{API}/faculties/{FACULTY}/channels/messenger/test", {"address": "m-test"}, ADMIN_H)
    check(status == 200 and not body["ok"] and "190" in body["error"], f"gửi thử Messenger token hỏng báo lỗi ({body})")
    status, body = http("PUT", f"{API}/faculties/{FACULTY}/channels/messenger",
                        {"config": {"page_token": "revoked", "tag": "ACCOUNT_UPDATE"}, "actor": "duyet@khoa"}, ADMIN_H)
    _, mock = http("GET", f"{MOCK}/admin/messages")
    check(len(mock["discord"]) == 1 and mock["discord"][0]["allowed_mentions"] == {"parse": []},
          "tin thử tới Discord, không ping @everyone")

    # Người nhận có Zalo/Messenger (nạp từ danh sách của khoa: tự đăng ký chỉ có email).
    people = {"followers": [{"id": "DIST-Z1", "name": "Người dùng Zalo", "email": "zalo1@example.test",
                             "programs": ["cs"], "mode": "all", "zalo_user_id": "z-1", "messenger_psid": "m-1",
                             "channels": ["email", "zalo", "messenger"]}],
              "students": [{"id": "DIST-CE1", "name": "SV CE", "email": "ce1@example.test", "program": "CE",
                            "plan": ["IT013IU"], "zalo_user_id": "z-ce", "channels": ["email", "zalo"]}]}
    status, body = http("POST", f"{API}/subscribers/import", people, ADMIN_H)
    check(status == 200, f"nạp người nhận có Zalo/Messenger ({body})")

    print("3. Phát hành cs-2026.2")
    t0 = time.time()
    body = send_event("cs", "2026.2")
    check(body.get("faculty") == FACULTY and body.get("digest") == 1,
          f"sự kiện thuộc khoa cntt, 1 mục bản tin tuần ({ {k: body.get(k) for k in ('created', 'digest', 'faculty')} })")
    rcpt = {r[0] for r in conn.execute("SELECT DISTINCT address FROM deliveries WHERE event_id = 'cs-2026.2' "
                                       "AND channel = 'email'").fetchall()}
    check(rcpt == {"theodoi@example.test", "mon@example.test", "zalo1@example.test"},
          f"email đúng 3 người: theo dõi cả ngành, theo dõi môn bị kéo theo, người dùng Zalo ({sorted(rcpt)})")
    check("chuaxacnhan@example.test" not in rcpt and "tuan@example.test" not in rcpt,
          "người chưa xác nhận và người chọn bản tin tuần không nhận tin ngay")

    def settled():
        s = by_status(conn, "cs-2026.2")
        ok = all(s.get(ch) == {"sent": 1} for ch in ("discord", "telegram", "teams", "zalo")) and \
            s.get("email") == {"sent": 3}
        return s if ok and s.get("messenger") == {"pending": 1} else None
    s = wait(settled, "các kênh gửi xong, Messenger chờ", 60)
    check(s is not None, f"Discord, Telegram, Teams, Zalo, 3 email đã gửi; Messenger đang chờ ({by_status(conn, 'cs-2026.2')})")
    _, mock = http("GET", f"{MOCK}/admin/messages")
    tg = [m for m in mock["telegram"] if m["chat_id"] == "-200"]
    check(len(tg) == 1 and tg[0]["token"] == "khoa-telegram-token", "Telegram đi bằng bot và nhóm của khoa")
    check(len(mock["discord"]) == 2 and mock["discord"][1]["token"] == "khoa-discord-token", "Discord đi bằng webhook của khoa")
    check(len(mock["teams"]) == 1, "Teams khoa chưa kết nối → dùng tài khoản chung")
    check(len(mock["zalo"]) == 1 and mock["zalo"][0]["token"] == "fresh-1" and mock["oauth"] == 1,
          "Zalo: token hết hạn → tự đổi bằng refresh token rồi gửi")
    z = mock["zalo"][0]["message"]["text"] if mock["zalo"] else ""
    check(len(z) <= 900 and "preferences?token=" in z, f"tin Zalo bản ngắn ({len(z)} ký tự) có link đổi cách nhận")
    msgr = conn.execute("SELECT status, attempts, last_error FROM deliveries WHERE event_id = 'cs-2026.2' "
                        "AND channel = 'messenger'").fetchone()
    check(msgr[0] == "pending" and msgr[1] == 0, f"Messenger: tin chờ, không tăng số lần thử ({msgr})")
    acct = conn.execute("SELECT status, last_error FROM channel_accounts WHERE faculty = %s AND channel = 'messenger'",
                        (FACULTY,)).fetchone()
    check(acct[0] == "failing" and "190" in (acct[1] or ""), f"tài khoản Messenger của khoa → failing ({acct})")
    msgs = inbox("theodoi@example.test", "CS 2026.2")
    if msgs:
        _, headers = http("GET", f"{MAILPIT}/api/v1/message/{msgs[0]['ID']}/headers")
        lu = headers.get("List-Unsubscribe", [""])[0]
        check("/unsubscribe?token=" in lu and headers.get("List-Unsubscribe-Post") == ["List-Unsubscribe=One-Click"],
              "email có List-Unsubscribe và List-Unsubscribe-Post (RFC 8058)")
    else:
        check(False, "không thấy email cs-2026.2 của người theo dõi")

    status, body = http("PUT", f"{API}/faculties/{FACULTY}/channels/messenger",
                        {"config": {"page_token": "khoa-page-token", "tag": "ACCOUNT_UPDATE"}, "actor": "duyet@khoa"},
                        ADMIN_H)
    check(status == 200 and body["resumed"] == 1, f"khoa dán token mới: 1 tin chờ được đưa lại ({body})")
    t1 = time.time()
    ok = wait(lambda: by_status(conn, "cs-2026.2").get("messenger") == {"sent": 1}, "Messenger gửi sau khi sửa token", 30)
    _, mock = http("GET", f"{MOCK}/admin/messages")
    m = mock["messenger"][0] if mock["messenger"] else {}
    check(bool(ok) and m.get("token") == "khoa-page-token" and m.get("tag") == "ACCOUNT_UPDATE",
          "Messenger gửi bằng token mới, kèm message tag")
    results["release"] = {"seconds_all_but_messenger": round(t1 - t0, 2), "messenger_recovered_seconds": round(time.time() - t1, 2),
                          "by_channel": by_status(conn, "cs-2026.2")}

    print("4. Ngành CE: khoa chưa kết nối Zalo")
    body = send_event("ce", "2026.2")
    check(body.get("unavailable_channels") == {"zalo": 1} and body.get("faculty") is None,
          f"không tạo tin Zalo, báo 1 tin thiếu kênh ({body.get('unavailable_channels')})")

    print("5. Bản tin tuần")
    status, body = http("POST", f"{API}/digest/run", {}, ADMIN_H)
    check(status == 200 and body["created"] == 1, f"gom tuần: 1 thư ({body})")
    got = wait(lambda: inbox("tuan@example.test", "Bản tin"), "thư bản tin tuần")
    check(bool(got) and "cs-2026.2" in got[0]["Subject"], "sinh viên chọn bản tin tuần nhận đúng một thư có cs-2026.2")
    status, body = http("POST", f"{API}/digest/run", {}, ADMIN_H)
    check(body.get("created") == 0, "chạy lại gom tuần: không tạo thêm")
    time.sleep(1.5)
    check(len(inbox("tuan@example.test", "Bản tin")) == 1, "hộp thư vẫn một bản tin")

    print("6. Hủy một chạm, số liệu, ngắt kết nối")
    req = urllib.request.Request(f"{API}/unsubscribe?token={tok_follow}", data=b"List-Unsubscribe=One-Click",
                                 method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=10) as r:
        check(r.status == 200, "POST /unsubscribe (nút hủy của Gmail/Outlook) → 200")
    active = conn.execute("SELECT active FROM subscribers WHERE token = %s", (tok_follow,)).fetchone()[0]
    check(active is False, "người đó đã hủy nhận")
    _, text = http("GET", f"{API}/metrics")
    check('delivery_channel_accounts{channel="messenger",status="connected"} 1' in text, "/metrics có tài khoản kênh")
    check("delivery_subscribers{" in text and "delivery_digest_pending 0" in text, "/metrics có người nhận và bản tin")
    status, body = http("DELETE", f"{API}/faculties/{FACULTY}/channels/discord?actor=duyet@khoa", headers=ADMIN_H)
    check(body.get("deleted") == 1, "ngắt kết nối Discord")
    _, body = http("GET", f"{API}/faculties/{FACULTY}/channels", headers=ADMIN_H)
    actions = [(e["channel"], e["action"]) for e in body["log"]]
    check(("discord", "delete") in actions and ("messenger", "failing") in actions and ("discord", "test") in actions,
          "nhật ký có kết nối, gửi thử, lỗi tự phát hiện, ngắt kết nối")

    conn.execute("TRUNCATE channel_accounts, program_faculties")
    conn.execute("DELETE FROM subscribers WHERE id LIKE 'DIST-%' OR source = 'web'")
    print(json.dumps(results, ensure_ascii=False, indent=1))
    if failures:
        sys.exit(f"{len(failures)} kiểm tra thất bại")
    print("Tất cả kiểm tra đạt")


if __name__ == "__main__":
    main()
