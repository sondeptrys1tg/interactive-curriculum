"""Đặc tả phần S: WindowCounter (app/ratelimit.py, SON viết allow). Chưa có code thì test được bỏ qua.

    ước = c_trước · (W − e) / W + c_nay,   nhận ⇔ ước < limit

Chạy:  pytest -q -rs tests/test_ratelimit_counter.py
"""
import threading

import pytest

from app import ratelimit
from app.ratelimit import RateLimiter, WindowCounter

W = 60.0


class Clock:
    def __init__(self, t=100 * W):        # đầu cửa sổ i = 100
        self.t = t

    def __call__(self):
        return self.t


def spec(lim, key, limit):
    try:
        return lim.allow(key, limit)
    except NotImplementedError as e:
        pytest.skip(str(e))


def run(lim, key, limit, n):
    return sum(spec(lim, key, limit)[0] for _ in range(n))


@pytest.fixture
def clock():
    return Clock()


def test_fresh_key_allows_limit_then_denies(clock):
    lim = WindowCounter(W, clock)
    assert run(lim, "a", 10, 10) == 10
    ok, wait = spec(lim, "a", 10)
    assert not ok and 1 <= wait <= 60 and isinstance(wait, int)
    assert lim.state["a"][2] == 10                     # lần bị từ chối không được cộng


def test_previous_window_weighted(clock):
    lim = WindowCounter(W, clock)
    run(lim, "a", 10, 10)                              # c_nay = 10 ở cửa sổ 100
    clock.t = 101 * W                                  # e = 0: ước = 10 → từ chối
    assert not spec(lim, "a", 10)[0]
    clock.t = 101 * W + 30                             # e = 30: ước = 10·½ = 5 → nhận thêm đúng 5
    assert run(lim, "a", 10, 10) == 5


def test_end_of_window_almost_forgets_previous(clock):
    lim = WindowCounter(W, clock)
    run(lim, "a", 10, 10)
    clock.t = 101 * W + 59.4                           # ước = 10·0,6/60 + k = 0,1 + k < 10 ⇔ k ≤ 9
    assert run(lim, "a", 10, 20) == 10


def test_silence_two_windows_resets(clock):
    lim = WindowCounter(W, clock)
    run(lim, "a", 10, 10)
    clock.t = 102 * W + 1                              # cửa sổ 101 không có gì: c_trước = 0
    assert run(lim, "a", 10, 20) == 10


def test_constant_memory_per_key(clock):
    lim = WindowCounter(W, clock)
    for k in range(1000):
        clock.t = 100 * W + k * 0.05
        spec(lim, "a", 10_000)
    assert len(lim.state["a"]) == 3


def test_keys_independent(clock):
    lim = WindowCounter(W, clock)
    assert run(lim, "a", 2, 3) == 2
    assert run(lim, "b", 2, 3) == 2


def test_sweep_removes_idle_keys(clock):
    lim = WindowCounter(W, clock, sweep_every=1)
    spec(lim, "cu", 5)
    clock.t = 103 * W
    spec(lim, "moi", 5)
    assert "cu" not in lim.state and "moi" in lim.state


def test_thread_safe(clock):
    lim = WindowCounter(W, clock)
    spec(lim, "warm", 1)
    allowed = []

    def worker():
        allowed.append(sum(lim.allow("a", 500)[0] for _ in range(100)))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 500


def test_same_interface_as_log(clock):
    """Cùng chuỗi lời gọi trong một cửa sổ: hai cách cho kết quả giống hệt (khác nhau chỉ khi qua ranh giới cửa sổ)."""
    log, cnt = RateLimiter(W, clock), WindowCounter(W, clock)
    seq = [log.allow("a", 7)[0] for _ in range(10)]
    assert [spec(cnt, "a", 7)[0] for _ in range(10)] == seq


# ---------------------------------------------------------------- phần nối

def test_make_and_check_config():
    assert isinstance(ratelimit.make("log"), RateLimiter)
    assert isinstance(ratelimit.make("counter", window=900), WindowCounter)
    with pytest.raises(SystemExit):
        ratelimit.make("leaky")
    ratelimit.check_config("log")
    try:
        WindowCounter().allow("x", 1)
    except NotImplementedError:
        with pytest.raises(SystemExit, match="PORTAL_RATELIMIT_MODE=counter"):
            ratelimit.check_config("counter")
    else:
        ratelimit.check_config("counter")

