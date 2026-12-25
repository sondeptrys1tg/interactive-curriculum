#!/usr/bin/env python3
"""Gửi sự kiện phát hành tới dịch vụ gửi thông báo (dùng trong CI publish), hoặc nạp danh sách người nhận.
Chỉ dùng thư viện chuẩn (và PyYAML khi nạp subscribers.yaml).

    DELIVERY_SECRET=... python send_event.py event --url https://.../events --program cs --version 2026.5 \\
        --changes changes.json --report compare.json --site-url ... --pdf-url ... --article-url ...
    ADMIN_TOKEN=... python send_event.py import --url https://.../subscribers/import subscribers.yaml
    ADMIN_TOKEN=... python send_event.py wait --url https://.../events/cs-2026.5 --timeout 600 --summary summary.md

id của sự kiện mặc định là tag, nên chạy lại cùng tag không tạo tin mới (dịch vụ trả duplicate).
Mã thoát của event/import: 0 thành công, 2 dịch vụ không nhận (để CI chuyển sang gửi trực tiếp).
Mã thoát của wait: 0 mọi tin đã gửi, 1 có tin `dead`, 2 không đọc được trạng thái, 3 hết giờ mà chưa xong.
"""
import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime

EVENT_TYPE = "org.interactive-curriculum.release.published"


def load(path):
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return None


def post(url, body, headers, timeout):
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        return 0, str(e)


def get(url, headers, timeout):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        return 0, str(e)


def wait(url, timeout, interval, summary=None):
    """Chờ dịch vụ gửi xong một sự kiện (mọi tin sent hoặc dead), in bảng theo kênh."""
    headers = {"Authorization": f"Bearer {os.environ.get('ADMIN_TOKEN', '').strip()}"}
    start = time.monotonic()
    state, last = None, "chưa đọc được"
    while True:
        status, text = get(url, headers, 20)
        if status == 200:
            state = json.loads(text)
            if state["done"]:
                break
        else:
            last = f"HTTP {status}: {text[:200]}"
        if time.monotonic() - start >= timeout:
            break
        time.sleep(interval)
    secs = round(time.monotonic() - start)

    if state is None:
        lines = [f"Không đọc được trạng thái gửi ({last}). Dịch vụ đã nhận sự kiện nên vẫn tiếp tục gửi."]
        code = 2
    else:
        by = state["by_channel"]
        sent = sum(s.get("sent", 0) for s in by.values())
        dead = sum(s.get("dead", 0) for s in by.values())
        if state["done"]:
            head = f"Đã xử lý xong {state['total']} tin sau khoảng {secs} giây ({state['attempts']} lần thử): {sent} đã gửi, {dead} thất bại."
        else:
            head = f"Sau {secs} giây mới xong {sent + dead}/{state['total']} tin. Dịch vụ vẫn tiếp tục thử lại."
        lines = [head, "", "| Kênh | Đã gửi | Thất bại | Đang chờ |", "|---|---|---|---|"]
        for ch, s in sorted(by.items()):
            other = sum(n for k, n in s.items() if k not in ("sent", "dead"))
            lines.append(f"| {ch} | {s.get('sent', 0)} | {s.get('dead', 0)} | {other} |")
        if dead:
            lines += ["", f"Gửi lại các tin thất bại: `POST {url}/retry` (cần ADMIN_TOKEN)."]
        code = 1 if dead else (0 if state["done"] else 3)
    md = "\n".join([f"#### Delivery Service: `{url.rstrip('/').rsplit('/', 1)[-1]}`", "", *lines]) + "\n"
    print(md)
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(md)
    return code


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ev = sub.add_parser("event")
    ev.add_argument("--url", required=True)
    ev.add_argument("--program", required=True)
    ev.add_argument("--version", required=True)
    ev.add_argument("--changes")
    ev.add_argument("--report")
    ev.add_argument("--site-url", default="")
    ev.add_argument("--pdf-url", default="")
    ev.add_argument("--article-url", default="")
    ev.add_argument("--id", help="id sự kiện, mặc định là tag")
    ev.add_argument("--source", default=os.environ.get("GITHUB_SERVER_URL", "") + "/" + os.environ.get("GITHUB_REPOSITORY", "local"))
    ev.add_argument("--timeout", type=float, default=20)
    im = sub.add_parser("import")
    im.add_argument("--url", required=True)
    im.add_argument("file")
    im.add_argument("--timeout", type=float, default=20)
    wt = sub.add_parser("wait", help="chờ dịch vụ gửi xong một sự kiện")
    wt.add_argument("--url", required=True, help="https://<dịch vụ>/events/<id>")
    wt.add_argument("--timeout", type=float, default=600, help="tổng số giây chờ")
    wt.add_argument("--interval", type=float, default=5)
    wt.add_argument("--summary", help="nối bảng kết quả Markdown vào file này")
    args = ap.parse_args()

    if args.cmd == "wait":
        sys.exit(wait(args.url, args.timeout, args.interval, args.summary))

    if args.cmd == "import":
        import yaml
        with open(args.file, encoding="utf-8") as f:
            subs = yaml.safe_load(f)
        token = os.environ.get("ADMIN_TOKEN", "").strip()
        status, text = post(args.url, json.dumps(subs).encode(), {"Authorization": f"Bearer {token}"}, args.timeout)
    else:
        tag = f"{args.program}-{args.version}"
        event = {
            "specversion": "1.0", "id": args.id or tag, "source": args.source, "type": EVENT_TYPE,
            "subject": tag, "time": datetime.now(UTC).isoformat(), "datacontenttype": "application/json",
            "data": {"program": args.program, "version": args.version, "tag": tag,
                     "changes": load(args.changes), "report": load(args.report),
                     "links": {"site": args.site_url, "pdf": args.pdf_url, "article": args.article_url}},
        }
        body = json.dumps(event, ensure_ascii=False).encode()
        secret = os.environ.get("DELIVERY_SECRET", "").strip()
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        headers = {"X-Signature-256": sig}
        if os.environ.get("SIGNATURE_MODE", "v1").strip() not in ("", "v1"):
            # Phần S: gửi thêm chữ ký có thời điểm (app/hardening.py). Giữ cả chữ ký cũ để dịch vụ chưa chuyển vẫn nhận.
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from app.hardening import V2_HEADER, sign_v2
            headers[V2_HEADER] = sign_v2(secret, body, int(time.time()))
        status, text = post(args.url, body, headers, args.timeout)
    print(f"HTTP {status}: {text}")
    sys.exit(0 if 200 <= status < 300 else 2)


if __name__ == "__main__":
    main()
