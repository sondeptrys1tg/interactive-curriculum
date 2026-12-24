"""Phần B: gửi tự điều chỉnh. KHUNG SƯỜN, các phần đánh dấu `SON VIẾT` do SON tự cài đặt.

Chừng nào chưa có code (NotImplementedError), dịch vụ chạy như trước vì mọi công tắc mặc định tắt:

    RATE_MODE=fixed            (aimd: tốc độ token bucket tự giảm khi gặp 429, tự tăng khi ổn; AdaptiveRate)
    BREAKER_MODE=consecutive   (window: breaker mở theo tỉ lệ lỗi trong N lần gần nhất; WindowBreaker)
    RELAY_AGING_SECONDS=0      (> 0: tin chờ lâu được lên ưu tiên, chống đói; effective_priority)
    BACKOFF_JITTER=equal       (full: "full jitter" của Brooker; full_jitter)

Bật một công tắc mà phần tương ứng chưa có code thì worker hoặc relay dừng ngay lúc khởi động và báo rõ, không chạy
nửa vời. Đặc tả bằng test: tests/test_adaptive.py (test tự bỏ qua cho tới khi có code). Công thức và nguồn: tài liệu
"Thuật toán của hệ thống: hiện trạng và hướng cải thiện", mục "Công thức cho B". Đo trước/sau: workflow Delivery load
(chọn các công tắc ở ô nhập) và experiments/README.md.
"""
import math
import time
from collections import deque

FIXED, AIMD = "fixed", "aimd"
CONSECUTIVE, WINDOW = "consecutive", "window"
EQUAL, FULL = "equal", "full"


# ---------------------------------------------------------------- 1. AIMD (Chiu và Jain 1989)

class AdaptiveRate:
    """Tốc độ gửi tự điều chỉnh theo phản hồi 429."""

    def __init__(self, start, r_min, r_max, alpha, beta, interval,
                 clock=time.monotonic):

        if not (0 < r_min <= start <= r_max):
            raise ValueError("Phải thỏa 0 < r_min <= start <= r_max")

        if alpha <= 0:
            raise ValueError("alpha phải > 0")

        if not (0 < beta < 1):
            raise ValueError("beta phải thỏa 0 < beta < 1")

        if interval <= 0:
            raise ValueError("interval phải > 0")

        self._rate = float(start)
        self.r_min = r_min
        self.r_max = r_max
        self.alpha = alpha
        self.beta = beta
        self.interval = interval
        self.clock = clock

        self._period_start = clock()
        self._has_throttled = False
        self._has_ok = False

    def _close_period(self):
        now = self.clock()

        if now - self._period_start < self.interval:
            return

        # Có ít nhất một lần bị 429: giảm nhân
        if self._has_throttled:
            self._rate = max(
                self.r_min,
                self.beta * self._rate
            )

        # Không có 429 nhưng có ít nhất một lần thành công: tăng cộng
        elif self._has_ok:
            self._rate = min(
                self.r_max,
                self._rate + self.alpha
            )

        # Mở khoảng mới tại thời điểm hiện tại
        self._period_start = now
        self._has_throttled = False
        self._has_ok = False

    def record(self, throttled):
        self._close_period()

        if throttled:
            self._has_throttled = True
        else:
            self._has_ok = True

    @property
    def rate(self):
        self._close_period()
        return self._rate


# ---------------------------------------------------------------- 2. Breaker theo tỉ lệ lỗi

