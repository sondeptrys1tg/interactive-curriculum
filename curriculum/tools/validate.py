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


RELATION_KINDS = {"prerequisites": "prerequisite", "previous": "previous", "corequisites": "corequisite"}
LABEL = {"prerequisite": "tiên quyết", "previous": "học trước", "corequisite": "song hành"}


def counts(course):
    return course.get("counts_toward_total", True)


def check_catalog(catalog, file, issues):
    courses = {}
    for c in catalog["courses"]:
        if c["code"] in courses:
            issues.append(Issue("error", file, "duplicate-course", f"Mã môn {c['code']} bị khai báo nhiều lần."))
        courses[c["code"]] = c

    for code, c in courses.items():
        if "theory" in c and "lab" in c and c["theory"] + c["lab"] != c["credits"]:
            issues.append(Issue("error", file, "credit-split",
                                f"{code}: lý thuyết {c['theory']} + thực hành {c['lab']} khác tổng {c['credits']} tín chỉ."))
        for kind in RELATION_KINDS:
            for ref in c.get(kind, []):
                if ref == code:
                    issues.append(Issue("error", file, "self-reference", f"{code} tự tham chiếu chính nó trong {kind}."))
                elif ref not in courses:
                    issues.append(Issue("error", file, "unknown-course", f"{code} tham chiếu môn không tồn tại {ref} ({kind})."))

    report_cycle(catalog_relations(courses), file, issues)
    return courses


def catalog_relations(courses):
    """Quan hệ khai báo trong danh mục, dạng (from, to, type)."""
    return [(ref, code, t) for code, c in courses.items() for kind, t in RELATION_KINDS.items() for ref in c.get(kind, [])]


def find_cycle_in(relations):
    graph = {}
    for a, b, t in relations:
        if t != "corequisite":
            graph.setdefault(b, []).append(a)
            graph.setdefault(a, [])
    return find_cycle(graph)


def report_cycle(relations, file, issues):
    cycle = find_cycle_in(relations)
    if cycle:
        issues.append(Issue("error", file, "prerequisite-cycle", f"Môn tiên quyết bị vòng lặp: {' → '.join(cycle)}."))


