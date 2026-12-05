"""Đặc tả CircuitBreaker (app/breaker.py), hàm tự code số 3 của SON. Chưa có file thì cả file test này được bỏ qua.

Giao diện cần có:
    CircuitBreaker(failure_threshold, reset_timeout, clock=time.monotonic)
    .allow() -> bool         được gọi kênh/đích không
    .record_success()        lần gọi vừa rồi thành công
    .record_failure()        lần gọi vừa rồi lỗi tạm thời
    .state                   "closed" | "open" | "half_open"

Ba trạng thái:
    closed     cho gọi; đếm số lần lỗi LIÊN TIẾP, thành công thì về 0; đủ failure_threshold thì sang open
    open       không cho gọi; hết reset_timeout giây (tính từ lúc mở) thì sang half_open
    half_open  cho đúng MỘT lần gọi thử; thành công thì về closed, lỗi thì về open và tính lại reset_timeout

clock là hàm trả về giây (mặc định time.monotonic, không dùng time.time vì đồng hồ hệ thống có thể bị chỉnh lùi);
test truyền đồng hồ giả để không phải chờ thật. Tham khảo: Martin Fowler "CircuitBreaker" (2014), Azure Architecture
Center "Circuit Breaker pattern", Nygard "Release It!" ch. 5.

Chạy riêng: pytest -q tests/test_breaker.py
"""
import pytest

breaker = pytest.importorskip("app.breaker", reason="SON chưa thêm app/breaker.py")
CircuitBreaker = breaker.CircuitBreaker


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cb(clock):
    return CircuitBreaker(failure_threshold=3, reset_timeout=10, clock=clock)


def fail(cb, n):
    for _ in range(n):
        assert cb.allow()
        cb.record_failure()


def test_starts_closed_and_allows(cb):
    assert cb.state == "closed"
    assert cb.allow()


def test_stays_closed_below_threshold(cb):
    fail(cb, 2)
    assert cb.state == "closed" and cb.allow()


def test_success_resets_consecutive_failures(cb):
    fail(cb, 2)
    cb.record_success()
    fail(cb, 2)
    assert cb.state == "closed"                     # 2 + 2 lỗi nhưng không liên tiếp đủ 3


def test_opens_at_threshold(cb):
    fail(cb, 3)
    assert cb.state == "open"
    assert not cb.allow()


def test_stays_open_until_reset_timeout(cb, clock):
    fail(cb, 3)
    clock.advance(9.9)
    assert not cb.allow() and cb.state == "open"


def test_half_open_allows_exactly_one_probe(cb, clock):
    fail(cb, 3)
    clock.advance(10)
    assert cb.allow()
    assert cb.state == "half_open"
    assert not cb.allow()                           # lần gọi thử chưa có kết quả: không cho gọi thêm


def test_probe_success_closes(cb, clock):
    fail(cb, 3)
    clock.advance(10)
    assert cb.allow()
    cb.record_success()
    assert cb.state == "closed"
    assert cb.allow() and cb.allow()


def test_probe_failure_reopens_and_restarts_timer(cb, clock):
    fail(cb, 3)
    clock.advance(10)
    assert cb.allow()
    cb.record_failure()
    assert cb.state == "open"
    clock.advance(9)
    assert not cb.allow()                           # tính lại từ lúc lần thử lỗi, không từ lần mở đầu tiên
    clock.advance(1)
    assert cb.allow() and cb.state == "half_open"


def test_after_closing_needs_full_threshold_again(cb, clock):
    fail(cb, 3)
    clock.advance(10)
    cb.allow()
    cb.record_success()
    fail(cb, 2)
    assert cb.state == "closed"


def test_threshold_one(clock):
    cb = CircuitBreaker(failure_threshold=1, reset_timeout=5, clock=clock)
    fail(cb, 1)
    assert cb.state == "open"


def test_default_clock_is_monotonic():
    cb = CircuitBreaker(failure_threshold=2, reset_timeout=30)   # dùng được không cần truyền clock
    assert cb.allow() and cb.state == "closed"


def test_used_by_worker_and_sync():
    from dataclasses import replace

    from test_unit import CFG

    from app import guards, sync
    cfg = replace(CFG, breaker_threshold=4, breaker_reset=12)
    assert isinstance(guards.make_breaker(cfg), CircuitBreaker)
    assert isinstance(sync.make_breaker(cfg), CircuitBreaker)
    assert isinstance(guards.Guards(cfg).breaker("cntt", "email"), CircuitBreaker)
