#!/usr/bin/env python3
"""Đo phần A: chọn người nhận theo bao đóng bắc cầu (cách cũ) so với lan có điều kiện + tiến độ (tools/propagation.py).

Hai bước:
    python experiments/recipient-precision/evaluate.py template   # tạo labels.yaml: các tag đã phát hành
                                                                  # + 30 lần dời một môn (giả lập), seed cố định
    (SON mở labels.yaml, đánh dấu môn nào THẬT SỰ bị ảnh hưởng ở từng lần đổi: truly_affected)
    python experiments/recipient-precision/evaluate.py run --out results.md

Chạy từ thư mục curriculum/. Cần git có đủ tag (git fetch --tags).

Sự thật (AIS) được gán ở mức MÔN, không ở mức sinh viên: với mỗi cặp phiên bản, SON ghi danh sách môn thật sự bị ảnh
hưởng (ngoài các môn bị đổi). Sinh viên s "thật sự bị ảnh hưởng" nếu còn môn chưa học (kỳ >= kỳ hiện tại của s) thuộc
môn bị đổi hoặc truly_affected. Sinh viên là giả lập: mỗi ngành, mỗi kỳ hiện tại 1..9 có STUDENTS_PER_TERM người, kế
hoạch là lộ trình chuẩn của bản mới (giống khi app của sinh viên chưa có dữ liệu thật).

Chỉ số (tài liệu "Thuật toán...", mục 4 phần A):
    precision = |Ŝ ∩ S*| / |Ŝ|,  recall = |Ŝ ∩ S*| / |S*|,  F2 = 5PR / (4P + R),  tiết kiệm = 1 - số tin / gửi hết
"""
import argparse
import copy
import itertools
import json
import random
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent.parent / "tools"
sys.path.insert(0, str(TOOLS))

import diff as difftool
import impact
import propagation

LABELS = HERE / "labels.yaml"
STUDENTS_PER_TERM = 10
SYNTHETIC, SEED = 30, 20261222
TERMS = range(1, 10)


def tags_by_program():
    out = impact.subprocess.run(["git", "tag", "--list", "*-*.*"], capture_output=True, encoding="utf-8").stdout.split()
    progs = {}
    for t in out:
        prog = t.split("-", 1)[0]
        progs.setdefault(prog, []).append(t)
    key = lambda t: [int(x) for x in t.split("-", 1)[1].split(".")]
    return {p: sorted(ts, key=key) for p, ts in progs.items()}


def move_course(prog, course, to_term):
    """Bản sao của prog với `course` dời sang kỳ `to_term` (lần đổi giả lập)."""
    out = copy.deepcopy(prog)
    for t in out["terms"]:
        t["courses"] = [c for c in t["courses"] if c != course]
    next(t for t in out["terms"] if t["term"] == to_term)["courses"].append(course)
    return out


def load_pair(item):
    """(bản cũ, bản mới, danh mục cũ, danh mục mới) của một mục trong labels.yaml: cặp tag thật hoặc lần dời giả lập."""
    path = Path("data") / "programs" / f"{item['program']}.yaml"
    cat_path = Path("data") / "catalog.yaml"
    old, cat_old = impact.git_yaml(item["base"], path), impact.git_yaml(item["base"], cat_path)
    if "move" in item:
        return old, move_course(old, item["move"]["course"], item["move"]["to_term"]), cat_old, cat_old
    return old, impact.git_yaml(item["head"], path), cat_old, impact.git_yaml(item["head"], cat_path)


def label(item):
    if "move" in item:
        m = item["move"]
        return f"{item['base']}: dời {m['course']} sang kỳ {m['to_term']}"
    return f"{item['base']} → {item['head']}"


def graph(old, new, cat_old, cat_new):
    c_old, c_new = impact.course_index(cat_old), impact.course_index(cat_new)
    changes = difftool.diff(old, new, cat_old, cat_new)
    changed = set(difftool.affected_courses(changes))
    adj = propagation.adjacency(propagation.typed_edges(old, c_old), propagation.typed_edges(new, c_new))
    return changed, adj, propagation.term_index(old), propagation.term_index(new)


def candidates(item):
    old, new, cat_old, cat_new = load_pair(item)
    if not (old and new):
        return None
    changed, adj, _, _ = graph(old, new, cat_old, cat_new)
    if not changed:
        return None
    return {**item, "changed": sorted(changed), "closure_candidates": sorted(propagation.bfs_closure(changed, adj)),
            "truly_affected": None}


