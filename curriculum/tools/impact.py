#!/usr/bin/env python3
"""Đánh giá tác động khi đổi từ phiên bản cũ sang phiên bản mới của chương trình đào tạo.

diff.py cho biết cái gì đổi. File này trả lời đổi như vậy thì ảnh hưởng tới đâu:
  - môn bị kéo theo: các môn cần (trực tiếp hoặc gián tiếp) môn vừa đổi,
  - tín chỉ của từng kỳ trước và sau,
  - lỗi và cảnh báo mới xuất hiện hoặc vừa được sửa (chạy validate.py trên cả hai bản),
  - sinh viên bị ảnh hưởng trực tiếp (có môn bị đổi) và gián tiếp (có môn bị kéo theo),
  - mức rủi ro thấp / trung bình / cao kèm lý do.

Cách dùng:
    python tools/impact.py --base cs-2026.1                 # so mọi ngành với một tag hoặc nhánh
    python tools/impact.py --base origin/main --format markdown
    python tools/impact.py --base cs-2026.1 --program cs --format json
    python tools/impact.py --base cs-2026.1 --propagation conditional   # phần A (tools/propagation.py, SON viết)
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

import diff as difftool
import propagation
import validate as v

RISK_ORDER = ["không đổi", "thấp", "trung bình", "cao"]


def git_yaml(ref, path):
    """Đọc file YAML ở một ref của git; None nếu file chưa tồn tại ở ref đó."""
    # encoding và as_posix để chạy đúng trên Windows (mặc định đọc bằng cp1252, đường dẫn dùng dấu gạch ngược)
    out = subprocess.run(["git", "show", f"{ref}:./{Path(path).as_posix()}"],
                         capture_output=True, encoding="utf-8")
    return yaml.safe_load(out.stdout) if out.returncode == 0 else None


def course_index(catalog):
    issues = []
    return v.check_catalog(catalog, "catalog.yaml", issues) if catalog else {}


def program_issues(prog, courses, file):
    issues = []
    v.check_program(prog, courses, file, issues)
    return {(i.level, i.message) for i in issues}


def dependents(prog, courses):
    """Môn -> các môn cần nó (đảo chiều quan hệ tiên quyết, học trước, song hành)."""
    out = {}
    rels = v.catalog_relations(courses) + [(r["from"], r["to"], r["type"]) for r in prog.get("relations", [])]
    for a, b, _ in rels:
        out.setdefault(a, set()).add(b)
    return out


def downstream(starts, *graphs):
    seen, stack = set(), list(starts)
    while stack:
        cur = stack.pop()
        for g in graphs:
            for nxt in g.get(cur, ()):
                if nxt not in seen and nxt not in starts:
                    seen.add(nxt)
                    stack.append(nxt)
    return seen


def term_credits(prog, courses):
    result = {}
    for t in prog["terms"]:
        total = 0
        for item in t["courses"]:
            if isinstance(item, dict):
                total += item["credits"]
            elif item in courses and v.counts(courses[item]):
                total += courses[item]["credits"]
        result[t["term"]] = total
    return result


def assess(old, new, cat_old, cat_new, students=(), propagation_mode="closure"):
    """propagation_mode: "closure" = bao đóng bắc cầu (mặc định, như trước); "conditional" = phần A, lan có điều kiện
    và xét kỳ hiện tại của sinh viên (khóa current_term trong subscribers), cần tools/propagation.py đã có code."""
    if propagation_mode not in ("closure", "conditional"):
        raise ValueError(f"propagation_mode không hợp lệ: {propagation_mode}")
    if propagation_mode == "conditional" and not propagation.implemented():
        raise NotImplementedError("tools/propagation.py chưa có code (phần A, SON viết)")
    c_old, c_new = course_index(cat_old), course_index(cat_new)
    changes = difftool.diff(old, new, cat_old, cat_new)
    changed = set(difftool.affected_courses(changes))

    new_terms = difftool.term_map(new)
    if propagation_mode == "conditional":
        pulled = propagation.conditional_downstream(changed, old, new, c_old, c_new)
    else:
        pulled = downstream(changed, dependents(old, c_old), dependents(new, c_new))
    k_new = propagation.term_index(new)
    pulled_list = [{"course": c, "term": new_terms.get(c)} for c in sorted(pulled)]

    tc_old, tc_new = term_credits(old, c_old), term_credits(new, c_new)
    credit_delta = [{"term": t, "before": tc_old.get(t, 0), "after": tc_new.get(t, 0)}
                    for t in sorted(tc_old.keys() | tc_new.keys()) if tc_old.get(t, 0) != tc_new.get(t, 0)]

    i_old = program_issues(old, c_old, "old")
    i_new = program_issues(new, c_new, "new")
    added = sorted(i_new - i_old)
    fixed = sorted(i_old - i_new)

    prog = new["program"]
    direct, indirect = [], []
    for s in students:
        if s.get("program", "").lower() != prog.lower():
            continue
        plan = set(s.get("plan", []))
        if propagation_mode == "conditional":
            kind = propagation.classify(plan, s.get("current_term"), changed, pulled, k_new)
            mine = propagation.remaining(plan, s.get("current_term"), k_new)
            if kind == "direct":
                direct.append({"id": s["id"], "courses": sorted(mine & changed)})
            elif kind == "indirect":
                indirect.append({"id": s["id"], "courses": sorted(mine & pulled)})
            continue
        if plan & changed:
            direct.append({"id": s["id"], "courses": sorted(plan & changed)})
        elif plan & pulled:
            indirect.append({"id": s["id"], "courses": sorted(plan & pulled)})

    reasons, level = [], "không đổi" if not changes else "thấp"

    def bump(to, why):
        nonlocal level
        reasons.append(why)
        if RISK_ORDER.index(to) > RISK_ORDER.index(level):
            level = to

    new_errors = [m for lvl, m in added if lvl == "error"]
    if new_errors:
        bump("cao", f"{len(new_errors)} lỗi mới khi kiểm tra")
    kinds = {c["type"] for c in changes}
    if "removed" in kinds:
        bump("cao", "có môn bị bỏ khỏi lộ trình")
    if "rules-changed" in kinds:
        bump("cao", "đổi quy định tín chỉ")
    if "prerequisites-changed" in kinds:
        bump("trung bình", "đổi quan hệ tiên quyết")
    if pulled:
        bump("trung bình", f"{len(pulled)} môn khác phụ thuộc vào môn bị đổi")
    if credit_delta:
        bump("thấp", f"tín chỉ thay đổi ở {len(credit_delta)} kỳ")
    if indirect:
        bump("trung bình", f"{len(indirect)} sinh viên bị ảnh hưởng gián tiếp")

    return {
        "program": prog,
        "from_version": old["version"],
        "to_version": new["version"],
        "risk": level,
        "reasons": reasons,
        "changes": changes,
        "affected_courses": sorted(changed),
        "downstream_courses": pulled_list,
        "term_credits": credit_delta,
        "new_issues": [{"level": lvl, "message": m} for lvl, m in added],
        "fixed_issues": [{"level": lvl, "message": m} for lvl, m in fixed],
        "students": {"direct": direct, "indirect": indirect},
    }


def to_markdown(r):
    lines = [f"### {r['program']} {r['from_version']} → {r['to_version']}: rủi ro **{r['risk']}**", ""]
    if r["reasons"]:
        lines += [f"Lý do: {'; '.join(r['reasons'])}.", ""]
    if not r["changes"]:
        return "\n".join(lines + ["Không có thay đổi.", ""])
    lines += ["**Thay đổi**", ""] + [f"- {difftool.describe(c)}" for c in r["changes"]] + [""]
    if r["downstream_courses"]:
        items = ", ".join(f"{d['course']} (kỳ {d['term']})" if d["term"] else f"{d['course']} (tự chọn)" for d in r["downstream_courses"])
        lines += [f"**Môn bị kéo theo:** {items}", ""]
    if r["term_credits"]:
        lines += ["| Kỳ | Trước | Sau |", "|---|---|---|"]
        lines += [f"| {t['term']} | {t['before']} | {t['after']} |" for t in r["term_credits"]] + [""]
    for title, key in (("Lỗi/cảnh báo mới", "new_issues"), ("Đã sửa", "fixed_issues")):
        if r[key]:
            lines += [f"**{title}**", ""]
            lines += [f"- {'LỖI' if i['level'] == 'error' else 'Cảnh báo'}: {i['message']}" for i in r[key]] + [""]
    st = r["students"]
    if st["direct"] or st["indirect"]:
        lines.append(f"**Sinh viên:** {len(st['direct'])} trực tiếp, {len(st['indirect'])} gián tiếp")
        lines += [f"- {s['id']} (trực tiếp): {', '.join(s['courses'])}" for s in st["direct"]]
        lines += [f"- {s['id']} (gián tiếp, môn bị kéo theo): {', '.join(s['courses'])}" for s in st["indirect"]]
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="tag hoặc nhánh của phiên bản cũ, ví dụ cs-2026.1 hoặc origin/main")
    ap.add_argument("--data", default="data")
    ap.add_argument("--program", help="chỉ đánh giá một ngành, ví dụ cs")
    ap.add_argument("--subscribers", default="subscribers.yaml")
    ap.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    ap.add_argument("--propagation", choices=["closure", "conditional"], default="closure",
                    help="closure = như trước; conditional = phần A (tools/propagation.py)")
    args = ap.parse_args()

    data = Path(args.data)
    cat_new = v.load_yaml(data / "catalog.yaml")
    cat_old = git_yaml(args.base, data / "catalog.yaml") or cat_new
    sub = Path(args.subscribers)
    students = (v.load_yaml(sub) or {}).get("students", []) if sub.exists() else []

    names = [args.program] if args.program else sorted(p.stem for p in (data / "programs").glob("*.yaml"))
    reports = []
    for name in names:
        new = v.load_yaml(data / "programs" / f"{name}.yaml")
        old = git_yaml(args.base, data / "programs" / f"{name}.yaml")
        if old is None:
            continue  # ngành mới, chưa có bản cũ để so
        try:
            r = assess(old, new, cat_old, cat_new, students, args.propagation)
        except NotImplementedError as e:
            print(f"Lỗi: {e}", file=sys.stderr)
            return 2
        if r["changes"] or args.program:
            reports.append(r)

    if args.format == "json":
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    elif not reports:
        print(f"Không có ngành nào thay đổi so với {args.base}.")
    else:
        body = "\n".join(to_markdown(r) for r in reports)
        print(body if args.format == "markdown" else body.replace("**", ""))


if __name__ == "__main__":
    sys.exit(main())
