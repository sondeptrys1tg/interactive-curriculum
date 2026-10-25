#!/usr/bin/env python3
"""Chạy bộ luật Rego trong policy/ (Open Policy Agent) trên dữ liệu curriculum.

Cùng đầu vào, cùng định dạng kết quả với validate.py, để hai bản luật thay thế được cho nhau.
Kiểm tra cấu trúc vẫn dùng JSON Schema trong schema/; luật nghiệp vụ chạy bằng OPA.

Cách dùng:
    python tools/policy_check.py --data data                  # in kết quả dễ đọc
    python tools/policy_check.py --data data --format github  # annotation cho GitHub Actions
    python tools/policy_check.py --data data --compare        # so với validate.py, lệch thì mã thoát 2

Cần lệnh `opa` trong PATH, hoặc đặt biến môi trường OPA=/đường/dẫn/opa.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import validate as v

POLICY_DIR = Path(__file__).resolve().parent.parent / "policy"


def opa_batch(cases):
    """Chạy luật trên nhiều bộ {catalog, program} trong một lần gọi OPA."""
    out = subprocess.run(
        [os.environ.get("OPA", "opa"), "eval", "--format", "json", "--stdin-input",
         "--data", str(POLICY_DIR), "data.curriculum.batch"],
        input=json.dumps({"cases": cases}), capture_output=True, encoding="utf-8", check=True,
    )
    return json.loads(out.stdout)["result"][0]["expressions"][0]["value"]


def check_cases(cases):
    """Schema + luật Rego cho nhiều bộ dữ liệu. Mỗi bộ trả về (lỗi danh mục, lỗi chương trình)."""
    cat_schema, prog_schema = v.load_schema("catalog.schema.json"), v.load_schema("program.schema.json")
    results, todo = [None] * len(cases), []
    for i, c in enumerate(cases):
        cat_issues, prog_issues = [], []
        if not v.check_schema(cat_schema, c["catalog"], "catalog", cat_issues):
            results[i] = (cat_issues, [])
        elif c.get("program") is not None and not v.check_schema(prog_schema, c["program"], "program", prog_issues):
            results[i] = (None, prog_issues)  # lỗi danh mục điền sau từ OPA
            todo.append(i)
        else:
            todo.append(i)
    if todo:
        batch = opa_batch([{"catalog": cases[i]["catalog"], "program": cases[i].get("program") or {}} for i in todo])
        for i, r in zip(todo, batch):
            to_issues = lambda xs, f: [v.Issue(x["level"], f, x["rule"], x["message"]) for x in xs]
            cat = to_issues(r["catalog"], "catalog")
            if results[i] is not None:      # chương trình sai schema: chỉ lấy lỗi danh mục
                results[i] = (cat, results[i][1])
            else:
                results[i] = (cat, to_issues(r["program"], "program") if cases[i].get("program") else [])
    return results


def validate(data_dir):
    data_dir = Path(data_dir)
    catalog_file = data_dir / "catalog.yaml"
    catalog = v.load_yaml(catalog_file)
    paths = sorted((data_dir / "programs").glob("*.yaml"))
    cases = [{"catalog": catalog, "program": v.load_yaml(p)} for p in paths] or [{"catalog": catalog}]
    results = check_cases(cases)
    issues = [v.Issue(i.level, str(catalog_file), i.rule, i.message) for i in results[0][0]]
    for path, (_, prog_issues) in zip(paths, results):
        issues += [v.Issue(i.level, str(path), i.rule, i.message) for i in prog_issues]
    return issues


def normalize(issues):
    """Tập (file, mức, luật, nội dung) để so sánh. Vòng lặp chỉ so tên luật, vì hai bản in đường đi khác nhau."""
    return {(i.file, i.level, i.rule, "" if i.rule == "prerequisite-cycle" else i.message) for i in issues}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data", help="thư mục chứa catalog.yaml và programs/")
    ap.add_argument("--format", choices=["text", "github", "json"], default="text")
    ap.add_argument("--compare", action="store_true", help="so với validate.py, lệch thì mã thoát 2")
    args = ap.parse_args()

    issues = validate(args.data)
    if args.compare:
        a, b = normalize(v.validate(args.data)), normalize(issues)
        for tag, diff in (("chỉ validate.py", a - b), ("chỉ Rego", b - a)):
            for f, lvl, rule, msg in sorted(diff):
                print(f"[{tag}] {f} ({rule}, {lvl}): {msg}")
        print(f"So sánh {args.data}: validate.py {len(a)}, Rego {len(b)}, lệch {len(a ^ b)}.")
        sys.exit(2 if a != b else 0)

    errors = [i for i in issues if i.level == "error"]
    if args.format == "json":
        print(json.dumps([vars(i) for i in issues], ensure_ascii=False, indent=2))
    elif args.format == "github":
        for i in issues:
            print(f"::{i.level} file={i.file},title={i.rule}::{i.message}")
    else:
        for i in issues:
            tag = "LỖI" if i.level == "error" else "CẢNH BÁO"
            print(f"[{tag}] {i.file} ({i.rule}): {i.message}")
        print(f"\n{len(errors)} lỗi, {len(issues) - len(errors)} cảnh báo.")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
