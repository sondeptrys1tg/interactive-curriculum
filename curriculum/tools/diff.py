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
    """Mã môn -> kỳ. Chỗ trống tự chọn được ghi là '<nhóm>#<thứ tự>'."""
    result, seen = {}, {}
    for t in prog["terms"]:
        for item in t["courses"]:
            if isinstance(item, dict):
                seen[item["slot"]] = seen.get(item["slot"], 0) + 1
                result[f"{item['slot']}#{seen[item['slot']]}"] = t["term"]
            else:
                result[item] = t["term"]
    return result


def prereq_map(catalog, prog):
    """Mã môn -> các quan hệ dạng 'loại:môn', gộp danh mục và sơ đồ của ngành."""
    rel = {}
    kinds = {"prerequisites": "prerequisite", "previous": "previous", "corequisites": "corequisite"}
    for c in (catalog or {}).get("courses", []):
        for kind, t in kinds.items():
            for ref in c.get(kind, []):
                rel.setdefault(c["code"], []).append(f"{t}:{ref}")
    for r in prog.get("relations", []):
        rel.setdefault(r["to"], []).append(f"{r['type']}:{r['from']}")
    return {k: sorted(set(v)) for k, v in rel.items()}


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

    pa, pb = prereq_map(cat_old, old), prereq_map(cat_new, new)
    for code in sorted(b.keys() & a.keys()):
        if pa.get(code, []) != pb.get(code, []):
            changes.append({"type": "prerequisites-changed", "course": code, "before": pa.get(code, []), "after": pb.get(code, [])})

    if old["rules"] != new["rules"]:
        changes.append({"type": "rules-changed", "before": old["rules"], "after": new["rules"]})
    if old.get("electives", []) != new.get("electives", []):
        changes.append({"type": "electives-changed"})
    return changes


def affected_courses(changes):
    """Mã môn mà sinh viên có trong kế hoạch sẽ cần được báo."""
    return sorted({c["course"] for c in changes if "course" in c and "#" not in c["course"]})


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
        return f"Đổi quan hệ môn của {c['course']}: {before} → {after}"
    if t == "rules-changed":
        return f"Đổi quy định tín chỉ: {c['before']} → {c['after']}"
    if t == "electives-changed":
        return "Đổi danh sách môn tự chọn"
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
