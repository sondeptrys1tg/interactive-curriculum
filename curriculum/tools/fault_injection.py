#!/usr/bin/env python3
"""Thí nghiệm tiêm lỗi (fault injection): đo bộ luật bắt được bao nhiêu lỗi xếp chương trình.

Lấy 4 chương trình thật (đã hợp lệ), tự sinh các bản sai theo từng toán tử đột biến mô phỏng
một loại sai sót của người soạn, rồi chạy qua:
  - validate.py (bản luật Python cũ),
  - bộ luật Rego trong policy/ (qua OPA),
  - riêng JSON Schema (để so: nếu chỉ kiểm tra cấu trúc thì bắt được bao nhiêu).
Kèm các thay đổi hợp lệ để đo báo nhầm. Mọi bản đột biến đều được so kết quả giữa Python và Rego
(kiểm thử khác biệt).

Cách dùng:
    python tools/fault_injection.py --out experiments/fault-injection
    python tools/fault_injection.py --per-operator 10 --seed 1

Cần lệnh `opa` (xem policy_check.py).
"""
import argparse
import copy
import csv
import random
import time
from collections import defaultdict
from pathlib import Path

import policy_check
import validate as v

# ---------------------------------------------------------------- tiện ích trên dữ liệu


def courses_of(prog):
    """[(kỳ, mã môn)] của các môn bắt buộc (bỏ chỗ trống tự chọn)."""
    return [(t["term"], c) for t in prog["terms"] for c in t["courses"] if isinstance(c, str)]


def term_map(prog):
    out = {}
    for n, c in courses_of(prog):
        out.setdefault(c, n)
    return out


def find_term(prog, n):
    return next(t for t in prog["terms"] if t["term"] == n)


def remove_course(prog, code):
    for t in prog["terms"]:
        if code in t["courses"]:
            t["courses"].remove(code)
            return


def credits(cat, code):
    return next(c["credits"] for c in cat["courses"] if c["code"] == code)


def counts(cat, code):
    return next(c.get("counts_toward_total", True) for c in cat["courses"] if c["code"] == code)


def term_credits(cat, t):
    return sum(i["credits"] if isinstance(i, dict) else (credits(cat, i) if counts(cat, i) else 0) for i in t["courses"])


def requirements(cat, prog):
    """[(môn trước, môn sau, loại)] từ danh mục và sơ đồ của ngành."""
    kinds = {"prerequisites": "prerequisite", "previous": "previous", "corequisites": "corequisite"}
    rels = [(r, c["code"], t) for c in cat["courses"] for k, t in kinds.items() for r in c.get(k, [])]
    return rels + [(r["from"], r["to"], r["type"]) for r in prog.get("relations", [])]


def related(cat, prog):
    """Mã môn có dính tới bất kỳ quan hệ nào."""
    return {x for a, b, _ in requirements(cat, prog) for x in (a, b)}


def typo(code, catalog_codes):
    """Gõ nhầm một chữ số, ra mã không có trong danh mục (kiểu IT160IU -> IT060IU ở PR #30)."""
    digits = [i for i, ch in enumerate(code) if ch.isdigit()]
    for i in digits:
        for d in "0123456789":
            cand = code[:i] + d + code[i + 1:]
            if cand != code and cand not in catalog_codes:
                return cand
    return None


# ---------------------------------------------------------------- toán tử đột biến
# Mỗi toán tử sinh danh sách (mô tả, catalog', program'). expected: luật phải bắt; None = thay đổi hợp lệ.

OPERATORS = []


def operator(name, label, expected):
    def wrap(fn):
        OPERATORS.append((name, label, expected, fn))
        return fn
    return wrap


@operator("move-before-prereq", "Xếp môn vào cùng kỳ hoặc trước môn tiên quyết", {"prerequisite-order"})
def op_move_before(cat, prog):
    tm = term_map(prog)
    for a, b, t in requirements(cat, prog):
        if t != "corequisite" and a in tm and b in tm and tm[a] < tm[b]:
            p = copy.deepcopy(prog)
            remove_course(p, b)
            find_term(p, tm[a])["courses"].append(b)
            yield f"{b}: kỳ {tm[b]} → kỳ {tm[a]} (cần {a})", cat, p


