#!/usr/bin/env python3
"""Test end-to-end đồng bộ (G4) trên stack Compose thật, LMS và trang Pages giả là tests/mock_lms.py.

Chạy sau `docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait`:
    python tests/sync_e2e.py --out sync.json

Kịch bản "LMS sập lúc phát hành":
  1. LMS sập. Phát hành ds-2026.31: dịch vụ vẫn nhận, thông báo vẫn gửi xong; LMS ở 'failing', thử lại (breaker mở thì tạm thôi gọi).
     Trang Pages giả chưa có bản mới: đích pages ở 'waiting'.
  2. LMS sống lại: không ai làm gì, LMS tự lên 2026.31. Đo số giây từ lúc sống lại tới lúc khớp.
  3. Pages lên 2026.31: đích pages chuyển 'in_sync'.
  4. Có người sửa tay LMS về 2026.1: lần kiểm tra định kỳ phát hiện lệch, đẩy lại, drift_count = 1.
  5. Sự kiện tới sai thứ tự (ds-2026.30 sau ds-2026.31): bỏ qua, LMS không bị kéo lùi.
  6. /sync/reconcile, /sync/log, /metrics.
Dùng ngành ds để không đụng tới số liệu của tests/e2e.py và tests/publish_path.py (ngành cs).
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVICE = HERE.parent
API = os.environ.get("API_URL", "http://localhost:8080")
LMS = os.environ.get("LMS_URL", "http://localhost:9100")
SITE_IN_STACK = "http://mock-lms:9100/site/"   # địa chỉ trang giả nhìn từ trong compose
ADMIN_H = {"Authorization": "Bearer test-admin"}

failures, results = [], {}


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what, flush=True)
    if not cond:
        failures.append(what)


def http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={**(headers or {}), **({"Content-Type": "application/json"} if data else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


def lms(path, body=None):
    return http("POST" if body is not None else "GET", f"{LMS}{path}", body)[1]


def send(version):
    p = subprocess.run([sys.executable, str(SERVICE / "send_event.py"), "event", "--url", f"{API}/events",
                        "--program", "ds", "--version", version, "--site-url", f"{SITE_IN_STACK}ds.html",
                        "--article-url", f"https://example.test/tin-tuc/ds-{version}.html"],
                       capture_output=True, text=True, env={**os.environ, "DELIVERY_SECRET": "test-secret"}, check=False)
    print("  " + p.stdout.strip())
    return p.returncode


def targets():
    return {t["target"]: t for t in http("GET", f"{API}/sync?program=ds", headers=ADMIN_H)[1]["targets"]}


def wait_for(cond, timeout, what):
    """Chờ tới khi cond(targets()) đúng. Trả về (số giây, targets)."""
    t0 = time.monotonic()
    while True:
        t = targets()
        if cond(t):
            return round(time.monotonic() - t0, 1), t
        if time.monotonic() - t0 > timeout:
            print(json.dumps(t, ensure_ascii=False, indent=1))
            check(False, f"hết {timeout}s mà chưa: {what}")
            return None, t
        time.sleep(0.5)


def wait_healthy(timeout=90):
    """tests/publish_path.py vừa tắt rồi bật lại API, nên chờ API và LMS giả sẵn sàng."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            if http("GET", f"{API}/healthz")[0] == 200 and http("GET", f"{LMS}/health")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit("Dịch vụ hoặc LMS giả chưa sẵn sàng")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    args = ap.parse_args()
    wait_healthy()

    lms("/admin/reset", {})
    print("1. LMS sập, phát hành ds-2026.31")
    lms("/admin/outage", {"down": True})
    check(send("2026.31") == 0, "dịch vụ nhận sự kiện dù LMS đang sập")
    # Có circuit breaker (app/breaker.py) cho mỗi máy chủ: sau vài lỗi liên tiếp với LMS (mọi ngành cộng lại), worker
    # thôi gọi một lúc và ghi "mạch ngắt" thay vì lỗi 503; lần bị chặn không tính là một lần thử. Mỗi lần mạch nửa mở
    # chỉ MỘT dòng được gọi thử, và đó thường là dòng cs/ce của các test trước (thời gian chờ tối đa của chúng bằng đúng
    # thời gian mở mạch), nên dòng ds có thể chỉ có 1 lần thử suốt lúc LMS sập. Điều cần kiểm là máy chủ LMS vẫn được
    # thử lại (đếm ở LMS giả, ngành nào cũng được) chứ không bị bỏ, và dòng ds đang "failing".
    secs, t = wait_for(lambda t: t.get("lms", {}).get("status") == "failing" and lms("/admin/state")["refused"] >= 2
                       and t.get("pages", {}).get("status") == "waiting", 30, "LMS bị thử lại, Pages đang chờ")
    err = t["lms"]["last_error"] or ""
    check(t["lms"]["status"] == "failing" and ("503" in err or "mạch ngắt" in err),
          f"LMS 'failing', lỗi ghi lại: {err}")
    check(t["pages"]["status"] == "waiting", f"Pages chưa có bản mới: 'waiting' ({t['pages']['last_error']})")
    end = time.time() + 60
    while time.time() < end:
        _, ev = http("GET", f"{API}/events/ds-2026.31", headers=ADMIN_H)
        if isinstance(ev, dict) and ev["done"]:
            break
        time.sleep(0.5)
    check(isinstance(ev, dict) and ev["done"] and ev["total"] > 0,
          f"thông báo vẫn gửi xong trong lúc LMS sập ({ev.get('total') if isinstance(ev, dict) else ev} tin)")
    time.sleep(3)
    attempts_down = targets()["lms"]["attempts"]
    results["lms_sap"] = {"so_lan_thu": attempts_down, "lms_tu_choi": lms("/admin/state")["refused"],
                          "loi": t["lms"]["last_error"]}

    print("2. LMS sống lại, không ai làm gì")
    lms("/admin/outage", {"down": False})
    secs, t = wait_for(lambda t: t["lms"]["status"] == "in_sync", 30, "LMS tự khớp")
    state = lms("/admin/state")
    check(state["programs"].get("ds", {}).get("version") == "2026.31", "LMS đang có ds 2026.31")
    check(t["lms"]["attempts"] == 0 and t["lms"]["applies"] == 1, f"đẩy đúng 1 lần ({t['lms']['applies']})")
    results["lms_hoi_phuc"] = {"giay_tu_luc_song_lai": secs, "so_lan_day": t["lms"]["applies"],
                               "hoi_tu_giay": t["lms"]["converge_seconds"]}

    print("3. Pages lên bản mới")
    lms("/admin/site", {"program": "ds", "version": "2026.31"})
    secs, t = wait_for(lambda t: t["pages"]["status"] == "in_sync", 30, "Pages khớp")
    results["pages"] = {"giay": secs}

    print("4. Có người sửa tay LMS về 2026.1")
    puts = lms("/admin/state")["puts"]
    lms("/admin/set", {"program": "ds", "version": "2026.1"})
    secs, t = wait_for(lambda t: t["lms"]["drift_count"] == 1 and t["lms"]["status"] == "in_sync", 30,
                       "phát hiện lệch và sửa lại")
    state = lms("/admin/state")
    check(state["programs"]["ds"]["version"] == "2026.31" and state["puts"] == puts + 1,
          "LMS trở lại 2026.31 bằng đúng 1 lần đẩy")
    results["lech"] = {"giay_phat_hien_va_sua": secs, "drift_count": t["lms"]["drift_count"]}

    print("5. Sự kiện cũ tới sau (ds-2026.30)")
    check(send("2026.30") == 0, "dịch vụ nhận sự kiện")
    time.sleep(4)
    t = targets()
    check(t["lms"]["expected_version"] == "2026.31" and lms("/admin/state")["programs"]["ds"]["version"] == "2026.31",
          "vẫn mong muốn và giữ 2026.31, không kéo LMS lùi")

    print("6. API quản trị và số liệu")
    status, body = http("POST", f"{API}/sync/reconcile?program=ds", {}, ADMIN_H)
    check(status == 200 and body["scheduled"] == 2, f"/sync/reconcile hẹn đối soát ngay 2 đích ({body})")
    check(http("GET", f"{API}/sync", headers={})[0] == 401, "/sync cần token quản trị")
    _, log = http("GET", f"{API}/sync/log?program=ds&limit=200", headers=ADMIN_H)
    acts = [r["action"] for r in log if r["target"] == "lms"]
    check({"desired", "error", "applied", "converged", "drift", "ignored"} <= set(acts),
          f"nhật ký có đủ các bước: {sorted(set(acts))}")
    check(http("GET", f"{API}/releases", headers={})[0] == 401, "/releases cần token quản trị")
    _, body = http("GET", f"{API}/releases?programs=ds", headers=ADMIN_H)
    rel = {r["tag"]: r for r in body["releases"]}
    new, old = (({t["target"]: t for t in rel[tag]["targets"]}) for tag in ("ds-2026.31", "ds-2026.30"))
    check(new["lms"]["status"] == "in_sync" and new["lms"]["synced_at"] and new["pages"]["synced_at"],
          "/releases: ds-2026.31 đã tới LMS và Pages, có thời điểm")
    check(old["lms"]["status"] == "skipped" and not old["lms"]["synced_at"], "/releases: ds-2026.30 chưa từng lên LMS")
    chans = rel["ds-2026.31"]["channels"]
    check(chans and all(c["sent"] == c["total"] and c["last_sent_at"] for c in chans),
          f"/releases: mọi kênh của ds-2026.31 đã gửi đủ ({', '.join(c['channel'] for c in chans)})")
    check(http("GET", f"{API}/releases?programs=", headers=ADMIN_H)[1]["releases"] == [], "/releases: không ngành thì rỗng")
    with urllib.request.urlopen(f"{API}/metrics", timeout=20) as r:
        metrics = r.read().decode()
    check('delivery_sync_targets{target="lms",status="in_sync"}' in metrics, "/metrics có delivery_sync_targets")
    check('delivery_sync_drift{target="lms",program="ds"} 1' in metrics, "/metrics có delivery_sync_drift")

    results["loi"] = failures
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
