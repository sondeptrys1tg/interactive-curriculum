#!/usr/bin/env python3
"""Test đường gửi thông báo của workflow publish (curriculum/tools/send_notifications.sh) trên stack Compose thật.

Chạy sau `docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait` (có thể sau tests/e2e.py):
    python tests/publish_path.py

Ba tình huống, đều chạy đúng script mà job notify của publish chạy:
  1. Có DELIVERY_URL: gửi qua dịch vụ, Mailpit nhận đúng số email riêng mà notify.py tính ra.
  2. Chạy lại cùng tag (như chạy lại workflow): dịch vụ trả duplicate, không có email mới.
  3. Dịch vụ tắt: script chuyển sang gửi trực tiếp bằng notify.py, Mailpit nhận đúng những người đó.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVICE = HERE.parent
CURRICULUM = SERVICE.parent.parent / "curriculum"
FIX = HERE / "fixtures"
API = os.environ.get("API_URL", "http://localhost:8080")
MAILPIT = os.environ.get("MAILPIT_URL", "http://localhost:8025")
COMPOSE = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.test.yaml"]
VERSION = "2026.9"  # khác các tag mà tests/e2e.py dùng, để không bị coi là trùng
EXPECTED = {"sv001@publish.test", "sv002@publish.test", "gv001@publish.test", "gv002@publish.test"}

failures = []
results = {}


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


def mailpit(method="GET", path="/api/v1/messages?limit=500"):
    req = urllib.request.Request(MAILPIT + path, method=method)
    with urllib.request.urlopen(req, timeout=20) as r:
        body = r.read()
    return json.loads(body) if method == "GET" else None   # DELETE trả về chữ "ok", không phải JSON


def recipients():
    return sorted(a["Address"] for m in mailpit()["messages"] for a in m["To"])


def wait_mail(n, timeout=60):
    end = time.time() + timeout
    while time.time() < end and len(recipients()) < n:
        time.sleep(1)
    return recipients()


def run(extra_env, label):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SMTP_", "MAIL_", "TELEGRAM_", "TEAMS_", "ZALO_"))}
    out = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / f"publish-path-{label}.out"
    out.write_text("")
    env.update({"PROG": "cs", "VERSION": VERSION, "PAGE_URL": "https://example.test/curriculum/",
                "SUBSCRIBERS": str(FIX / "subscribers-publish.yaml"),
                "CHANGES": str(FIX / "changes-cs-2026.2.json"), "REPORT": str(FIX / "report-cs-2026.2.json"),
                "SEND_EVENT": str(SERVICE / "send_event.py"), "GITHUB_OUTPUT": str(out),
                "GITHUB_STEP_SUMMARY": str(out.with_suffix(".md")), "WAIT_SECONDS": "120", **extra_env})
    t0 = time.time()
    p = subprocess.run(["bash", "tools/send_notifications.sh"], cwd=CURRICULUM, env=env, text=True,
                       capture_output=True, timeout=300, check=False)
    print(p.stdout[-3000:], p.stderr[-2000:], sep="\n")
    via = dict(line.split("=", 1) for line in out.read_text().split() if "=" in line).get("via")
    return p.returncode, via, round(time.time() - t0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="ghi kết quả JSON")
    args = ap.parse_args()

    service = {"DELIVERY_URL": API, "DELIVERY_SECRET": "test-secret", "DELIVERY_ADMIN_TOKEN": "test-admin"}

    print("1. Gửi qua Delivery Service")
    mailpit("DELETE", "/api/v1/messages")
    rc, via, secs = run(service, "dich-vu")
    got = wait_mail(len(EXPECTED))
    check(rc == 0 and via == "dich-vu", f"script thoát 0 và đi qua dịch vụ (rc={rc}, via={via})")
    check(set(got) == EXPECTED and len(got) == len(EXPECTED), f"Mailpit nhận đúng {len(EXPECTED)} email riêng: {got}")
    results["dich_vu"] = {"email": len(got), "giay": secs}

    print("2. Chạy lại cùng tag")
    rc, via, secs = run(service, "chay-lai")
    time.sleep(5)
    again = recipients()
    check(rc == 0 and via == "dich-vu", f"chạy lại vẫn thoát 0 qua dịch vụ (rc={rc}, via={via})")
    check(len(again) == len(got), f"không có email mới ({len(again) - len(got)} email thêm)")
    results["chay_lai"] = {"email_them": len(again) - len(got), "giay": secs}

    print("3. Dịch vụ tắt: gửi trực tiếp")
    subprocess.run([*COMPOSE, "stop", "api"], cwd=SERVICE, check=True)
    try:
        mailpit("DELETE", "/api/v1/messages")
        direct = {**service, "SMTP_HOST": "localhost", "SMTP_PORT": "1025", "SMTP_STARTTLS": "0",
                  "SMTP_USER": "ci", "SMTP_PASSWORD": "ci", "MAIL_FROM": "curriculum@test.local"}
        rc, via, secs = run(direct, "truc-tiep")
        got = wait_mail(len(EXPECTED), timeout=20)
        check(rc == 0 and via == "truc-tiep", f"script chuyển sang gửi trực tiếp (rc={rc}, via={via})")
        check(set(got) == EXPECTED and len(got) == len(EXPECTED), f"vẫn đủ {len(EXPECTED)} email: {got}")
        results["du_phong"] = {"email": len(got), "giay": secs}
    finally:
        subprocess.run([*COMPOSE, "start", "api"], cwd=SERVICE, check=False)

    results["loi"] = failures
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