def template(_args):
    pairs, latest = [], {}
    for prog, tags in sorted(tags_by_program().items()):
        latest[prog] = tags[-1]
        for base, head in itertools.pairwise(tags):
            if c := candidates({"program": prog, "base": base, "head": head}):
                pairs.append(c)
    rnd = random.Random(SEED)
    moves = []
    for prog, tag in sorted(latest.items()):
        old = impact.git_yaml(tag, Path("data") / "programs" / f"{prog}.yaml")
        terms = [t["term"] for t in old["terms"]]
        for t in old["terms"]:
            for c in t["courses"]:
                if isinstance(c, str):
                    for to in (t["term"] - 1, t["term"] + 1):
                        if to in terms:
                            moves.append({"program": prog, "base": tag, "move": {"course": c, "to_term": to}})
    for item in rnd.sample(moves, min(SYNTHETIC, len(moves))):
        if c := candidates(item):
            pairs.append(c)
    header = ("# Nhãn tay cho phần A. Mỗi mục là một lần đổi môn: phát hành thật (base → head) hoặc dời một môn (move).\n"
              "# changed: môn bị đổi (diff). closure_candidates: môn cách cũ coi là bị kéo theo (bao đóng bắc cầu).\n"
              "# SON điền truly_affected: danh sách môn (trong closure_candidates hoặc ngoài) THẬT SỰ bị ảnh hưởng,\n"
              "# ví dụ [IT017IU]; [] nếu không môn nào. Để null thì cặp đó bị bỏ qua khi đo.\n")
    LABELS.write_text(header + yaml.safe_dump({"pairs": pairs}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"Đã ghi {LABELS} ({len(pairs)} lần đổi: phát hành thật và dời môn giả lập).")


def students(k_new):
    plan = sorted(k_new)
    return [{"id": f"t{t}-{i}", "plan": plan, "current_term": t} for t in TERMS for i in range(STUDENTS_PER_TERM)]


def scores(pred, truth):
    tp = len(pred & truth)
    p = tp / len(pred) if pred else 1.0
    r = tp / len(truth) if truth else 1.0
    f2 = 5 * p * r / (4 * p + r) if (p + r) else 0.0
    return p, r, f2


def evaluate_pair(item):
    old, new, cat_old, cat_new = load_pair(item)
    changed, adj, k_old, k_new = graph(old, new, cat_old, cat_new)
    truth_courses = changed | set(item["truly_affected"])
    people = students(k_new)

    def truly(s):
        left = {c for c in s["plan"] if k_new.get(c, 99) >= s["current_term"]}
        return bool(left & truth_courses)

    truth = {s["id"] for s in people if truly(s)}
    old_pulled = propagation.bfs_closure(changed, adj)
    old_pred = {s["id"] for s in people if set(s["plan"]) & (changed | old_pulled)}
    row = {"pair": label(item), "students": len(people), "truth": len(truth),
           "old": {"sent": len(old_pred), **dict(zip(("precision", "recall", "f2"), scores(old_pred, truth), strict=True))}}
    if propagation.implemented():
        pulled = propagation.propagate(changed, adj, k_old, k_new)
        new_pred = {s["id"] for s in people
                    if propagation.classify(s["plan"], s["current_term"], changed, pulled, k_new)}
        row["new"] = {"sent": len(new_pred),
                      **dict(zip(("precision", "recall", "f2"), scores(new_pred, truth), strict=True))}
    return row


def to_markdown(rows):
    lines = ["| Lần đổi | SV | Thật | Cũ: gửi / P / R / F2 | Mới: gửi / P / R / F2 |", "|---|---|---|---|---|"]
    fmt = lambda m: f"{m['sent']} / {m['precision']:.2f} / {m['recall']:.2f} / {m['f2']:.2f}" if m else "chưa có code"
    for r in rows:
        lines.append(f"| {r['pair']} | {r['students']} | {r['truth']} | {fmt(r['old'])} | {fmt(r.get('new'))} |")
    return "\n".join(lines)


def run(args):
    if not LABELS.exists():
        sys.exit("Chưa có labels.yaml: chạy `evaluate.py template` rồi điền truly_affected.")
    items = [p for p in (yaml.safe_load(LABELS.read_text(encoding="utf-8")) or {}).get("pairs", [])
             if p.get("truly_affected") is not None]
    if not items:
        sys.exit("labels.yaml chưa có cặp nào điền truly_affected.")
    rows = [evaluate_pair(p) for p in items]
    md = to_markdown(rows)
    print(md)
    if not propagation.implemented():
        print("\n(tools/propagation.py chưa có code: chỉ đo cách cũ.)")
    if args.out:
        Path(args.out).write_text(md + "\n", encoding="utf-8")
        Path(args.out).with_suffix(".json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("template")
    r = sub.add_parser("run")
    r.add_argument("--out")
    args = ap.parse_args()
    {"template": template, "run": run}[args.cmd](args)


if __name__ == "__main__":
    main()