@operator("drop-prereq", "Quên môn tiên quyết trong lộ trình", {"missing-prerequisite"})
def op_drop_prereq(cat, prog):
    tm = term_map(prog)
    seen = set()
    for a, b, t in requirements(cat, prog):
        if t != "corequisite" and a in tm and b in tm and a not in seen:
            seen.add(a)
            p = copy.deepcopy(prog)
            remove_course(p, a)
            yield f"bỏ {a} (môn trước của {b})", cat, p


@operator("drop-coreq", "Quên môn song hành (lab đi kèm lý thuyết)", {"corequisite"})
def op_drop_coreq(cat, prog):
    tm = term_map(prog)
    for a, b, t in requirements(cat, prog):
        if t == "corequisite" and a in tm and b in tm:
            p = copy.deepcopy(prog)
            remove_course(p, a)
            yield f"bỏ {a} (song hành với {b})", cat, p


@operator("overload-term", "Dồn quá nhiều môn vào một kỳ chính", {"term-credits"})
def op_overload(cat, prog):
    tm = term_map(prog)
    spare = [c["code"] for c in cat["courses"] if c["code"] not in tm and c.get("counts_toward_total", True)]
    for t in prog["terms"]:
        if t.get("kind", "main") != "main":
            continue
        p = copy.deepcopy(prog)
        tt = find_term(p, t["term"])
        added = []
        for code in spare:
            if term_credits(cat, tt) > prog["rules"]["max_credits_per_term"]:
                break
            tt["courses"].append(code)
            added.append(code)
        yield f"kỳ {t['term']}: thêm {', '.join(added)}", cat, p


@operator("underload-term", "Kỳ chính quá nhẹ (rút bớt môn)", {"term-credits"})
def op_underload(cat, prog):
    last = max(t["term"] for t in prog["terms"])
    for t in prog["terms"]:
        if t.get("kind", "main") != "main" or t["term"] == last or "min_exempt" in t:
            continue
        p = copy.deepcopy(prog)
        tt = find_term(p, t["term"])
        removed = []
        while term_credits(cat, tt) >= prog["rules"]["min_credits_per_term"] and tt["courses"]:
            removed.append(tt["courses"].pop())
        yield f"kỳ {t['term']}: rút {len(removed)} mục", cat, p


@operator("overload-summer", "Kỳ hè vượt 12 tín chỉ", {"term-credits"})
def op_overload_summer(cat, prog):
    tm = term_map(prog)
    spare = [c["code"] for c in cat["courses"] if c["code"] not in tm and c.get("counts_toward_total", True)]
    limit = prog["rules"].get("max_credits_summer", prog["rules"]["max_credits_per_term"])
    for t in prog["terms"]:
        if t.get("kind") == "summer":
            for start in range(0, len(spare), 3):
                p = copy.deepcopy(prog)
                tt = find_term(p, t["term"])
                pool = spare[start:] + spare[:start]
                while term_credits(cat, tt) <= limit:
                    tt["courses"].append(pool.pop(0))
                yield f"kỳ hè {t['term']}: thêm môn từ vị trí {start}", cat, p


@operator("credit-typo", "Gõ sai số tín chỉ trong danh mục", {"credit-split"})
def op_credit_typo(cat, prog):
    tm = term_map(prog)
    for i, c in enumerate(cat["courses"]):
        if c["code"] in tm and "theory" in c and "lab" in c:
            for delta in (1, -1):
                if c["credits"] + delta < 1:
                    continue
                k = copy.deepcopy(cat)
                k["courses"][i]["credits"] += delta
                yield f"{c['code']}: {c['credits']} → {c['credits'] + delta} tín chỉ", k, prog


@operator("cycle", "Thêm quan hệ ngược chiều tạo vòng lặp", {"prerequisite-cycle"})
def op_cycle(cat, prog):
    for r in prog.get("relations", []):
        if r["type"] != "corequisite":
            p = copy.deepcopy(prog)
            p["relations"].append({"from": r["to"], "to": r["from"], "type": "prerequisite", "verified": True})
            yield f"thêm {r['to']} → {r['from']}", cat, p


