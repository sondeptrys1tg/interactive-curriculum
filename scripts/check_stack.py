#!/usr/bin/env python3
"""Kiểm tra nhanh stack một lệnh (compose.yaml ở gốc repo) đã chạy đúng chưa. Chỉ dùng thư viện chuẩn của Python.

    docker compose up -d --build --wait
    python scripts/check_stack.py            # chỉ đọc: sức khỏe từng dịch vụ + xem trước qua Release API
    python scripts/check_stack.py --full     # thêm: gửi duyệt và duyệt một thay đổi qua Release API (đổi dữ liệu
                                             #       trong volume của stack; xóa bằng docker compose down -v)

Thoát 0 khi mọi mục đạt, 1 khi có mục hỏng (in rõ mục nào, gợi ý xem log của dịch vụ đó).
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

PORTAL = os.environ.get("PORTAL", "http://localhost:8090")
TOKEN = os.environ.get("RELEASE_API_TOKEN", "dev-release-token")
# Người soạn và người duyệt: lấy từ PORTAL_DEMO_MEMBERS giống cổng web (mặc định như compose.yaml, tên miền .test).
_MEMBERS = os.environ.get("PORTAL_DEMO_MEMBERS", "thuky@truong.test:editor,truongbm@truong.test:approver")
DEMO = {role.strip(): email.strip() for email, role in (m.rsplit(":", 1) for m in _MEMBERS.split(",") if ":" in m)}
EDITOR, APPROVER = DEMO.get("editor", ""), DEMO.get("approver", "")
SERVICES = [
    ("Cổng web", "portal", f"{PORTAL}/healthz"),
    ("Delivery Service", "api", "http://localhost:8080/healthz"),
    ("Trang tự đăng ký nhận tin", "api", "http://localhost:8080/subscribe"),
    ("Dịch vụ AI", "ai", "http://localhost:8000/health"),
    ("Hộp thư giả Mailpit", "mailpit", "http://localhost:8025/api/v1/info"),
    ("Chat giả", "mock-chat", "http://localhost:9000/health"),
    ("LMS giả", "mock-lms", "http://localhost:9100/health"),
    ("Tài liệu Release API", "portal", f"{PORTAL}/v1/openapi.json"),
]
# localhost không đi qua proxy của máy (máy trường hay đặt HTTP_PROXY)
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
failed = []


def call(method, url, email=None, body=None):
    headers = {"Content-Type": "application/json"}
    if email:
        headers.update({"Authorization": f"Bearer {TOKEN}", "X-User-Email": email})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with OPENER.open(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw


def ok(name, cond, why="", service="portal"):
    print(("  OK   " if cond else "  HỎNG ") + name + ("" if cond else f": {why}  (xem: docker compose logs {service})"))
    if not cond:
        failed.append(name)
    return cond


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="gửi duyệt và duyệt thật một thay đổi qua Release API")
    full = ap.parse_args().full

    print("Dịch vụ:")
    for name, service, url in SERVICES:
        try:
            status, _ = call("GET", url)
            ok(name, status == 200, f"{url} trả {status}", service)
        except OSError as e:
            ok(name, False, f"{url} không trả lời ({e})", service)
    if failed:
        print("\nDịch vụ chưa lên hết; chờ thêm hoặc chạy lại: docker compose up -d --wait")
        return 1

    print("Release API (đóng vai web của nhóm):")
    status, progs = call("GET", f"{PORTAL}/v1/programs", EDITOR)
    names = [p["program"] for p in progs.get("items", [])] if status == 200 else []
    ok("Người soạn thấy 4 ngành của khoa cse", sorted(names) == ["ce", "cs", "ds", "ne"], f"{status} {progs}")
    status, prog = call("GET", f"{PORTAL}/v1/programs/cs", EDITOR)
    if not ok("Đọc bảng các kỳ của CS", status == 200, f"{status} {prog}"):
        return 1
    # Lần --full trước đã đổi chỗ thì lần này đổi ngược lại, để chạy lại bao nhiêu lần cũng được
    term3 = next(t for t in prog["board"]["terms"] if t["term"] == 3)
    a, b = ("IT089IU", "IT013IU") if any(c.get("code") == "IT013IU" for c in term3["cards"]) else ("IT013IU", "IT089IU")
    swap = {"program": "cs", "changes": [{"type": "move", "course": a, "term": 3, "swap": b}]}
    status, pv = call("POST", f"{PORTAL}/v1/changes/preview", EDITOR, swap)
    ok(f"Xem trước đổi chỗ {a}/{b} hợp lệ", status == 200 and pv.get("ok"), f"{status} {pv}")
    broken = {"program": "cs", "changes": [{"type": "move", "course": "IT079IU", "term": 8}]}
    status, pv = call("POST", f"{PORTAL}/v1/changes/preview", EDITOR, broken)
    ok("Xem trước thay đổi sai bị chặn, có gợi ý tiếng Việt",
       status == 200 and not pv.get("ok") and all(e["hint"] for e in pv.get("errors", [])), f"{status} {pv}")
    status_bad, _ = call("GET", f"{PORTAL}/v1/programs")
    ok("Thiếu token bị từ chối (401)", status_bad == 401, f"trả {status_bad}")

    if full:
        body = {**swap, "release": {"version": prog["next_version"]}, "reason": "Kiểm tra stack một lệnh"}
        status, req = call("POST", f"{PORTAL}/v1/requests", EDITOR, body)
        if ok("Gửi duyệt (mở nhánh, kiểm tra tự động)", status in (200, 201), f"{status} {req}"):
            status, out = call("POST", f"{PORTAL}/v1/requests/{req['id']}/approve", EDITOR)
            ok("Người soạn không tự duyệt được (403)", status == 403, f"trả {status}")
            status, out = call("POST", f"{PORTAL}/v1/requests/{req['id']}/approve", APPROVER)
            ok(f"Người duyệt phát hành, có tag {out.get('release_tag') if isinstance(out, dict) else ''}",
               status == 200 and out.get("status") == "merged", f"{status} {out}")

    print("\nTất cả đạt." if not failed else f"\n{len(failed)} mục hỏng: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
