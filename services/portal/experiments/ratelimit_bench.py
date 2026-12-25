#!/usr/bin/env python3
"""Đo phần S: bộ đếm cửa sổ trượt (WindowCounter, SON viết) so với log mốc thời gian (RateLimiter, hiện tại).
Chạy từ services/portal/:

    python experiments/ratelimit_bench.py [--out ket-qua.md]

1. Bộ nhớ: 10.000 khóa (IP), mỗi khóa đã gọi `limit` lần trong cửa sổ. Đo bằng tracemalloc.
2. Độ chính xác: với mỗi kiểu tải, số lời gọi được NHẬN trong cửa sổ 60 giây bất kỳ, lớn nhất (đúng ra phải ≤ limit).
   - đều: 2·limit lời gọi mỗi phút, rải đều trong 10 phút
   - dồn ở ranh giới: limit lời gọi trong 1 giây cuối cửa sổ, rồi limit lời gọi ngay đầu cửa sổ sau
   - ngẫu nhiên: lời gọi đến theo phân phối Poisson, trung bình 1,5·limit mỗi phút, 10 phút
   Log mốc thời gian chính xác tuyệt đối (luôn ≤ limit). Bộ đếm đổi chút chính xác lấy bộ nhớ O(1).
Chưa có code thì cột "counter" ghi "chưa có code".
"""
import argparse
import bisect
import random
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ratelimit import RateLimiter, WindowCounter

W, LIMIT, KEYS = 60.0, 120, 10_000
NA = "chưa có code"


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def implemented():
    try:
        WindowCounter().allow("x", 1)
        return True
    except NotImplementedError:
        return False


def memory(cls):
    clock = Clock()
    tracemalloc.start()
    lim = cls(W, clock, sweep_every=10**9)
    for k in range(KEYS):
        for j in range(LIMIT):
            clock.t = 6000 + j * (W / LIMIT)
            lim.allow(f"ip:{k}", LIMIT)
    size, _ = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return size


def traffic(kind, seed=20261225):
    rnd = random.Random(seed)
    base = 100 * W
    if kind == "đều":
        n = 2 * LIMIT * 10
        return [base + i * (10 * W / n) for i in range(n)]
    if kind == "dồn ở ranh giới":
        return [base + W - 1 + i / LIMIT for i in range(LIMIT)] + [base + W + i / LIMIT for i in range(LIMIT)]
    out, t = [], base
    while t < base + 10 * W:
        t += rnd.expovariate(1.5 * LIMIT / W)
        out.append(t)
    return out


def max_in_window(accepted):
    best = 0
    for i, t in enumerate(accepted):
        best = max(best, bisect.bisect_left(accepted, t + W) - i)
    return best


def accuracy(cls, kind):
    clock = Clock()
    lim, acc = cls(W, clock), []
    for t in traffic(kind):
        clock.t = t
        if lim.allow("ip:1", LIMIT)[0]:
            acc.append(t)
    return max_in_window(acc), len(acc)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out")
    args = ap.parse_args()
    have = implemented()
    rows = [f"### Bộ nhớ ({KEYS:,} khóa, mỗi khóa {LIMIT} lời gọi trong cửa sổ)", "",
            "| | log (hiện tại) | counter (sau) |", "|---|---|---|"]
    m_log = memory(RateLimiter)
    m_cnt = memory(WindowCounter) if have else None
    rows.append(f"| Tổng | {m_log / 1e6:.1f} MB | {f'{m_cnt / 1e6:.1f} MB' if have else NA} |")
    rows.append(f"| Mỗi khóa | {m_log / KEYS:.0f} byte | {f'{m_cnt / KEYS:.0f} byte' if have else NA} |")
    rows += ["", f"### Nhiều nhất trong 60 giây bất kỳ (limit = {LIMIT}), và tổng số được nhận", "",
             "| Kiểu tải | log (hiện tại) | counter (sau) |", "|---|---|---|"]
    for kind in ("đều", "dồn ở ranh giới", "ngẫu nhiên"):
        a, n = accuracy(RateLimiter, kind)
        if have:
            b, m = accuracy(WindowCounter, kind)
            after = f"{b} ({b / LIMIT - 1:+.0%}), nhận {m}"
        else:
            after = NA
        rows.append(f"| {kind} | {a}, nhận {n} | {after} |")
    md = "\n".join(rows)
    print(md)
    if args.out:
        Path(args.out).write_text(md + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
