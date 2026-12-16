#!/usr/bin/env python3
"""Ghim mọi action trong .github/workflows theo SHA của commit, giữ tên phiên bản ở chú thích. Chỉ dùng thư viện chuẩn.

Tag như @v7 có thể bị chủ action (hoặc kẻ chiếm tài khoản của họ) dời sang commit khác bất cứ lúc nào; SHA thì không.
Sau khi ghim, Dependabot (github-actions trong .github/dependabot.yml) vẫn mở PR nâng phiên bản và sửa cả SHA lẫn chú thích.

    python scripts/pin_actions.py --check     # liệt kê action chưa ghim; thoát 1 nếu còn (CI chạy lệnh này)
    python scripts/pin_actions.py             # tra SHA qua GitHub API rồi sửa file tại chỗ

Đặt GITHUB_TOKEN (hoặc GH_TOKEN) để không bị giới hạn 60 lời gọi/giờ của API không xác thực.
--check còn in sẵn dòng đã ghim (khi tra được SHA), để sửa tay hoặc chép từ log CI.
"""
import argparse
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USES = re.compile(r"^(?P<pre>\s*(?:-\s*)?uses:\s*)(?P<action>[\w.-]+/[\w.-]+(?:/[\w./-]+)?)@(?P<ref>[^\s#]+)(?P<post>.*)$")
SHA = re.compile(r"^[0-9a-f]{40}$")


def workflows():
    return sorted((ROOT / ".github" / "workflows").glob("*.y*ml"))


def unpinned(path):
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = USES.match(line)
        if m and not SHA.match(m["ref"]):
            yield n, m


def resolve(action, ref, cache):
    """SHA của commit mà tag/nhánh `ref` của action đang trỏ tới (tag lồng nhau cũng ra commit)."""
    repo = "/".join(action.split("/")[:2])
    if (repo, ref) in cache:
        return cache[repo, ref]
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/commits/{ref}",
                                 headers={"Accept": "application/vnd.github.sha", "User-Agent": "pin-actions"})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # nosec B310
            sha = r.read().decode().strip()
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"  không tra được {repo}@{ref}: {e}", file=sys.stderr)
        sha = None
    cache[repo, ref] = sha if sha and SHA.match(sha) else None
    return cache[repo, ref]


def pinned_line(m, sha):
    post = m["post"].rstrip()
    # Chú thích cũ (nếu có) giữ lại sau tên phiên bản
    note = f" # {m['ref']}" + (f" {post.lstrip()[1:].strip()}" if post.lstrip().startswith("#") else post)
    return f"{m['pre']}{m['action']}@{sha}{note}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="chỉ kiểm tra, không sửa file")
    ap.add_argument("--offline", action="store_true", help="không tra SHA (chỉ liệt kê)")
    args = ap.parse_args()
    cache, left = {}, 0
    for path in workflows():
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        changed = False
        for n, m in unpinned(path):
            sha = None if args.offline else resolve(m["action"], m["ref"], cache)
            rel = path.relative_to(ROOT)
            if args.check or sha is None:
                left += 1
                hint = f"  ->  {pinned_line(m, sha).strip()}" if sha else ""
                print(f"{rel}:{n}: {m['action']}@{m['ref']} chưa ghim theo SHA{hint}")
                continue
            end = "\n" if lines[n - 1].endswith("\n") else ""
            lines[n - 1] = pinned_line(m, sha) + end
            changed = True
        if changed:
            path.write_text("".join(lines), encoding="utf-8", newline="\n")
            print(f"Đã ghim: {path.relative_to(ROOT)}")
    if left:
        print(f"{left} chỗ dùng action chưa ghim theo SHA. Chạy: python scripts/pin_actions.py")
        return 1
    print("Mọi action đã ghim theo SHA.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
