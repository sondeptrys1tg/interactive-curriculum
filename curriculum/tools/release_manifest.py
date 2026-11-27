#!/usr/bin/env python3
"""Manifest của một bản phát hành: danh sách mọi file trên trang kèm SHA-256.

Build một lần, ghi manifest vào chính trang (release-manifest.json) rồi ký manifest bằng Sigstore.
Từ đó mọi thứ khác so với manifest: kiểm tra sau deploy (verify_deploy.py), rollback (chỉ deploy lại
bản có manifest được ký và nội dung khớp), và người ngoài tự kiểm tra file họ đang cầm.

Cách dùng (trong thư mục curriculum/):
    python tools/release_manifest.py build --site site --tag cs-2026.6 --commit <sha> --out site/release-manifest.json
    python tools/release_manifest.py check --site site --manifest site/release-manifest.json
Mã thoát của check: 0 khớp · 1 có file thiếu, thừa hoặc sai nội dung.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "curriculum-release-manifest/1"
# Manifest và chữ ký nằm trong trang nhưng không tự liệt kê chính mình.
SELF = {"release-manifest.json", "release-manifest.sigstore.json"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def site_files(site):
    """Mọi file trong trang, đường dẫn dạng a/b.html, xếp theo thứ tự cố định."""
    site = Path(site)
    return sorted(p.relative_to(site).as_posix() for p in site.rglob("*")
                  if p.is_file() and p.relative_to(site).as_posix() not in SELF)


def split_tag(tag):
    program, _, version = tag.partition("-")
    if not program or not version:
        raise SystemExit(f"Tag `{tag}` phải có dạng <ngành>-<phiên bản>, ví dụ cs-2026.6.")
    return program, version


def build(site, tag, commit):
    program, version = split_tag(tag)
    files = [{"path": p, "sha256": sha256(Path(site) / p), "size": (Path(site) / p).stat().st_size}
             for p in site_files(site)]
    return {
        "schema": SCHEMA,
        "tag": tag,
        "program": program,
        "version": version,
        "commit": commit,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "file_count": len(files),
        "files": files,
    }


def check(site, manifest):
    """Trả về danh sách lỗi (rỗng = trang khớp manifest)."""
    errors = []
    listed = {f["path"]: f["sha256"] for f in manifest["files"]}
    actual = set(site_files(site))
    for path in sorted(set(listed) - actual):
        errors.append(f"thiếu {path}")
    for path in sorted(actual - set(listed)):
        errors.append(f"thừa {path} (không có trong manifest)")
    for path in sorted(set(listed) & actual):
        if sha256(Path(site) / path) != listed[path]:
            errors.append(f"sai nội dung {path}")
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="tạo manifest cho thư mục trang")
    b.add_argument("--site", required=True)
    b.add_argument("--tag", required=True)
    b.add_argument("--commit", required=True)
    b.add_argument("--out", required=True)
    c = sub.add_parser("check", help="so thư mục trang với manifest")
    c.add_argument("--site", required=True)
    c.add_argument("--manifest", required=True)
    args = ap.parse_args(argv)

    if args.cmd == "build":
        m = build(args.site, args.tag, args.commit)
        Path(args.out).write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Manifest {m['tag']}: {m['file_count']} file, commit {m['commit'][:7]}")
        return 0

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA:
        print(f"Manifest không đúng định dạng {SCHEMA}", file=sys.stderr)
        return 1
    errors = check(args.site, manifest)
    for e in errors:
        print(f"- {e}")
    if errors:
        print(f"Trang KHÔNG khớp manifest {manifest['tag']}: {len(errors)} lỗi", file=sys.stderr)
        return 1
    print(f"Trang khớp manifest {manifest['tag']}: {manifest['file_count']} file")
    return 0


if __name__ == "__main__":
    sys.exit(main())
