#!/usr/bin/env python3
"""Gộp nhiều lượt thử tải của tests/load/repeat.sh: trung vị và khoảng nhỏ nhất - lớn nhất cho mỗi cấu hình và ca.

    python tests/load/summarize.py <thư mục> --out experiments/lap-lai.json --summary bang.md

Thư mục vào: <lượt>/<cấu hình>/<ca>.json. File --out giữ số liệu của TỪNG lượt (bỏ phần lấy mẫu theo giây) để ai cũng
tính lại được. Với 3 lượt, khoảng nhỏ nhất - lớn nhất là toàn bộ dữ liệu, không phải khoảng tin cậy.
Mã thoát: 0 ổn, 1 có lượt mất tin, sai số tin hoặc chưa gửi xong (tin trùng chỉ được ghi lại: cam kết của hệ thống là
"ít nhất một lần"), 2 không có dữ liệu.
"""
import argparse
import json
import statistics
import sys
from pathlib import Path

CONFIGS = ("truoc", "mac-dinh", "thich-nghi")
CASES = {"1w": "1 worker mỗi kênh", "3w": "3 worker mỗi kênh cá nhân", "smtp": "Máy chủ email lỗi 5 phút",
         "kill": "Kill worker email", "redis": "Khởi động lại Redis", "limit": "Nền tảng hạ giới hạn còn 1/2",
         "flaky": "Email lỗi xen kẽ 50% trong 5 phút"}
# khóa → (tên cột, số chữ số thập phân)
METRICS = {"limited": ("Số lần 429", 0), "wasted": ("Lần thử bị phí", 0), "wasted_email": ("Phí ở email", 0),
           "last": ("Tới tin cuối (s)", 1), "last_email": ("Tới email cuối (s)", 1),
           "p95_direct": ("p95 email trực tiếp (s)", 1), "p95_follow": ("p95 email theo dõi ngành (s)", 1),
           "dead": ("Dead", 0), "lost": ("Mất", 0), "dup": ("Trùng", 0)}


def extract(res):
    """Các số dùng để so sánh, lấy từ một file kết quả của fanout.py."""
    m = res["metrics"]
    email = next(r for r in m["by_channel"] if r["channel"] == "email")
    kinds = {k["kind"]: float(k["p95"]) for k in m["by_kind"] if k["p95"] is not None}
    checks = [*m["chat"].values(), m["email"]]
    return {"limited": sum(m["rate_limited_429"].values()), "wasted": int(m["total"]["wasted_attempts"]),
            "wasted_email": int(email["attempts"]) - int(email["sent"]),
            "last": float(m["total"]["last_after_s"]), "last_email": float(email["last_after_s"]),
            "p95_direct": kinds.get("sinh viên"), "p95_follow": kinds.get("theo dõi"),
            "dead": int(m["total"]["dead"]), "lost": sum(c["lost"] for c in checks),
            "dup": sum(c["duplicates"] for c in checks), "post_max": max(e["seconds"] for e in res["events"]),
            "messages": int(m["total"]["messages"]), "counts_match": res["counts_match"], "finished": res["finished"]}


def num(x, digits):
    text = f"{x:,.{digits}f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")   # kiểu viết số tiếng Việt


def cell(values, digits):
    values = [v for v in values if v is not None]
    if not values:
        return ""
    lo, hi, mid = min(values), max(values), statistics.median(values)
    if num(lo, digits) == num(hi, digits):
        return num(mid, digits)
    return f"{num(mid, digits)} ({num(lo, digits)} - {num(hi, digits)})"


def load(root):
    runs = []
    for path in sorted(Path(root).glob("*/*/*.json")):
        config, rep, case = path.parent.name, path.parent.parent.name, path.stem
        res = json.loads(path.read_text(encoding="utf-8"))
        run = {"run": rep, "config": config, "case": case}
        if case == "k6":
            m = res["metrics"]
            run["values"] = {"k6_p95_ms": m["http_req_duration"]["p(95)"], "k6_failed": m["http_req_failed"]["value"],
                             "k6_requests": m["http_reqs"]["count"]}
        else:
            run.update(date=res["date"], commit=res["commit"], recipients=res["recipients"], faults=res["faults"],
                       values=extract(res),
                       detail={k: res["metrics"][k] for k in ("by_channel", "by_kind", "rate_limited_429", "chat", "email")})
        runs.append(run)
    return runs


def table(runs):
    out = []
    for case, title in CASES.items():
        rows = []
        for config in CONFIGS:
            vals = [r["values"] for r in runs if r["case"] == case and r["config"] == config]
            if vals:
                rows.append(f"| `{config}` | {len(vals)} | " +
                            " | ".join(cell([v[k] for v in vals], d) for k, (_, d) in METRICS.items()) + " |")
        if rows:
            out += [f"**{title}** (`{case}`)", "",
                    "| Cấu hình | Lượt | " + " | ".join(n for n, _ in METRICS.values()) + " |",
                    "|---|---|" + "---|" * len(METRICS), *rows, ""]
    k6 = [r for r in runs if r["case"] == "k6"]
    if k6:
        out += ["**k6: link trong tin**", "", "| Cấu hình | Lượt | p95 (ms) | Lỗi (%) |", "|---|---|---|---|"]
        for config in CONFIGS:
            vals = [r["values"] for r in k6 if r["config"] == config]
            if vals:
                out.append(f"| `{config}` | {len(vals)} | {cell([v['k6_p95_ms'] for v in vals], 1)} | "
                           f"{cell([v['k6_failed'] * 100 for v in vals], 2)} |")
    return "\n".join(out).rstrip() + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out")
    ap.add_argument("--summary", help="ghi thêm bảng markdown vào cuối file này")
    args = ap.parse_args()
    runs = load(args.root)
    if not runs:
        print(f"không có kết quả nào trong {args.root}")
        sys.exit(2)
    md = table(runs)
    print(md)
    if args.out:
        Path(args.out).write_text(json.dumps(runs, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(md)
    bad = [r for r in runs if r["case"] != "k6" and
           (r["values"]["lost"] or not r["values"]["counts_match"] or not r["values"]["finished"])]
    for r in bad:
        print(f"CẢNH BÁO {r['run']}/{r['config']}/{r['case']}: {r['values']}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
