"""Test đơn vị phần chịu tải (12/2026), không cần Postgres/Redis: mức ưu tiên của tin, điều kiện chọn trước trong SQL,
và cách worker dùng token bucket và circuit breaker (bằng bản giả, vì hai lớp thật do SON tự viết:
tests/test_ratelimit.py và tests/test_breaker.py là đặc tả của chúng)."""
from contextlib import nullcontext
from dataclasses import replace

import pytest
from test_distribution import ACCTS, person
from test_unit import CFG, DATA, ROWS

from app import guards, messages, worker
from app.accounts import Account
from app.adaptive import WindowBreaker
from app.breaker import CircuitBreaker
from app.channels import AuthError, PermanentError, RetryLater

# ---------------------------------------------------------------- mức ưu tiên


def test_priority_by_relation():
    rows = ROWS + [person("F1", programs=["cs"], mode="all"), person("F3", courses=["IT013IU"])]
    out = messages.plan(DATA, rows, CFG, ACCTS)["messages"]
    by = {(m["recipient"], m["channel"]): m["priority"] for m in out}
    assert by[("SV001", "email")] == messages.PRIORITY_DIRECT          # môn trong kế hoạch bị đổi
    assert by[("SV002", "email")] == messages.PRIORITY_NORMAL          # bị kéo theo
    assert by[("GV001", "email")] == messages.PRIORITY_NORMAL          # giảng viên
    assert by[("F3", "email")] == messages.PRIORITY_NORMAL             # theo dõi môn bị đổi
    assert by[("F1", "email")] == messages.PRIORITY_FOLLOW             # chỉ theo dõi cả ngành
    assert by[("broadcast", "telegram")] == messages.PRIORITY_NORMAL   # kênh chung
    assert all(isinstance(m["priority"], int) for m in out)


def test_build_without_accounts_still_has_priority():
    assert {m["priority"] for m in messages.build(DATA, ROWS, CFG)} <= {0, 1, 2}


def test_candidates_cover_every_touched_course():
    data = {**DATA, "report": {**DATA["report"], "details_changes": [{"course": "IT999IU"}]}}
    where, params = messages.candidates(data)
    assert params["p"] == "cs" and params["first"] is False
    assert {"IT013IU", "IT089IU", "IT017IU", "IT999IU"} <= set(params["touched"])
    assert "active AND confirmed" in where


def test_candidates_first_release():
    _, params = messages.candidates({**DATA, "changes": None, "report": None})
    assert params["first"] is True and params["touched"] == []


# ---------------------------------------------------------------- worker + guards (bản giả)


class FakeConn:
    """Đủ cho worker.process(): trả dòng tin khi SELECT, ghi lại các câu UPDATE/INSERT."""

    def __init__(self, d):
        self.d, self.calls = d, []

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        d = self.d

        class Cur:
            rowcount = 1

            @staticmethod
            def fetchone():
                return d if sql.lstrip().startswith("SELECT") else None
        return Cur()

    def updates(self):
        return [(s, p) for s, p in self.calls if s.startswith("UPDATE deliveries")]


class FakeAccounts:
    box = None

    def __init__(self, faculty="cntt"):
        self.acct = Account("email", {"host": "x"}, faculty)

    def get(self, faculty, channel):
        return self.acct

    def forget(self, *_):
        pass


class FakeBreaker:
    def __init__(self, allow=True):
        self.allowed, self.log = allow, []
        self.state = "closed" if allow else "open"

    def allow(self):
        return self.allowed

    def record_success(self):
        self.log.append("success")

    def record_failure(self):
        self.log.append("failure")

    def release(self):
        pass


class FakeGuards:
    def __init__(self, waits=(0.0,), allow=True):
        self.waits, self.br = list(waits), FakeBreaker(allow)
        self.keys = []

    def wait(self, channel, faculty, address=None):
        self.keys.append((channel, faculty, address))
        return self.waits.pop(0) if self.waits else 0.0

    def breaker(self, faculty, channel):
        return self.br

    def report(self, channel, faculty, address=None, throttled=False):    # phần B (AIMD): ghi lại để test kiểm
        self.reports = [*getattr(self, "reports", []), throttled]


def delivery(**over):
    return {"id": 7, "status": "queued", "due": True, "attempts": 0, "channel": "email", "faculty": "cntt",
            "address": "a@example.test", "idem_key": "k", "subject": "s", "body": "b", **over}


def run(g, send, d=None):
    conn = FakeConn(d or delivery())
    out = worker.process(conn, CFG, 7, send, None, FakeAccounts(), g)
    return out, conn


def test_open_breaker_postpones_without_counting_attempt():
    sent = []
    out, conn = run(FakeGuards(allow=False), lambda *a: sent.append(a))
    assert out == "open" and not sent
    (sql, params), = conn.updates()
    assert "attempts" not in sql and "next_attempt_at" in sql          # hoãn, không tăng số lần thử
    assert CFG.breaker_reset <= params[1] <= CFG.breaker_reset * 1.5   # chờ bằng reset_timeout (+ jitter)


def test_throttled_does_not_touch_the_row():
    g, sent = FakeGuards(waits=[0.4]), []
    with pytest.raises(worker.Throttled) as e:
        run(g, lambda *a: sent.append(a))
    assert e.value.wait == 0.4 and not sent
    assert g.keys == [("email", "cntt", "a@example.test")]             # xô theo tài khoản của khoa


