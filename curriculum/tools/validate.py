#!/usr/bin/env python3
"""Kiểm tra danh mục môn học và chương trình đào tạo trước khi publish.

Cách dùng:
    python tools/validate.py --data data                 # in kết quả dễ đọc
    python tools/validate.py --data data --format github # annotation cho GitHub Actions
    python tools/validate.py --data data --format json   # để app hiển thị bình luận

Mã thoát: 0 khi không có lỗi (cảnh báo không chặn), 1 khi có ít nhất một lỗi.
"""
import argparse
import json
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"


@dataclass
class Issue:
    level: str   # "error" | "warning"
    file: str
    rule: str
    message: str


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_schema(name):
    with open(SCHEMA_DIR / name, encoding="utf-8") as f:
        return Draft202012Validator(json.load(f))


def check_schema(validator, doc, file, issues):
    ok = True
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.path)):
        where = "/".join(str(p) for p in err.path) or "(gốc)"
        issues.append(Issue("error", file, "schema", f"{where}: {err.message}"))
        ok = False
    return ok


def find_cycle(graph):
    """Trả về một chu trình (danh sách mã môn) nếu có, dùng DFS ba màu."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {node: WHITE for node in graph}
    stack = []

    def dfs(node):
        color[node] = GRAY
        stack.append(node)
        for nxt in graph.get(node, []):
            if nxt not in color:
                continue
            if color[nxt] == GRAY:
                return stack[stack.index(nxt):] + [nxt]
            if color[nxt] == WHITE:
                found = dfs(nxt)
                if found:
                    return found
        stack.pop()
        color[node] = BLACK
        return None

    for node in graph:
        if color[node] == WHITE:
            found = dfs(node)
            if found:
                return found
    return None


def check_catalog(catalog, file, issues):
    courses = {}
    for c in catalog["courses"]:
        if c["code"] in courses:
            issues.append(Issue("error", file, "duplicate-course", f"Mã môn {c['code']} bị khai báo nhiều lần."))
        courses[c["code"]] = c

    for code, c in courses.items():
        for kind in ("prerequisites", "corequisites"):
            for ref in c.get(kind, []):
                if ref == code:
                    issues.append(Issue("error", file, "self-reference", f"{code} tự tham chiếu chính nó trong {kind}."))
                elif ref not in courses:
                    issues.append(Issue("error", file, "unknown-course", f"{code} tham chiếu môn không tồn tại {ref} ({kind})."))

    graph = {code: c.get("prerequisites", []) for code, c in courses.items()}
    cycle = find_cycle(graph)
    if cycle:
        path = " → ".join(cycle)
        issues.append(Issue("error", file, "prerequisite-cycle", f"Môn tiên quyết bị vòng lặp: {path}."))
    return courses


def check_program(prog, courses, file, issues):
    rules = prog["rules"]
    taken_in = {}  # mã môn -> kỳ
    total = 0

    for t in sorted(prog["terms"], key=lambda t: t["term"]):
        credits = 0
        for code in t["courses"]:
            if code not in courses:
                issues.append(Issue("error", file, "unknown-course", f"Kỳ {t['term']}: môn {code} không có trong danh mục."))
                continue
            if code in taken_in:
                issues.append(Issue("error", file, "duplicate-in-program", f"Môn {code} xuất hiện ở cả kỳ {taken_in[code]} và kỳ {t['term']}."))
                continue
            taken_in[code] = t["term"]
            credits += courses[code]["credits"]
        total += credits

        if credits > rules["max_credits_per_term"]:
            issues.append(Issue("error", file, "term-credits",
                                f"Kỳ {t['term']} có {credits} tín chỉ, vượt tối đa {rules['max_credits_per_term']}."))
        if credits < rules["min_credits_per_term"]:
            issues.append(Issue("error", file, "term-credits",
                                f"Kỳ {t['term']} có {credits} tín chỉ, dưới tối thiểu {rules['min_credits_per_term']}."))

    for code, term in taken_in.items():
        c = courses[code]
        for pre in c.get("prerequisites", []):
            pre_term = taken_in.get(pre)
            if pre_term is None:
                issues.append(Issue("error", file, "missing-prerequisite",
                                    f"{code} (kỳ {term}) cần {pre}, nhưng {pre} không có trong chương trình."))
            elif pre_term >= term:
                issues.append(Issue("error", file, "prerequisite-order",
                                    f"{code} (kỳ {term}) cần học {pre} trước, nhưng {pre} đang ở kỳ {pre_term}."))
        for co in c.get("corequisites", []):
            co_term = taken_in.get(co)
            if co_term is None or co_term > term:
                issues.append(Issue("error", file, "corequisite",
                                    f"{code} (kỳ {term}) cần học {co} cùng kỳ hoặc trước đó."))

    for g in prog.get("electives", []):
        available = 0
        for code in g["courses"]:
            if code not in courses:
                issues.append(Issue("error", file, "unknown-course", f"Nhóm '{g['group']}': môn {code} không có trong danh mục."))
                continue
            if code in taken_in:
                issues.append(Issue("warning", file, "elective-overlap", f"Nhóm '{g['group']}': {code} đã là môn bắt buộc ở kỳ {taken_in[code]}."))
            available += courses[code]["credits"]
            before = {k for k, v in taken_in.items() if v < g["from_term"]}
            missing = [p for p in courses[code].get("prerequisites", []) if p not in before]
            if missing:
                issues.append(Issue("warning", file, "elective-prerequisite",
                                    f"Nhóm '{g['group']}': {code} cần {', '.join(missing)} mà chương trình chưa có trước kỳ {g['from_term']}."))
        if available < g["min_credits"]:
            issues.append(Issue("error", file, "elective-credits",
                                f"Nhóm '{g['group']}' chỉ có {available} tín chỉ để chọn, cần tối thiểu {g['min_credits']}."))
        total += g["min_credits"]

    if total != rules["total_credits"]:
        issues.append(Issue("error", file, "total-credits",
                            f"Tổng tín chỉ (bắt buộc + tự chọn tối thiểu) là {total}, quy định là {rules['total_credits']}."))


def validate(data_dir):
    data_dir = Path(data_dir)
    issues = []
    catalog_file = data_dir / "catalog.yaml"
    catalog = load_yaml(catalog_file)
    if not check_schema(load_schema("catalog.schema.json"), catalog, str(catalog_file), issues):
        return issues
    courses = check_catalog(catalog, str(catalog_file), issues)

    program_schema = load_schema("program.schema.json")
    for path in sorted((data_dir / "programs").glob("*.yaml")):
        prog = load_yaml(path)
        if check_schema(program_schema, prog, str(path), issues):
            check_program(prog, courses, str(path), issues)
    return issues


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data", help="thư mục chứa catalog.yaml và programs/")
    ap.add_argument("--format", choices=["text", "github", "json"], default="text")
    args = ap.parse_args()

    issues = validate(args.data)
    errors = [i for i in issues if i.level == "error"]

    if args.format == "json":
        print(json.dumps([asdict(i) for i in issues], ensure_ascii=False, indent=2))
    elif args.format == "github":
        for i in issues:
            print(f"::{i.level} file={i.file},title={i.rule}::{i.message}")
    else:
        for i in issues:
            tag = "LỖI" if i.level == "error" else "CẢNH BÁO"
            print(f"[{tag}] {i.file} ({i.rule}): {i.message}")
        warnings = len(issues) - len(errors)
        print(f"\n{len(errors)} lỗi, {warnings} cảnh báo.")

    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
