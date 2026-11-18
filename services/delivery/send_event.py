#!/usr/bin/env python3
"""Gửi sự kiện phát hành tới dịch vụ gửi thông báo (dùng trong CI publish), hoặc nạp danh sách người nhận.
Chỉ dùng thư viện chuẩn (và PyYAML khi nạp subscribers.yaml).

    DELIVERY_SECRET=... python send_event.py event --url https://.../events --program cs --version 2026.5 \\
        --changes changes.json --report compare.json --site-url ... --pdf-url ... --article-url ...
    ADMIN_TOKEN=... python send_event.py import --url https://.../subscribers/import subscribers.yaml

id của sự kiện mặc định là tag, nên chạy lại cùng tag không tạo tin mới (dịch vụ trả duplicate).
Mã thoát: 0 thành công, 2 dịch vụ không nhận (để CI chuyển sang gửi trực tiếp).
"""
import argparse
import hashlib
import hmac
import json
import os
import sys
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
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        return 0, str(e)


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
    args = ap.parse_args()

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
        status, text = post(args.url, body, {"X-Signature-256": sig}, args.timeout)
    print(f"HTTP {status}: {text}")
    sys.exit(0 if 200 <= status < 300 else 2)


if __name__ == "__main__":
    main()
