"""Chỗ cắm token bucket và circuit breaker (phần 2, chịu tải) vào worker gửi tin và worker đồng bộ.

Hai lớp do Claude viết ngày 2026-12-13 theo yêu cầu của SON (trước đó dự định SON tự viết).

    app/ratelimit.py   TokenBucket(redis, key, rate, burst).acquire(n=1) -> float
                       0 = được gửi (đã trừ token); > 0 = số giây phải chờ. Tính trong Redis (Lua + TIME) nên mọi
                       worker của cùng một tài khoản dùng chung một xô: 3 worker vẫn không vượt giới hạn nền tảng.
    app/breaker.py     CircuitBreaker(failure_threshold, reset_timeout), allow(), record_success(),
                       record_failure(), state ("closed" | "open" | "half_open")

Chưa có file nào thì dịch vụ chạy như trước: không có breaker, giãn cách cục bộ theo RATE_PER_SEC trong từng worker
(3 worker = gấp 3 tốc độ, nên dễ bị nền tảng trả 429). Đặc tả và test: tests/test_ratelimit.py, tests/test_breaker.py.
"""
import redis

try:
    from .ratelimit import TokenBucket
except ImportError:
    TokenBucket = None

try:
    from .breaker import CircuitBreaker
except ImportError:
    CircuitBreaker = None


class NoBreaker:
    state = "closed"

    def allow(self):
        return True

    def record_success(self):
        pass

    def record_failure(self):
        pass


def make_breaker(cfg):
    if CircuitBreaker is None:
        return NoBreaker()
    return CircuitBreaker(failure_threshold=cfg.breaker_threshold, reset_timeout=cfg.breaker_reset)


def bucket_key(channel, faculty, address=None):
    """Một xô cho mỗi tài khoản gửi: (kênh, khoa hoặc 'chung'); Discord giới hạn theo từng webhook (mỗi ngành một
    webhook) nên thêm mã ngành."""
    key = f"ratelimit:{channel}:{faculty or 'chung'}"
    return f"{key}:{address}" if channel == "discord" and address else key


class Guards:
    """Breaker và xô token của một worker, tạo khi cần cho từng tài khoản.

    - Breaker: một cái cho mỗi (khoa, kênh), nằm trong bộ nhớ của worker. Tài khoản của khoa A sập không làm dừng
      khoa B.
    - Xô token: chỉ dùng khi có app/ratelimit.py, worker có Redis và RATE_PER_SEC > 0."""

    def __init__(self, cfg, r=None):
        self.cfg, self.r = cfg, r
        self.breakers, self.buckets = {}, {}
        self.bucket_enabled = TokenBucket is not None and r is not None and cfg.rate_per_sec > 0

    def breaker(self, faculty, channel):
        k = (faculty, channel)
        if k not in self.breakers:
            self.breakers[k] = make_breaker(self.cfg)
        return self.breakers[k]

    def wait(self, channel, faculty, address=None):
        """Số giây phải chờ trước khi gửi (0 = gửi được ngay, đã lấy một token)."""
        if not self.bucket_enabled:
            return 0.0
        key = bucket_key(channel, faculty, address)
        if key not in self.buckets:
            burst = self.cfg.rate_burst or max(1.0, self.cfg.rate_per_sec)
            self.buckets[key] = TokenBucket(self.r, key, self.cfg.rate_per_sec, burst)
        try:
            return float(self.buckets[key].acquire())
        except (redis.RedisError, OSError) as e:
            # Redis trục trặc: cho gửi (nền tảng quá tải thì trả 429, worker thử lại) thay vì làm chết worker.
            print(f"token bucket {key}: lỗi Redis {e}, tạm bỏ qua giới hạn", flush=True)
            return 0.0
