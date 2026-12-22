"""Đặc tả phần B (app/adaptive.py, SON viết). Phần nào chưa có code (NotImplementedError) thì test của nó được bỏ qua,
nên CI vẫn xanh trong lúc SON viết dần. Công thức: tài liệu "Thuật toán...", mục "Công thức cho B".

Chạy:  pytest -q -rs tests/test_adaptive.py
Test so thứ tự SQL của relay với effective_priority cần Postgres (E2E_DATABASE_URL, stack compose đang chạy);
không có thì bỏ qua.
"""
import os
import re
from dataclasses import replace

import pytest

from app import adaptive, relay
from app.breaker import CircuitBreaker
from app.config import Config


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def spec(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except NotImplementedError as e:
        pytest.skip(str(e))


# ---------------------------------------------------------------- 1. AIMD

@pytest.fixture
def clock():
    return Clock()


def aimd(clock, **over):
    kw = {"start": 10, "r_min": 1, "r_max": 20, "alpha": 1, "beta": 0.5, "interval": 1, "clock": clock, **over}
    return spec(adaptive.AdaptiveRate, **kw)


def test_aimd_rejects_bad_parameters(clock):
    for bad in ({"beta": 1}, {"beta": 0}, {"alpha": 0}, {"interval": 0}, {"start": 30}, {"r_min": 0}):
        with pytest.raises(ValueError):
            aimd(clock, **bad)


def test_aimd_starts_at_start(clock):
    assert aimd(clock).rate == 10


def test_aimd_additive_increase(clock):
    a = aimd(clock)
    a.record(False)
    clock.advance(1)
    assert a.rate == 11


def test_aimd_multiplicative_decrease_wins_over_successes(clock):
    a = aimd(clock)
    for t in (False, False, True, False):
        a.record(t)
    clock.advance(1)
    assert a.rate == 5


def test_aimd_no_change_inside_interval(clock):
    a = aimd(clock)
    a.record(True)
    clock.advance(0.5)
    assert a.rate == 10


def test_aimd_empty_interval_keeps_rate(clock):
    a = aimd(clock)
    clock.advance(1)
    assert a.rate == 10


def test_aimd_one_update_even_after_many_intervals(clock):
    a = aimd(clock)
    a.record(False)
    clock.advance(10)
    assert a.rate == 11


def test_aimd_clamps(clock):
    a = aimd(clock, start=1.5)
    a.record(True)
    clock.advance(1)
    assert a.rate == 1                       # max(r_min, 0.75)
    b = aimd(clock, start=20)
    b.record(False)
    clock.advance(1)
    assert b.rate == 20                      # min(r_max, 21)


def test_aimd_result_after_close_goes_to_new_window(clock):
    a = aimd(clock)
    a.record(False)
    clock.advance(1)
    a.record(True)                           # đóng khoảng cũ (+1 = 11), rồi 429 vào khoảng mới
    assert a.rate == 11
    clock.advance(1)
    assert a.rate == 5.5


def test_aimd_sawtooth_converges_below_limit(clock):
    """Giới hạn thật 15/giây, không biết trước: rate dao động quanh và dưới 15, trung bình ~ (1 + beta) / 2 * 15."""
    a, seen = aimd(clock, start=1, r_max=100), []
    for _ in range(300):
        a.record(a.rate > 15)
        clock.advance(1)
        seen.append(a.rate)
    tail = seen[100:]
    assert max(tail) <= 17 and min(tail) >= 7
    assert 9 <= sum(tail) / len(tail) <= 14


# ---------------------------------------------------------------- 2. WindowBreaker

def wb(clock, **over):
    kw = {"window": 10, "min_calls": 6, "threshold": 0.5, "reset_timeout": 30, "clock": clock, **over}
    return spec(adaptive.WindowBreaker, **kw)


def calls(b, pattern):
    for ok in pattern:
        assert b.allow()
        (b.record_success if ok else b.record_failure)()


def test_window_rejects_bad_parameters(clock):
    for bad in ({"min_calls": 0}, {"min_calls": 11}, {"threshold": 0}, {"threshold": 1.5}, {"reset_timeout": 0}):
        with pytest.raises(ValueError):
            wb(clock, **bad)


def test_window_needs_min_calls(clock):
    b = wb(clock)
    calls(b, [False] * 5)
    assert b.state == "closed"
    calls(b, [False])
    assert b.state == "open" and not b.allow()


def test_window_opens_on_alternating_failures_where_consecutive_does_not(clock):
    pattern = [True, False] * 10
    b = wb(clock)
    for ok in pattern:
        if not b.allow():
            break
        (b.record_success if ok else b.record_failure)()
    old = CircuitBreaker(failure_threshold=5, reset_timeout=30, clock=clock)
    for ok in pattern:
        (old.record_success if ok else old.record_failure)()
    assert b.state == "open" and old.state == "closed"


def test_window_slides(clock):
    b = wb(clock, min_calls=10)
    calls(b, [False] * 4 + [True] * 6)       # 4/10 lỗi: dưới ngưỡng
    calls(b, [True] * 4)                     # 4 lỗi cũ rơi khỏi cửa sổ
    calls(b, [False] * 4)                    # cửa sổ giờ 4/10 lỗi
    assert b.state == "closed"


def test_window_half_open_single_probe_then_close(clock):
    b = wb(clock)
    calls(b, [False] * 6)
    clock.advance(30)
    assert b.state == "half_open"
    assert b.allow() and not b.allow()
    b.record_success()
    assert b.state == "closed"
    calls(b, [False] * 5)                    # cửa sổ đã xóa: 5 lỗi chưa đủ min_calls
    assert b.state == "closed"


def test_window_probe_failure_reopens(clock):
    b = wb(clock)
    calls(b, [False] * 6)
    clock.advance(30)
    assert b.allow()
    b.record_failure()
    assert b.state == "open"
    clock.advance(29)
    assert b.state == "open"
    clock.advance(1)
    assert b.state == "half_open"


# ---------------------------------------------------------------- 3. aging

@pytest.mark.parametrize(("p", "waited", "tau", "want"), [
    (3, 0, 60, 3), (3, 59, 60, 3), (3, 60, 60, 2), (3, 179, 60, 1), (3, 180, 60, 0), (3, 10_000, 60, 0),
    (0, 500, 60, 0), (2, 1, 0.5, 0)])
def test_effective_priority(p, waited, tau, want):
    assert spec(adaptive.effective_priority, p, waited, tau) == want


def test_relay_sql_orders_like_effective_priority():
    """Câu SQL của relay (PICK_AGED) phải xếp giống effective_priority. Cần Postgres."""
    spec(adaptive.effective_priority, 1, 0, 1)
    psycopg = pytest.importorskip("psycopg")
    url = os.environ.get("E2E_DATABASE_URL", "postgresql://delivery:delivery@localhost:5432/delivery")
    try:
        conn = psycopg.connect(url, connect_timeout=2)
    except psycopg.OperationalError:
        pytest.skip("không có Postgres")
    expr = re.search(r"ORDER BY (GREATEST\(.*?\)\)), id", relay.PICK_AGED).group(1)
    rows = [(1, 0, 0), (2, 3, 400), (3, 3, 100), (4, 1, 30), (5, 2, 250), (6, 0, 900), (7, 3, 61)]   # id, p, giây đã chờ
    values = ", ".join(f"({i}, {p}, now() - make_interval(secs => {w}))" for i, p, w in rows)
    tau = 60
    with conn:
        got = [r[0] for r in conn.execute(
            f"SELECT id FROM (VALUES {values}) AS t(id, priority, created_at) "
            f"ORDER BY {expr.replace('%s', str(tau))}, id").fetchall()]
    want = [i for i, _, _ in sorted(rows, key=lambda r: (adaptive.effective_priority(r[1], r[2], tau), r[0]))]
    assert got == want


# ---------------------------------------------------------------- 4. full jitter

def test_full_jitter_bounds():
    hi = lambda a, b: b
    lo = lambda a, b: a
    assert spec(adaptive.full_jitter, 2, 600, 1, hi) == 4
    assert spec(adaptive.full_jitter, 2, 600, 3, hi) == 16
    assert spec(adaptive.full_jitter, 2, 600, 20, hi) == 600
    assert spec(adaptive.full_jitter, 2, 600, 5, lo) == 0


# ---------------------------------------------------------------- công tắc (đã viết sẵn, luôn chạy)

def implemented(make):
    try:
        make()
    except NotImplementedError:
        return False
    return True


def test_default_config_runs_as_before():
    adaptive.check_config(Config())


def test_invalid_switch_value_stops():
    with pytest.raises(SystemExit):
        adaptive.check_config(replace(Config(), rate_mode="nhanh"))


@pytest.mark.parametrize(("over", "make"), [
    ({"rate_mode": "aimd"}, lambda: adaptive.AdaptiveRate(1, 1, 2, 1, 0.5, 1)),
    ({"breaker_mode": "window"}, lambda: adaptive.WindowBreaker(10, 5, 0.5, 1)),
    ({"relay_aging": 60}, lambda: adaptive.effective_priority(1, 0, 1)),
    ({"backoff_jitter": "full"}, lambda: adaptive.full_jitter(1, 2, 1, lambda a, b: a)),
])
def test_switch_on_without_code_stops(over, make):
    cfg = replace(Config(), **over)
    if implemented(make):
        adaptive.check_config(cfg)
    else:
        with pytest.raises(SystemExit):
            adaptive.check_config(cfg)