@operator("code-typo-term", "Gõ nhầm mã môn trong lộ trình", {"unknown-course"})
def op_code_typo_term(cat, prog):
    codes = {c["code"] for c in cat["courses"]}
    for n, code in courses_of(prog):
        bad = typo(code, codes)
        if bad:
            p = copy.deepcopy(prog)
            t = find_term(p, n)
            t["courses"][t["courses"].index(code)] = bad
            yield f"kỳ {n}: {code} → {bad}", cat, p


@operator("code-typo-relation", "Gõ nhầm mã môn trong quan hệ (lỗi thật ở PR #30)", {"unknown-course"})
def op_code_typo_relation(cat, prog):
    codes = {c["code"] for c in cat["courses"]}
    for i, r in enumerate(prog.get("relations", [])):
        for end in ("from", "to"):
            bad = typo(r[end], codes)
            if bad:
                p = copy.deepcopy(prog)
                p["relations"][i][end] = bad
                yield f"quan hệ {r['from']} → {r['to']}: {end} {r[end]} → {bad}", cat, p


@operator("type-typo", "Gõ sai loại quan hệ, ví dụ 'corequisites' (lỗi thật ở PR #30)", {"schema"})
def op_type_typo(cat, prog):
    for i, r in enumerate(prog.get("relations", [])):
        p = copy.deepcopy(prog)
        p["relations"][i]["type"] = r["type"] + "s"
        yield f"quan hệ {r['from']} → {r['to']}: '{r['type']}s'", cat, p


@operator("duplicate", "Một môn xếp ở hai kỳ", {"duplicate-in-program"})
def op_duplicate(cat, prog):
    terms = [t["term"] for t in prog["terms"]]
    for n, code in courses_of(prog):
        other = next(m for m in terms if m != n)
        p = copy.deepcopy(prog)
        find_term(p, other)["courses"].append(code)
        yield f"{code}: thêm vào kỳ {other}", cat, p


@operator("thesis-early", "Xếp luận văn khi chưa đủ tín chỉ tích lũy", {"thesis"})
def op_thesis_early(cat, prog):
    th = prog["rules"]["thesis"]
    tm = term_map(prog)
    for t in prog["terms"]:
        if t["term"] < tm[th["course"]]:
            before = sum(term_credits(cat, x) for x in prog["terms"] if x["term"] < t["term"])
            if before < th["min_accumulated_credits"]:
                p = copy.deepcopy(prog)
                remove_course(p, th["course"])
                find_term(p, t["term"])["courses"].append(th["course"])
                yield f"luận văn sang kỳ {t['term']} (mới {before} tín chỉ)", cat, p


@operator("valid-swap", "HỢP LỆ: đổi chỗ hai môn cùng tín chỉ, không dính quan hệ nào", None)
def op_valid_swap(cat, prog):
    rel = related(cat, prog) | {prog["rules"]["thesis"]["course"]}
    free = [(n, c) for n, c in courses_of(prog) if c not in rel and counts(cat, c)]
    for i, (n1, c1) in enumerate(free):
        for n2, c2 in free[i + 1:]:
            if n1 != n2 and credits(cat, c1) == credits(cat, c2):
                p = copy.deepcopy(prog)
                t1, t2 = find_term(p, n1), find_term(p, n2)
                t1["courses"][t1["courses"].index(c1)] = c2
                t2["courses"][t2["courses"].index(c2)] = c1
                yield f"đổi {c1} (kỳ {n1}) ↔ {c2} (kỳ {n2})", cat, p


@operator("valid-reorder", "HỢP LỆ: đổi thứ tự môn trong cùng một kỳ", None)
def op_valid_reorder(cat, prog):
    for t in prog["terms"]:
        if len(t["courses"]) > 1:
            p = copy.deepcopy(prog)
            find_term(p, t["term"])["courses"].reverse()
            yield f"kỳ {t['term']}: đảo thứ tự", cat, p


