"""Circuit breaker cho một tài khoản kênh (một khoa, một kênh) hoặc một đích đồng bộ (LMS, Pages).

    closed     cho gọi; đếm số lần lỗi LIÊN TIẾP, thành công thì về 0; đủ failure_threshold thì sang open
    open       không cho gọi; hết reset_timeout giây (tính từ lúc mở) thì sang half_open
    half_open  cho đúng MỘT lần gọi thử; thành công thì về closed, lỗi thì về open và tính lại reset_timeout

Mỗi lần allow() trả True phải kết thúc bằng đúng một trong record_success(), record_failure() hoặc release() (lần gọi
không cho biết kênh sống hay sập), nếu không half_open giữ lượt thử mãi và không cho gọi nữa.

Breaker nằm trong bộ nhớ của từng worker, không dùng chung qua Redis: mỗi worker tự nhận ra kênh sập sau vài lần lỗi,
và một Redis trục trặc không làm breaker hỏng theo. Đồng hồ mặc định là time.monotonic (không lùi khi đồng hồ hệ thống
bị chỉnh); test truyền đồng hồ giả.

Tham khảo: Martin Fowler "CircuitBreaker" (2014); Nygard "Release It!" ch. 5; Azure "Circuit Breaker pattern".
"""
import threading
import time

CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"


class CircuitBreaker:
    def __init__(self, failure_threshold, reset_timeout, clock=time.monotonic):
        if failure_threshold < 1 or reset_timeout <= 0:
            raise ValueError("failure_threshold >= 1 và reset_timeout > 0")
        self.failure_threshold, self.reset_timeout, self.clock = failure_threshold, reset_timeout, clock
        self._state, self._failures, self._opened_at, self._probing = CLOSED, 0, 0.0, False
        self._lock = threading.Lock()

    @property
    def state(self):
        with self._lock:
            self._tick()
            return self._state

    def _tick(self):
        if self._state == OPEN and self.clock() - self._opened_at >= self.reset_timeout:
            self._state, self._probing = HALF_OPEN, False

    def _open(self):
        self._state, self._opened_at, self._probing = OPEN, self.clock(), False

    def allow(self):
        """True nếu được gọi. Ở half_open chỉ lần hỏi đầu tiên được True cho tới khi có kết quả của lần gọi thử."""
        with self._lock:
            self._tick()
            if self._state == CLOSED:
                return True
            if self._state == HALF_OPEN and not self._probing:
                self._probing = True
                return True
            return False

    def record_success(self):
        with self._lock:
            self._state, self._failures, self._probing = CLOSED, 0, False

    def release(self):
        """Trả lượt gọi mà không kết luận: trạng thái và số lỗi giữ nguyên, ở half_open lần hỏi sau được thử lại."""
        with self._lock:
            self._probing = False

    def record_failure(self):
        with self._lock:
            self._tick()
            if self._state == HALF_OPEN:
                self._failures = self.failure_threshold
                self._open()
                return
            self._failures += 1
            if self._state == CLOSED and self._failures >= self.failure_threshold:
                self._open()