class WindowBreaker:
    """SON VIẾT. Circuit breaker mở theo TỈ LỆ lỗi trong cửa sổ trượt, cùng giao diện với app/breaker.CircuitBreaker
    (allow, record_success, record_failure, release, state) để worker dùng thay được.

        WindowBreaker(window, min_calls, threshold, reset_timeout, clock=time.monotonic)

    closed     cho gọi; giữ kết quả của `window` lần gọi gần nhất. Sau mỗi kết quả: nếu số lần đang giữ >= min_calls
               và số lỗi / số lần đang giữ >= threshold thì sang open (và xóa cửa sổ)
    open       không cho gọi; hết reset_timeout giây kể từ lúc mở thì sang half_open
    half_open  cho đúng MỘT lần gọi thử: thành công -> closed (cửa sổ rỗng), lỗi -> open (tính lại reset_timeout)
    Ràng buộc: 1 <= min_calls <= window, 0 < threshold <= 1, reset_timeout > 0, nếu sai thì ValueError.
    Breaker cũ đếm lỗi LIÊN TIẾP nên kênh lỗi xen kẽ 50% gần như không bao giờ làm nó mở (xác suất q^k).
    """

    def __init__(self, window, min_calls, threshold, reset_timeout, clock=time.monotonic):
        if not isinstance(window, int) or isinstance(window, bool) or window < 1:
            raise ValueError("window phải là số nguyên >= 1")
        if not isinstance(min_calls, int) or isinstance(min_calls, bool) or not (1 <= min_calls <= window):
            raise ValueError("min_calls phải thỏa 1 <= min_calls <= window")

        if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not (0 < threshold <= 1):
            raise ValueError("threshold phải thỏa 0 < threshold <= 1")

        if not isinstance(reset_timeout, (int, float)) or isinstance(reset_timeout, bool) or reset_timeout <= 0:
            raise ValueError("reset_timeout phải > 0")

        self.window = window
        self.min_calls = min_calls
        self.threshold = threshold
        self.reset_timeout = reset_timeout
        self.clock = clock

        self._state = "closed"
        self._results = deque(maxlen=window)
        self._opened_at = None
        self._half_open_trial = False

    @property
    def state(self):
        if self._state == "open" and self.clock() - self._opened_at >= self.reset_timeout:
            self._state = "half_open"
            self._half_open_trial = False

        return self._state

    def allow(self):
        current_state = self.state

        if current_state == "closed":
            return True

        if current_state == "open":
            return False

        # half_open: chỉ cho đúng một lần thử
        if current_state == "half_open":
            if not self._half_open_trial:
                self._half_open_trial = True
                return True

            return False

        return False

    def record_success(self):
        if self._state == "half_open":
            self._state = "closed"
            self._results.clear()
            self._opened_at = None
            self._half_open_trial = False
            return

        if self._state == "closed":
            self._record_result(False)

    def record_failure(self):
        if self._state == "half_open":
            self._open()
            return

        if self._state == "closed":
            self._record_result(True)

    def release(self):
        """Trả lượt gọi mà không kết luận (xem CircuitBreaker.release)."""
        self._half_open_trial = False

    def _record_result(self, failed):
        self._results.append(failed)

        calls = len(self._results)

        if calls >= self.min_calls:
            failures = sum(self._results)

            if failures / calls >= self.threshold:
                self._open()

    def _open(self):
        self._state = "open"
        self._opened_at = self.clock()
        self._results.clear()
        self._half_open_trial = False


# ---------------------------------------------------------------- 3. Chống đói bằng aging

def effective_priority(priority, waited_seconds, tau):
    """Ưu tiên hiệu lực: max(0, priority - floor(waited_seconds / tau))."""

    if tau <= 0:
        raise ValueError("tau phải > 0")

    return max(0, priority - math.floor(waited_seconds / tau))


# ---------------------------------------------------------------- 4. Backoff "full jitter" (Brooker 2015)

def full_jitter(base, cap, attempts, uniform):
    """Giây chờ trước lần thử thứ attempts + 1."""
    upper = min(cap, base * (2 ** attempts))
    return uniform(0, upper)


# ---------------------------------------------------------------- kiểm công tắc lúc khởi động (đã viết sẵn)

def check_config(cfg):
    """Gọi lúc worker hoặc relay khởi động. Công tắc bật mà phần tương ứng chưa có code thì báo lỗi ngay."""
    unknown = [n for n, val, ok in (("RATE_MODE", cfg.rate_mode, (FIXED, AIMD)),
                                    ("BREAKER_MODE", cfg.breaker_mode, (CONSECUTIVE, WINDOW)),
                                    ("BACKOFF_JITTER", cfg.backoff_jitter, (EQUAL, FULL))) if val not in ok]
    if unknown:
        raise SystemExit(f"giá trị không hợp lệ: {', '.join(unknown)}")
    probes = []
    if cfg.rate_mode == AIMD:
        probes.append(("RATE_MODE=aimd", lambda: AdaptiveRate(1, 1, 2, 1, 0.5, 1)))
    if cfg.breaker_mode == WINDOW:
        probes.append(("BREAKER_MODE=window", lambda: WindowBreaker(10, 5, 0.5, 1)))
    if cfg.relay_aging > 0:
        probes.append(("RELAY_AGING_SECONDS", lambda: effective_priority(1, 0, 1)))
    if cfg.backoff_jitter == FULL:
        probes.append(("BACKOFF_JITTER=full", lambda: full_jitter(1, 2, 1, lambda a, b: a)))
    for name, probe in probes:
        try:
            probe()
        except NotImplementedError as e:
            raise SystemExit(f"{name} đã bật nhưng app/adaptive.py chưa có code: {e}") from e