def check_program(prog, courses, file, issues):
    rules = prog["rules"]
    groups = {g["group"]: g for g in prog.get("electives", [])}
    taken_in = {}      # mã môn -> kỳ
    slot_credits = {}  # nhóm tự chọn -> tổng tín chỉ cần
    first_slot = {}    # nhóm tự chọn -> kỳ đầu tiên có chỗ trống
    credits_by_term = {}
    terms = sorted(prog["terms"], key=lambda t: t["term"])

    for t in terms:
        n = t["term"]
        credits = 0
        for item in t["courses"]:
            if isinstance(item, dict):
                g = item["slot"]
                if g not in groups:
                    issues.append(Issue("error", file, "unknown-elective-group", f"Kỳ {n}: nhóm tự chọn '{g}' chưa khai báo trong electives."))
                slot_credits[g] = slot_credits.get(g, 0) + item["credits"]
                first_slot.setdefault(g, n)
                credits += item["credits"]
                continue
            code = item
            if code not in courses:
                issues.append(Issue("error", file, "unknown-course", f"Kỳ {n}: môn {code} không có trong danh mục."))
                continue
            if code in taken_in:
                issues.append(Issue("error", file, "duplicate-in-program", f"Môn {code} xuất hiện ở cả kỳ {taken_in[code]} và kỳ {n}."))
                continue
            taken_in[code] = n
            if counts(courses[code]):
                credits += courses[code]["credits"]
        credits_by_term[n] = credits

        if t.get("kind", "main") == "summer":
            limit = rules.get("max_credits_summer", rules["max_credits_per_term"])
            if credits > limit:
                issues.append(Issue("error", file, "term-credits", f"Kỳ hè {n} có {credits} tín chỉ, vượt tối đa {limit}."))
            continue
        if credits > rules["max_credits_per_term"]:
            issues.append(Issue("error", file, "term-credits",
                                f"Kỳ {n} có {credits} tín chỉ, vượt tối đa {rules['max_credits_per_term']}."))
        exempt = t is terms[-1] or "min_exempt" in t
        if credits < rules["min_credits_per_term"] and not exempt:
            issues.append(Issue("error", file, "term-credits",
                                f"Kỳ {n} có {credits} tín chỉ, dưới tối thiểu {rules['min_credits_per_term']}."))

    # Quan hệ của ngành = quan hệ chung trong danh mục + quan hệ trong sơ đồ của ngành.
    relations = catalog_relations(courses)
    unverified = 0
    for r in prog.get("relations", []):
        bad = [x for x in (r["from"], r["to"]) if x not in courses]
        for x in bad:
            issues.append(Issue("error", file, "unknown-course", f"Quan hệ {r['from']} → {r['to']}: môn {x} không có trong danh mục."))
        if r["from"] == r["to"]:
            issues.append(Issue("error", file, "self-reference", f"{r['from']} tự tham chiếu chính nó."))
        elif not bad:
            relations.append((r["from"], r["to"], r["type"]))
        if r.get("verified") is False:
            unverified += 1
    if prog.get("relations") and not find_cycle_in(catalog_relations(courses)):
        report_cycle(relations, file, issues)  # vòng lặp chỉ có trong danh mục đã báo ở catalog.yaml
    if unverified:
        issues.append(Issue("warning", file, "relation-unverified",
                            f"{unverified} quan hệ đọc từ sơ đồ ảnh chưa được đối chiếu (verified: false)."))

    needs = {}  # mã môn -> [(môn cần, loại)]
    for a, b, t in relations:
        needs.setdefault(b, []).append((a, t))

    for code, term in taken_in.items():
        for pre, t in needs.get(code, []):
            pre_term = taken_in.get(pre)
            if t == "corequisite":
                if pre_term is None or pre_term > term:
                    issues.append(Issue("error", file, "corequisite", f"{code} (kỳ {term}) cần học {pre} cùng kỳ hoặc trước đó."))
            elif pre_term is None:
                issues.append(Issue("error", file, "missing-prerequisite",
                                    f"{code} (kỳ {term}) cần {pre} ({LABEL[t]}), nhưng {pre} không có trong chương trình."))
            elif pre_term >= term:
                issues.append(Issue("error", file, "prerequisite-order",
                                    f"{code} (kỳ {term}) cần học {pre} trước ({LABEL[t]}), nhưng {pre} đang ở kỳ {pre_term}."))

    total = sum(credits_by_term.values())
    for name, g in groups.items():
        if name not in slot_credits:
            issues.append(Issue("warning", file, "elective-unused", f"Nhóm '{name}' không có chỗ trống nào trong lộ trình."))
        if g["kind"] == "free":
            continue
        available = 0
        for code in g.get("courses", []):
            if code not in courses:
                issues.append(Issue("error", file, "unknown-course", f"Nhóm '{name}': môn {code} không có trong danh mục."))
                continue
            if code in taken_in:
                issues.append(Issue("warning", file, "elective-overlap", f"Nhóm '{name}': {code} đã là môn bắt buộc ở kỳ {taken_in[code]}."))
                continue
            available += courses[code]["credits"]
            start = first_slot.get(name)
            if start is None:
                continue
            missing = [p for p, t in needs.get(code, []) if t != "corequisite" and taken_in.get(p, start) >= start]
            if missing:
                issues.append(Issue("warning", file, "elective-prerequisite",
                                    f"Nhóm '{name}': {code} cần {', '.join(missing)} mà chương trình chưa có trước kỳ {start}."))
        if available < slot_credits.get(name, 0) and not g.get("allow_free_elective"):
            issues.append(Issue("error", file, "elective-credits",
                                f"Nhóm '{name}' chỉ có {available} tín chỉ để chọn, lộ trình cần {slot_credits[name]}."))

    if total != rules["total_credits"]:
        issues.append(Issue("error", file, "total-credits",
                            f"Tổng tín chỉ của lộ trình là {total}, quy định là {rules['total_credits']}."))

    thesis = rules.get("thesis")
    if thesis:
        tterm = taken_in.get(thesis["course"])
        if tterm is None:
            issues.append(Issue("error", file, "thesis", f"Môn luận văn {thesis['course']} không có trong lộ trình."))
        else:
            before = sum(c for n, c in credits_by_term.items() if n < tterm)
            if before < thesis["min_accumulated_credits"]:
                issues.append(Issue("error", file, "thesis",
                                    f"Đến trước kỳ {tterm} mới tích lũy {before} tín chỉ, luận văn cần tối thiểu {thesis['min_accumulated_credits']}."))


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