@pytest.mark.parametrize("exc,recorded,outcome", [
    (None, ["success"], "sent"),
    (RetryLater("SMTP 421"), ["failure"], "retry"),
    (OSError("refused"), ["failure"], "retry"),
    (PermanentError("bad address"), [], "dead"),                       # lỗi của người nhận, không phải của kênh
    (RetryLater("Zalo 429 quá tải", throttled=True), [], "retry"),      # quá tải: kênh vẫn sống, không mở mạch
])
def test_breaker_records_only_channel_failures(exc, recorded, outcome):
    g = FakeGuards()

    def send(*_):
        if exc:
            raise exc
    out, _ = run(g, send)
    assert out == outcome and g.br.log == recorded


@pytest.mark.parametrize("make", [
    lambda clock: CircuitBreaker(failure_threshold=2, reset_timeout=30, clock=clock),
    lambda clock: WindowBreaker(window=2, min_calls=2, threshold=0.5, reset_timeout=30, clock=clock),
], ids=["consecutive", "window"])
@pytest.mark.parametrize("exc,outcome", [
    (RetryLater("429", throttled=True), "retry"),
    (PermanentError("bad address"), "dead"),
    (AuthError("token hỏng"), "wait"),
], ids=["429", "permanent", "auth"])
def test_probe_without_verdict_does_not_block_half_open(make, exc, outcome):
    """Lần gọi thử ở half_open gặp lỗi không nói gì về kênh: phải trả lượt thử, không kẹt half_open mãi."""
    now = [1000.0]
    g = FakeGuards()
    g.br = make(lambda: now[0])
    for _ in range(2):
        assert g.br.allow()
        g.br.record_failure()
    assert g.br.state == "open"
    now[0] += 30

    def send(*_):
        raise exc
    assert run(g, send)[0] == outcome
    assert g.br.state == "half_open"                                   # chưa có kết luận: không đóng, không mở lại
    assert run(g, lambda *a: None)[0] == "sent"                        # tin sau được thử
    assert g.br.state == "closed"


def test_handle_retries_same_message_after_throttle(monkeypatch):
    g, sent, slept = FakeGuards(waits=[2.5, 0.2, 0.0]), [], []
    monkeypatch.setattr(worker.time, "sleep", slept.append)
    conn, stopper = FakeConn(delivery()), type("S", (), {"stop": False})()
    out = worker.handle(conn, CFG, 7, lambda *a: sent.append(a), None, FakeAccounts(), g, stopper)
    assert out == "sent" and len(sent) == 1
    assert slept == [1.0, 0.2]                                         # chờ tối đa 1 giây mỗi lần rồi hỏi lại


def test_handle_stopping_leaves_message_unacked(monkeypatch):
    monkeypatch.setattr(worker.time, "sleep", lambda _: None)
    stopper = type("S", (), {"stop": True})()
    out = worker.handle(FakeConn(delivery()), CFG, 7, lambda *a: None, None, FakeAccounts(), FakeGuards(waits=[1]),
                        stopper)
    assert out is None


def test_guards_without_son_files_behave_like_before(monkeypatch):
    monkeypatch.setattr(guards, "TokenBucket", None)
    monkeypatch.setattr(guards, "CircuitBreaker", None)
    g = guards.Guards(replace(CFG, rate_per_sec=25), r=object())
    assert not g.bucket_enabled and g.wait("telegram", "cntt") == 0.0
    assert isinstance(g.breaker("cntt", "email"), guards.NoBreaker)


def test_guards_one_bucket_per_account_and_one_breaker_per_faculty_channel(monkeypatch):
    made = []

    class Bucket:
        def __init__(self, r, key, rate, burst):
            made.append((key, rate, burst))

        def acquire(self, n=1):
            return 0

    class Breaker(FakeBreaker):
        def __init__(self, failure_threshold, reset_timeout):
            super().__init__()
            self.args = (failure_threshold, reset_timeout)

    monkeypatch.setattr(guards, "TokenBucket", Bucket)
    monkeypatch.setattr(guards, "CircuitBreaker", Breaker)
    g = guards.Guards(replace(CFG, rate_per_sec=20, rate_burst=0, breaker_threshold=4, breaker_reset=12), r=object())
    for _ in range(3):
        g.wait("zalo", "cntt")
    g.wait("zalo", "dtvt")
    g.wait("zalo", None)
    g.wait("discord", "cntt", "cs")
    assert [k for k, *_ in made] == ["ratelimit:zalo:cntt", "ratelimit:zalo:dtvt", "ratelimit:zalo:chung",
                                     "ratelimit:discord:cntt:cs"]
    assert made[0][1:] == (20, 20)                                     # burst mặc định = tốc độ
    assert g.breaker("cntt", "email") is g.breaker("cntt", "email")
    assert g.breaker("cntt", "email") is not g.breaker("dtvt", "email")
    assert g.breaker("cntt", "email").args == (4, 12)


def test_guards_redis_error_fails_open(monkeypatch):
    import redis

    class Broken:
        def __init__(self, *a):
            pass

        def acquire(self, n=1):
            raise redis.ConnectionError("down")

    monkeypatch.setattr(guards, "TokenBucket", Broken)
    g = guards.Guards(replace(CFG, rate_per_sec=5), r=object())
    assert g.wait("telegram", None) == 0.0