@operator("valid-metadata", "HỢP LỆ: đổi version, nhãn kỳ, ghi chú", None)
def op_valid_metadata(cat, prog):
    p = copy.deepcopy(prog)
    p["version"] = "2099.9"
    yield "đổi version", cat, p
    for t in prog["terms"]:
        p = copy.deepcopy(prog)
        find_term(p, t["term"])["label"] = f"Học kỳ {t['term']}"
        yield f"kỳ {t['term']}: đổi nhãn", cat, p


# ---------------------------------------------------------------- chạy


def python_check(cat, prog):
    issues = []
    if not v.check_schema(v.load_schema("catalog.schema.json"), cat, "catalog", issues):
        return issues
    courses = v.check_catalog(cat, "catalog", issues)
    if v.check_schema(v.load_schema("program.schema.json"), prog, "program", issues):
        v.check_program(prog, courses, "program", issues)
    return issues


def schema_only(cat, prog):
    issues = []
    v.check_schema(v.load_schema("catalog.schema.json"), cat, "catalog", issues)
    v.check_schema(v.load_schema("program.schema.json"), prog, "program", issues)
    return issues


def key(issues):
    return {(i.level, i.rule, "" if i.rule == "prerequisite-cycle" else i.message) for i in issues}


def errors(issues):
    return {i.rule for i in issues if i.level == "error"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="experiments/fault-injection")
    ap.add_argument("--per-operator", type=int, default=25, help="tối đa số bản đột biến mỗi toán tử mỗi ngành")
    ap.add_argument("--seed", type=int, default=2026)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    data = Path(args.data)
    cat = v.load_yaml(data / "catalog.yaml")
    programs = {p.stem: v.load_yaml(p) for p in sorted((data / "programs").glob("*.yaml"))}

    mutants = []
    for name, prog in programs.items():
        assert not errors(python_check(cat, prog)), f"{name} gốc phải hợp lệ"
        for op, label, expected, fn in OPERATORS:
            cands = list(fn(cat, prog))
            rng.shuffle(cands)
            for desc, c, p in cands[:args.per_operator]:
                mutants.append({"program": name, "operator": op, "expected": expected, "desc": desc, "catalog": c, "prog": p})

    t0 = time.perf_counter()
    py = [python_check(m["catalog"], m["prog"]) for m in mutants]
    t_py = time.perf_counter() - t0
    t0 = time.perf_counter()
    rego = [c + p for c, p in policy_check.check_cases([{"catalog": m["catalog"], "program": m["prog"]} for m in mutants])]
    t_rego = time.perf_counter() - t0
    sch = [schema_only(m["catalog"], m["prog"]) for m in mutants]

    rows, stats = [], defaultdict(lambda: defaultdict(int))
    for m, a, b, s in zip(mutants, py, rego, sch):
        exp = m["expected"]
        ea, eb, es = errors(a), errors(b), errors(s)
        row = {
            "program": m["program"], "operator": m["operator"], "mutation": m["desc"],
            "expected": ",".join(sorted(exp)) if exp else "(hợp lệ)",
            "python_errors": ",".join(sorted(ea)), "rego_errors": ",".join(sorted(eb)),
            "schema_only_errors": ",".join(sorted(es)),
            "agree": key(a) == key(b),
        }
        if exp:
            row["caught_python"] = bool(ea & exp)
            row["caught_rego"] = bool(eb & exp)
            row["caught_schema_only"] = bool(es & exp)
        else:
            row["false_positive_python"] = bool(ea)
            row["false_positive_rego"] = bool(eb)
        rows.append(row)
        st = stats[m["operator"]]
        st["n"] += 1
        st["agree"] += row["agree"]
        for k in ("caught_python", "caught_rego", "caught_schema_only", "false_positive_python", "false_positive_rego"):
            st[k] += row.get(k, False)
        st["rules_rego"] += len(eb)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "results.csv", "w", newline="", encoding="utf-8") as f:
        fields = ["program", "operator", "mutation", "expected", "python_errors", "rego_errors", "schema_only_errors",
                  "caught_python", "caught_rego", "caught_schema_only", "false_positive_python", "false_positive_rego", "agree"]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    pct = lambda a, n: f"{100 * a / n:.1f}%" if n else "-"
    labels = {op: (label, expected) for op, label, expected, _ in OPERATORS}
    lines = [
        "# Kết quả thí nghiệm tiêm lỗi",
        "",
        f"Sinh bởi `tools/fault_injection.py --per-operator {args.per_operator} --seed {args.seed}` trên dữ liệu "
        f"{', '.join(n.upper() for n in programs)} ({len(cat['courses'])} môn). Tổng **{len(mutants)}** bản đột biến.",
        "",
        "## Lỗi được tiêm",
        "",
        "Bắt được = có ít nhất một lỗi đúng luật mong đợi. *Chỉ JSON Schema*: nếu pipeline chỉ kiểm tra cấu trúc. "
        "*Số loại lỗi TB*: trung bình mỗi bản bị báo mấy loại lỗi (lớn hơn 1 khi lỗi kéo theo hệ quả, ví dụ bỏ môn thì tổng tín chỉ cũng sai).",
        "",
        "| Toán tử | Luật mong đợi | Số bản | Rego bắt được | Python bắt được | Chỉ JSON Schema | Số loại lỗi TB |",
        "|---|---|---|---|---|---|---|",
    ]
    tot = defaultdict(int)
    for op, (label, expected) in labels.items():
        st = stats.get(op)
        if not st or not expected:
            continue
        lines.append(f"| {label} | `{', '.join(sorted(expected))}` | {st['n']} | {pct(st['caught_rego'], st['n'])} | "
                     f"{pct(st['caught_python'], st['n'])} | {pct(st['caught_schema_only'], st['n'])} | {st['rules_rego'] / st['n']:.1f} |")
        for k in ("n", "caught_rego", "caught_python", "caught_schema_only", "rules_rego"):
            tot[k] += st[k]
    lines.append(f"| **Tổng** | | **{tot['n']}** | **{pct(tot['caught_rego'], tot['n'])}** | "
                 f"**{pct(tot['caught_python'], tot['n'])}** | **{pct(tot['caught_schema_only'], tot['n'])}** | **{tot['rules_rego'] / tot['n']:.1f}** |")
    lines += ["", "## Thay đổi hợp lệ (đo báo nhầm)", "", "| Thay đổi | Số bản | Rego báo nhầm | Python báo nhầm |", "|---|---|---|---|"]
    vt = defaultdict(int)
    for op, (label, expected) in labels.items():
        st = stats.get(op)
        if not st or expected:
            continue
        lines.append(f"| {label} | {st['n']} | {pct(st['false_positive_rego'], st['n'])} | {pct(st['false_positive_python'], st['n'])} |")
        for k in ("n", "false_positive_rego", "false_positive_python"):
            vt[k] += st[k]
    lines.append(f"| **Tổng** | **{vt['n']}** | **{pct(vt['false_positive_rego'], vt['n'])}** | **{pct(vt['false_positive_python'], vt['n'])}** |")
    agree = sum(r["agree"] for r in rows)
    lines += [
        "",
        "## Kiểm thử khác biệt Python ↔ Rego",
        "",
        f"Trên {len(rows)} bản đột biến, hai bản luật cho cùng tập lỗi (mức, luật, nội dung) ở **{agree}/{len(rows)}** bản "
        f"({pct(agree, len(rows))}). Riêng luật vòng lặp chỉ so tên luật vì hai bản in đường đi vòng lặp khác nhau.",
        "",
        "## Thời gian",
        "",
        f"- Python: {1000 * t_py / len(mutants):.2f} ms mỗi bản ({t_py:.2f} s tổng).",
        f"- Rego qua OPA CLI (gộp một lần gọi, gồm cả JSON Schema): {1000 * t_rego / len(mutants):.2f} ms mỗi bản ({t_rego:.2f} s tổng).",
        "",
        "Chi tiết từng bản đột biến: `results.csv`.",
    ]
    (out / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
