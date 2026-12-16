#!/usr/bin/env python3
"""Kiểm tra trang đã deploy có đúng là bản vừa build và ký hay không (smoke test sau deploy).

Ba lớp kiểm tra, đều đọc từ trang thật qua HTTP:
  1. Bản mới đã lên: release-manifest.json trên trang có đúng tag và commit (chờ thêm nếu CDN chưa cập nhật).
  2. Toàn vẹn: tải từng file trong manifest, SHA-256 phải khớp; không file nào 404.
  3. Ý nghĩa: <ngành>.json có đúng phiên bản của tag, PDF là PDF thật, trang công khai không chứa email.

Mỗi lần tải gắn thêm ?v=<số ngẫu nhiên> để không đọc bản cũ trong cache của CDN.

Cách dùng (trong thư mục curriculum/):
    python tools/verify_deploy.py --base-url https://<user>.github.io/<repo>/ --manifest release-manifest.json \
        --report verify.json --summary verify.md
Mã thoát: 0 trang đúng · 1 trang sai (rollback nên chạy) · 2 lỗi cách dùng.
"""
import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

EMAIL = re.compile(rb"[\w.+-]+@[\w-]+\.[A-Za-z][\w.-]*")
TEXT_SUFFIXES = (".html", ".json", ".xml", ".txt", ".css", ".js")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(base, path, timeout=30):
    """Trả về (mã HTTP, nội dung). Lỗi mạng trả mã 0."""
    url = f"{base}{path}?v={uuid.uuid4().hex[:12]}"
    req = urllib.request.Request(url, headers={"User-Agent": "curriculum-verify/1", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, b""


def wait_for_release(base, manifest, attempts, wait):
    """Chờ tới khi release-manifest.json trên trang là của bản này. Trả về (đã lên?, mô tả)."""
    seen = "chưa đọc được"
    for i in range(attempts):
        code, body = fetch(base, "release-manifest.json")
        if code == 200:
            try:
                live = json.loads(body)
                seen = f"{live.get('tag')} @ {str(live.get('commit'))[:7]}"
                if live.get("tag") == manifest["tag"] and live.get("commit") == manifest["commit"]:
                    return True, seen
            except ValueError:
                seen = "release-manifest.json không phải JSON"
        else:
            seen = f"HTTP {code}"
        if i + 1 < attempts:
            time.sleep(wait)
    return False, seen


def verify(base, manifest, attempts=10, wait=15):
    report = {"tag": manifest["tag"], "commit": manifest["commit"], "base_url": base,
              "started_at": now(), "checked_files": 0, "failures": []}
    fail = report["failures"].append

    live, seen = wait_for_release(base, manifest, attempts, wait)
    if not live:
        fail({"check": "phien-ban", "detail": f"trang vẫn là {seen}, chưa phải {manifest['tag']}"})

    program, version = manifest["program"], manifest["version"]
    for f in manifest["files"]:
        code, body = fetch(base, f["path"])
        report["checked_files"] += 1
        if code != 200:
            fail({"check": "ton-tai", "path": f["path"], "detail": f"HTTP {code}"})
            continue
        if hashlib.sha256(body).hexdigest() != f["sha256"]:
            fail({"check": "toan-ven", "path": f["path"], "detail": "SHA-256 khác manifest"})
            continue
        if f["path"].endswith(TEXT_SUFFIXES) and EMAIL.search(body):
            fail({"check": "rieng-tu", "path": f["path"], "detail": "trang công khai chứa địa chỉ email"})
        if f["path"] == f"{program}.json":
            try:
                got = str(json.loads(body).get("version"))
            except ValueError:
                got = "không đọc được"
            if got != version:
                fail({"check": "y-nghia", "path": f["path"], "detail": f"phiên bản {got}, tag là {version}"})
        if f["path"].endswith(".pdf") and not body.startswith(b"%PDF-"):
            fail({"check": "y-nghia", "path": f["path"], "detail": "không phải file PDF"})

    if f"{program}.json" not in {f["path"] for f in manifest["files"]}:
        fail({"check": "y-nghia", "path": f"{program}.json", "detail": "manifest không có file của ngành"})

    report["finished_at"] = now()
    report["ok"] = not report["failures"]
    return report


def markdown(report):
    head = "Trang đúng bản vừa phát hành" if report["ok"] else "Trang KHÔNG đúng bản vừa phát hành"
    lines = [f"### Kiểm tra sau deploy: {head}", "",
             f"- Bản: `{report['tag']}` (commit `{report['commit'][:7]}`)",
             f"- Trang: {report['base_url']}",
             f"- Đã tải và so {report['checked_files']} file, lúc {report['started_at']} đến {report['finished_at']}"]
    if report["failures"]:
        lines += ["", "| Kiểm tra | File | Chi tiết |", "|---|---|---|"]
        for f in report["failures"][:50]:
            lines.append(f"| {f['check']} | {f.get('path', '')} | {f['detail']} |")
        if len(report["failures"]) > 50:
            lines.append(f"| ... | | còn {len(report['failures']) - 50} lỗi |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True, help="địa chỉ gốc của trang, có / ở cuối")
    ap.add_argument("--manifest", required=True, help="manifest của bản cần kiểm tra (bản đã ký)")
    ap.add_argument("--attempts", type=int, default=10, help="số lần chờ bản mới lên CDN")
    ap.add_argument("--wait", type=float, default=15, help="số giây giữa hai lần chờ")
    ap.add_argument("--report", help="ghi kết quả JSON ra file này")
    ap.add_argument("--summary", help="ghi tóm tắt Markdown ra file này (nối thêm)")
    args = ap.parse_args(argv)

    base = args.base_url if args.base_url.endswith("/") else args.base_url + "/"
    try:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
        manifest["tag"], manifest["commit"], manifest["files"]
    except (OSError, ValueError, KeyError) as e:
        print(f"Không đọc được manifest {args.manifest}: {e}", file=sys.stderr)
        return 2

    report = verify(base, manifest, args.attempts, args.wait)
    md = markdown(report)
    print(md)
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(md)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
