#!/usr/bin/env python3
"""So sánh hai phiên bản chương trình đào tạo của cùng một ngành.

Kết quả dùng để viết changelog và chọn đúng sinh viên cần nhận thông báo.

Cách dùng:
    python tools/diff.py old.yaml new.yaml
    python tools/diff.py old.yaml new.yaml --catalog-old a.yaml --catalog-new b.yaml --format json

Trong CI, lấy phiên bản cũ từ tag trước đó, ví dụ:
    git show cs-2026.1:data/programs/cs.yaml > /tmp/old.yaml
"""
import argparse
import json

import yaml


def load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def term_map(prog):
    return {code: t["term"] for t in prog["terms"] for code in t["courses"]}


def prereq_map(catalog):
    return {c["code"]: sorted(c.get("prerequisites", [])) for c in catalog["courses"]} if catalog else {}


def diff(old, new, cat_old=None, cat_new=None):
    a, b = term_map(old), term_map(new)
    changes = []
    for code in sorted(b.keys() - a.keys()):
        changes.append({"type": "added", "course": code, "term": b[code]})
    for code in sorted(a.keys() - b.keys()):
        changes.append({"type": "removed", "course": code, "term": a[code]})
    for code in sorted(a.keys() & b.keys()):
        if a[code] != b[code]:
            changes.append({"type": "moved", "course": code, "from_term": a[code], "to_term": b[code]})

    pa, pb = prereq_map(cat_old), prereq_map(cat_new)
    for code in sorted(b.keys()):
        if code in pa and code in pb and pa[code] != pb[code]:
            changes.append({"type": "prerequisites-changed", "course": code, "before": pa[code], "after": pb[code]})

    if old["rules"] != new["rules"]:
        changes.append({"type": "rules-changed", "before": old["rules"], "after": new["rules"]})
    return changes


def affected_courses(changes):
    """Mã môn mà sinh viên có trong kế hoạch sẽ cần được báo."""
    return sorted({c["course"] for c in changes if "course" in c})


def describe(c):
    t = c["type"]
    if t == "added":
        return f"Thêm {c['course']} vào kỳ {c['term']}"
    if t == "removed":
        return f"Bỏ {c['course']} (trước đây ở kỳ {c['term']})"
    if t == "moved":
        return f"Chuyển {c['course']} từ kỳ {c['from_term']} sang kỳ {c['to_term']}"
    if t == "prerequisites-changed":
        before = ", ".join(c["before"]) or "không có"
        after = ", ".join(c["after"]) or "không có"
        return f"Đổi môn tiên quyết của {c['course']}: {before} → {after}"
    if t == "rules-changed":
        return f"Đổi quy định tín chỉ: {c['before']} → {c['after']}"
    return str(c)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--catalog-old")
    ap.add_argument("--catalog-new")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    args = ap.parse_args()

    old, new = load(args.old), load(args.new)
    cat_old = load(args.catalog_old) if args.catalog_old else None
    cat_new = load(args.catalog_new) if args.catalog_new else None
    changes = diff(old, new, cat_old, cat_new)

    if args.format == "json":
        print(json.dumps({
            "program": new["program"],
            "from_version": old["version"],
            "to_version": new["version"],
            "changes": changes,
            "affected_courses": affected_courses(changes),
        }, ensure_ascii=False, indent=2))
    else:
        print(f"{new['program']} {old['version']} → {new['version']}")
        for c in changes:
            print(f"- {describe(c)}")
        if not changes:
            print("- Không có thay đổi.")


if __name__ == "__main__":
    main()
