"""Đặc tả TokenBucket (app/ratelimit.py), hàm tự code của SON cho phần 2. Cần Redis thật (biến REDIS_URL) vì xô
nằm trong Redis để mọi worker của cùng tài khoản dùng chung. Chưa có file hoặc chưa có Redis thì bỏ qua.

Giao diện cần có:
    TokenBucket(redis, key, rate, burst)
        rate   số token nạp thêm mỗi giây (= số tin/giây được phép, lâu dài)
        burst  sức chứa của xô (= số tin được gửi dồn một lúc)
    .acquire(n=1) -> float
        0   được, đã trừ n token
        > 0 chưa được, KHÔNG trừ gì; là số giây phải chờ tới lúc đủ n token, tức (n - token hiện có) / rate

Cách làm gợi ý: một script Lua (EVAL/EVALSHA, chạy nguyên tử trong Redis) đọc HASH {tokens, ts}, lấy giờ bằng lệnh
TIME của Redis (không dùng giờ của từng máy worker, có thể lệch nhau), nạp thêm (now - ts) * rate nhưng không quá burst,
trừ nếu đủ, rồi đặt PEXPIRE để xô không dùng tới tự biến mất. Worker tạo Redis với decode_responses=True.
Tham khảo: Redis docs "Scripting with Lua" và "TIME"; Stripe "Scaling your API with rate limiters" (2017);
Cloudflare "How we built rate limiting capable of scaling to millions of domains" (2017).

Chạy: docker compose -f compose.yaml -f compose.test.yaml up -d redis
      REDIS_URL=redis://localhost:6379/0 pytest -q tests/test_ratelimit.py
"""
import os
import threading
import time
import uuid

import pytest

ratelimit = pytest.importorskip("app.ratelimit", reason="SON chưa thêm app/ratelimit.py")
redis = pytest.importorskip("redis")
TokenBucket = ratelimit.TokenBucket

URL = os.environ.get("REDIS_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="cần REDIS_URL (Redis thật)")


@pytest.fixture
def r():
    client = redis.Redis.from_url(URL, decode_responses=True)
    try:
        client.ping()
    except redis.RedisError:
        pytest.skip(f"không kết nối được Redis ở {URL}")
    keys = []
    client.test_key = lambda: keys.append(f"test:ratelimit:{uuid.uuid4().hex}") or keys[-1]
    yield client
    if keys:
        client.delete(*keys)


def test_burst_available_immediately(r):
    b = TokenBucket(r, r.test_key(), rate=10, burst=5)
    assert [b.acquire() for _ in range(5)] == [0, 0, 0, 0, 0]
    assert b.acquire() > 0


def test_wait_is_time_until_next_token(r):
    b = TokenBucket(r, r.test_key(), rate=10, burst=1)
    assert b.acquire() == 0
    wait = b.acquire()
    assert 0.05 < wait <= 0.1 + 0.02            # 1 token / 10 mỗi giây = 0,1 giây


def test_denied_acquire_takes_nothing(r):
    b = TokenBucket(r, r.test_key(), rate=10, burst=1)
    b.acquire()
    for _ in range(20):
        b.acquire()                               # bị từ chối 20 lần: không được làm âm xô
    time.sleep(0.12)
    assert b.acquire() == 0


def test_refills_at_rate(r):
    b = TokenBucket(r, r.test_key(), rate=20, burst=10)
    for _ in range(10):
        assert b.acquire() == 0
    time.sleep(0.25)                              # 0,25 s × 20/s = 5 token
    got = sum(1 for _ in range(10) if b.acquire() == 0)
    assert 4 <= got <= 6


def test_never_more_than_burst(r):
    b = TokenBucket(r, r.test_key(), rate=50, burst=3)
    time.sleep(0.3)                               # đủ nạp 15 token, nhưng xô chỉ chứa 3
    assert sum(1 for _ in range(10) if b.acquire() == 0) == 3


def test_acquire_n(r):
    b = TokenBucket(r, r.test_key(), rate=10, burst=5)
    assert b.acquire(3) == 0
    wait = b.acquire(3)                           # còn 2, cần 3: thiếu 1 token = 0,1 s
    assert 0.05 < wait <= 0.12
    assert b.acquire(2) == 0


def test_shared_between_workers(r):
    key = r.test_key()
    a, b = TokenBucket(r, key, rate=10, burst=4), TokenBucket(r, key, rate=10, burst=4)   # hai worker, một tài khoản
    got = [x.acquire() == 0 for x in (a, b, a, b, a, b)]
    assert sum(got) == 4


def test_different_keys_are_independent(r):
    a, b = TokenBucket(r, r.test_key(), rate=1, burst=1), TokenBucket(r, r.test_key(), rate=1, burst=1)
    assert a.acquire() == 0 and b.acquire() == 0
    assert a.acquire() > 0


def test_atomic_under_concurrency(r):
    """8 luồng tranh nhau trong 1 giây: số lần được phải ≈ burst + rate × thời gian, không hơn (nếu đọc-sửa-ghi không
    nguyên tử, hai luồng cùng thấy còn token và cùng trừ, tổng sẽ vượt)."""
    key, rate, burst = r.test_key(), 50, 10
    allowed, stop = [], time.monotonic() + 1.0

    def worker():
        b = TokenBucket(redis.Redis.from_url(URL, decode_responses=True), key, rate=rate, burst=burst)
        while time.monotonic() < stop:
            if b.acquire() == 0:
                allowed.append(1)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    start = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - start
    assert len(allowed) <= burst + rate * elapsed + 2
    assert len(allowed) >= burst + rate * 0.8     # vẫn dùng hết tốc độ cho phép


def test_key_expires(r):
    key = r.test_key()
    TokenBucket(r, key, rate=10, burst=5).acquire()
    assert r.exists(key) and r.pttl(key) > 0      # xô bỏ không thì tự xóa (gợi ý: TTL ≥ thời gian nạp đầy, burst/rate)


def test_used_by_worker():
    from dataclasses import replace

    from test_unit import CFG

    from app import guards
    g = guards.Guards(replace(CFG, rate_per_sec=25), r=redis.Redis.from_url(URL, decode_responses=True))
    assert g.bucket_enabled
    assert g.wait("telegram", "test-khoa-" + uuid.uuid4().hex) == 0
