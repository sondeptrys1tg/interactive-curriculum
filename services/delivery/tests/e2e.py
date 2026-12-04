#!/usr/bin/env python3
"""Test end-to-end trên stack Docker Compose thật (compose.yaml + compose.test.yaml).

    docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait
    python tests/e2e.py            # thêm --no-kill để bỏ thí nghiệm kill worker

Các tình huống:
  1. Nạp ~350 người nhận giả lập; tự chọn kênh / hủy nhận qua link có token.
  2. Sai chữ ký → 401, thiếu token quản trị → 401.
  3. Phát hành cs-2026.2 (gửi bằng send_event.py như CI) trong lúc kênh chat lỗi 500 ba lần:
     chỉ người bị ảnh hưởng nhận email, lỗi tạm thời được thử lại, chat_id sai thành 'dead'.
  4. Gửi lại cùng sự kiện, rồi cùng tag với id khác: không tạo tin mới.
  5. Gửi lại tin 'dead' qua API quản trị.
  6. Phát hành cs-2026.3 và SIGKILL worker email giữa chừng: không mất tin nào, đếm số tin bị gửi trùng.
  7. /metrics có số liệu.
Kết quả ghi ra stdout và (nếu có --out) file JSON để đưa vào báo cáo.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode

import psycopg

HERE = Path(__file__).resolve().parent
SERVICE = HERE.parent
API = os.environ.get("API_URL", "http://localhost:8080")
MAILPIT = os.environ.get("MAILPIT_URL", "http://localhost:8025")
MOCK = os.environ.get("MOCK_URL", "http://localhost:9000")
DB = os.environ.get("E2E_DATABASE_URL", "postgresql://delivery:delivery@localhost:5432/delivery")
SECRET, ADMIN = "test-secret", "test-admin"
COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]

results = {}
failures = []


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


def http(method, url, body=None, headers=None, form=False):
    data = None
    headers = dict(headers or {})
    if body is not None:
        if form:
            data = urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode(errors="replace")


ADMIN_H = {"Authorization": f"Bearer {ADMIN}"}


def wait_healthy(timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if http("GET", f"{API}/healthz")[0] == 200 and http("GET", f"{MOCK}/health")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit("Dịch vụ chưa sẵn sàng")


def send_event(version, event_id=None, secret=SECRET):
    cmd = [sys.executable, str(SERVICE / "send_event.py"), "event", "--url", f"{API}/events", "--program", "cs",
           "--version", version, "--changes", str(HERE / "fixtures" / "changes-cs-2026.2.json"),
           "--report", str(HERE / "fixtures" / "report-cs-2026.2.json"),
           "--site-url", "https://example.test/cs.html", "--article-url", f"https://example.test/tin-tuc/cs-{version}.html"]
    if event_id:
        cmd += ["--id", event_id]
    p = subprocess.run(cmd, capture_output=True, text=True, env={**os.environ, "DELIVERY_SECRET": secret}, check=False)
    out = p.stdout.strip()
    status = int(out.split()[1].rstrip(":")) if out.startswith("HTTP") else 0
    body = json.loads(out.split(": ", 1)[1]) if status in (200, 202) else out
    return p.returncode, status, body


def wait_done(event_id, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        status, st = http("GET", f"{API}/events/{event_id}", headers=ADMIN_H)
        if status == 200 and st["total"] and st["done"]:
            return st
        time.sleep(0.5)
    print(json.dumps(st, ensure_ascii=False, indent=1))
    raise SystemExit(f"Sự kiện {event_id} chưa gửi xong sau {timeout}s")


def mails(tag):
    """Mọi email trong Mailpit có tag trong tiêu đề: Counter theo người nhận."""
    out, start = Counter(), 0
    while True:
        _, page = http("GET", f"{MAILPIT}/api/v1/messages?limit=500&start={start}")
        for m in page["messages"]:
            if tag.upper().replace("-", " ") in m["Subject"].upper().replace("-", " "):
                for to in m["To"]:
                    out[to["Address"]] += 1
        start += len(page["messages"])
        if not page["messages"] or start >= page["messages_count"]:
            return out


def subscribers():
    """CS: 100 học môn bị đổi (trực tiếp), 100 học môn bị kéo theo IT017IU (gián tiếp), 100 không liên quan.
    CE: 30 học IT013IU (khác ngành, không nhận). Giảng viên: 2 liên quan, 2 không."""
    students = []
    for i in range(300):
        group = ("direct", "indirect", "none")[i // 100]
        plan = {"direct": ["IT013IU" if i % 2 else "IT089IU", "IT079IU"], "indirect": ["IT017IU", "IT076IU"],
                "none": ["IT079IU", "IT091IU"]}[group]
        s = {"id": f"E2E-CS-{i:03d}", "name": f"SV {group} {i}", "email": f"cs{i:03d}@example.test",
             "program": "CS", "plan": plan}
        if i < 3:
            s["telegram_chat_id"] = "bad" if i == 2 else str(5000 + i)
        students.append(s)
    students += [{"id": f"E2E-CE-{i:03d}", "name": f"SV CE {i}", "email": f"ce{i:03d}@example.test",
                  "program": "CE", "plan": ["IT013IU"]} for i in range(30)]
    teachers = [{"id": "E2E-GV-1", "name": "GV 1", "email": "gv1@example.test", "courses": ["IT013IU"]},
                {"id": "E2E-GV-2", "name": "GV 2", "email": "gv2@example.test", "courses": ["IT017IU"]},
                {"id": "E2E-GV-3", "name": "GV 3", "email": "gv3@example.test", "courses": ["MA001IU"]},
                {"id": "E2E-GV-4", "name": "GV 4", "email": "gv4@example.test", "courses": ["IT091IU"]}]
    return {"students": students, "teachers": teachers}


def token(conn, sid):
    return conn.execute("SELECT token FROM subscribers WHERE id = %s", (sid,)).fetchone()[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-kill", action="store_true", help="bỏ thí nghiệm SIGKILL worker email")
    ap.add_argument("--out", help="ghi kết quả JSON")
    args = ap.parse_args()

    wait_healthy()
    http("POST", f"{MOCK}/admin/reset", {})
    http("DELETE", f"{MAILPIT}/api/v1/messages")
    conn = psycopg.connect(DB, autocommit=True)
    conn.execute("TRUNCATE deliveries, digest_items, events")
    conn.execute("TRUNCATE channel_accounts, program_faculties")   # tài khoản chung từ biến môi trường như trước
    conn.execute("DELETE FROM subscribers WHERE id LIKE 'E2E-%'")

    print("1. Nạp người nhận và tự chọn kênh")
    subs = subscribers()
    path = SERVICE / ".e2e-subscribers.json"
    path.write_text(json.dumps(subs), encoding="utf-8")
    p = subprocess.run([sys.executable, str(SERVICE / "send_event.py"), "import", "--url", f"{API}/subscribers/import",
                        str(path)], capture_output=True, text=True, env={**os.environ, "ADMIN_TOKEN": ADMIN}, check=False)
    path.unlink()
    check(p.returncode == 0 and '"upserted":334' in p.stdout.replace(' ', ''), f"nạp 334 người nhận ({p.stdout.strip()})")
    tok = {sid: token(conn, sid) for sid in ("E2E-CS-000", "E2E-CS-001", "E2E-CS-002", "E2E-CS-003", "E2E-CS-005")}
    status, page = http("GET", f"{API}/preferences?token={tok['E2E-CS-000']}")
    check(status == 200 and "SV direct 0" in page, "trang chọn kênh mở bằng token")
    check(http("GET", f"{API}/preferences?token=sai")[0] == 404, "token sai → 404")
    for sid in ("E2E-CS-000", "E2E-CS-001", "E2E-CS-002"):   # 000, 001: email + Telegram; 002: chat_id sai
        http("POST", f"{API}/preferences", {"token": tok[sid], "active": "on", "email": "on", "telegram": "on"}, form=True)
    http("POST", f"{API}/preferences", {"token": tok["E2E-CS-003"]}, form=True)   # bỏ hết ô: hủy nhận
    status, _ = http("GET", f"{API}/unsubscribe?token={tok['E2E-CS-005']}")
    check(status == 200, "link hủy nhận")
    actives = conn.execute("SELECT count(*) FROM subscribers WHERE id LIKE 'E2E-%' AND active").fetchone()[0]
    check(actives == 332, f"còn 332 người nhận đang bật (thực tế {actives})")
    # lần nạp lại không được ghi đè lựa chọn của người dùng
    status, _ = http("POST", f"{API}/subscribers/import", subs, ADMIN_H)
    again = conn.execute("SELECT count(*) FROM subscribers WHERE id LIKE 'E2E-%' AND active").fetchone()[0]
    check(status == 200 and again == 332, "nạp lại danh sách không bật lại người đã hủy")

    print("2. Bảo vệ API")
    check(send_event("2026.2", secret="wrong")[1] == 401, "sai chữ ký → 401")
    check(http("GET", f"{API}/deliveries")[0] == 401, "thiếu token quản trị → 401")

    print("3. Phát hành cs-2026.2, kênh chat lỗi 500 ba lần")
    http("POST", f"{MOCK}/admin/fail", {"count": 3, "status": 500})
    t0 = time.time()
    rc, status, body = send_event("2026.2")
    # email: 98 trực tiếp (2 hủy) + 100 gián tiếp + 2 giảng viên = 200; telegram: kênh chung + 3 cá nhân; teams: 1 → 205
    check(rc == 0 and status == 202 and body["created"] == 205, f"tạo 205 tin ({body})")
    st = wait_done("cs-2026.2")
    elapsed = time.time() - t0
    by = st["by_channel"]
    check(by.get("email") == {"sent": 200}, f"email: 200 sent ({by.get('email')})")
    check(by.get("telegram") == {"sent": 3, "dead": 1}, f"telegram: 3 sent, 1 dead do chat_id sai ({by.get('telegram')})")
    check(by.get("teams") == {"sent": 1}, f"teams: 1 sent ({by.get('teams')})")
    got = mails("cs-2026.2")
    expected = {f"cs{i:03d}@example.test" for i in range(200) if i not in (3, 5)} | {"gv1@example.test", "gv2@example.test"}
    check(set(got) == expected, f"đúng 200 người nhận email (thừa {len(set(got) - expected)}, thiếu {len(expected - set(got))})")
    check(sum(got.values()) == 200, f"không gửi trùng email ({sum(got.values())} thư)")
    check(not any(a.startswith("ce") for a in got), "sinh viên ngành khác không nhận")
    _, mock = http("GET", f"{MOCK}/admin/messages")
    check(len(mock["telegram"]) == 3 and len(mock["teams"]) == 1, "mock nhận 3 tin Telegram và 1 Teams")
    check(st["attempts"] >= 205 + 3, f"có thử lại sau lỗi 500 (tổng lần thử {st['attempts']})")
    _, dead = http("GET", f"{API}/deliveries?event=cs-2026.2&status=dead", headers=ADMIN_H)
    check(len(dead) == 1 and "400" in dead[0]["last_error"] and "***" in dead[0]["address"],
          "tin dead có lý do lỗi và địa chỉ đã che")
    results["release_cs_2026_2"] = {"messages": st["total"], "attempts": st["attempts"], "seconds": round(elapsed, 2),
                                    "by_channel": by}

    print("4. Chống gửi trùng")
    rc, status, body = send_event("2026.2")
    check(status == 200 and body["duplicate"] is True, "gửi lại cùng sự kiện → duplicate")
    rc, status, body = send_event("2026.2", event_id="cs-2026.2-rerun")
    check(status == 202 and body["created"] == 0 and body["skipped"] == 205, f"cùng tag, id khác → 0 tin mới ({body})")
    time.sleep(2)
    check(sum(mails("cs-2026.2").values()) == 200, "Mailpit vẫn 200 thư")

    print("5. Gửi lại tin dead")
    _, body = http("POST", f"{API}/events/cs-2026.2/retry", {}, ADMIN_H)
    check(body.get("requeued") == 1, f"đưa lại 1 tin ({body})")
    st = wait_done("cs-2026.2")
    check(st["by_channel"]["telegram"].get("dead") == 1, "chat_id vẫn sai nên lại dead (lỗi vĩnh viễn không thử vô hạn)")

    if not args.no_kill:
        print("6. SIGKILL worker email giữa lúc gửi cs-2026.3")
        rc, status, body = send_event("2026.3")
        check(status == 202, f"tạo tin cs-2026.3 ({body})")
        t0 = time.time()
        while conn.execute("SELECT count(*) FROM deliveries WHERE event_id = 'cs-2026.3' AND channel = 'email' "
                           "AND status = 'sent'").fetchone()[0] < 40:
            if time.time() - t0 > 60:
                raise SystemExit("worker email không gửi")
            time.sleep(0.05)
        before = conn.execute("SELECT count(*) FROM deliveries WHERE event_id = 'cs-2026.3' AND channel = 'email' "
                              "AND status = 'sent'").fetchone()[0]
        subprocess.run([*COMPOSE, "kill", "-s", "SIGKILL", "worker-email"], cwd=SERVICE, check=True, capture_output=True)
        killed_at = time.time()
        time.sleep(1)
        subprocess.run([*COMPOSE, "up", "-d", "--no-build", "worker-email"], cwd=SERVICE, check=True, capture_output=True)
        st = wait_done("cs-2026.3")
        got = mails("cs-2026.3")
        dup = sum(got.values()) - len(got)
        check(st["by_channel"].get("email") == {"sent": 200}, f"sau khi kill: 200/200 email sent ({st['by_channel'].get('email')})")
        check(set(got) == expected, f"không mất người nhận nào (thiếu {len(expected - set(got))})")
        check(dup <= 1, f"gửi trùng tối đa 1 thư (đúng lúc kill), thực tế {dup}")
        results["kill_worker"] = {"sent_before_kill": before, "recovered_seconds": round(time.time() - killed_at, 2),
                                  "lost": len(expected - set(got)), "duplicates": dup}

    print("7. Số liệu")
    _, text = http("GET", f"{API}/metrics")
    check('delivery_messages{channel="email",status="sent"}' in text, "/metrics có delivery_messages")
    check("delivery_latency_seconds" in text, "/metrics có độ trễ p50/p95")
    lat = {line.split()[0]: float(line.split()[1]) for line in text.splitlines()
           if line.startswith("delivery_latency_seconds{")}
    results["latency_seconds"] = lat

    conn.execute("DELETE FROM subscribers WHERE id LIKE 'E2E-%'")
    print(json.dumps(results, ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    if failures:
        sys.exit(f"{len(failures)} kiểm tra thất bại")
    print("Tất cả kiểm tra đạt")


if __name__ == "__main__":
    main()
