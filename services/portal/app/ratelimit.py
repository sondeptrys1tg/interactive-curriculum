"""Giới hạn số lời gọi theo cửa sổ trượt, giữ trong bộ nhớ của tiến trình cổng web.

Dùng ở hai chỗ:
- Release API /v1: mỗi khóa tích hợp một hạn mức riêng (ADR 0020).
- Hỏi đáp công khai /nhung/hoi-dap: mỗi địa chỉ IP một hạn mức, cộng một trần chung cho cả cổng (ADR 0021). Trang này
  không cần đăng nhập và mỗi câu hỏi tốn tiền gọi mô hình AI, nên một máy không được dùng hết ngân sách trong ngày
  của mọi người, và nhiều máy cùng lúc cũng không vượt được trần chung.

Đủ cho một tiến trình (cách chạy hiện tại). Chạy nhiều bản cổng web sau load balancer thì chuyển sang Redis, như token
bucket của Delivery Service (ADR 0017).
"""
import ipaddress
import time
from collections import deque
from threading import Lock


class RateLimiter:
    """Cửa sổ trượt `window` giây cho mỗi khóa.

    Khóa không còn lời gọi nào trong cửa sổ bị xóa định kỳ, nên bộ nhớ không phình theo số IP lạ từng ghé."""

    def __init__(self, window=60.0, clock=time.monotonic, sweep_every=1000):
        self.window, self.clock, self.lock, self.calls = window, clock, Lock(), {}
        self.sweep_every, self._since_sweep = sweep_every, 0

    def allow(self, key, limit):
        """(True, 0) nếu được gọi; (False, số giây nên chờ) nếu đã đủ `limit` lời gọi trong cửa sổ."""
        now = self.clock()
        with self.lock:
            self._since_sweep += 1
            if self._since_sweep >= self.sweep_every:
                self._sweep(now)
            q = self.calls.setdefault(key, deque())
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(q[0] + self.window - now) + 1)
            q.append(now)
            return True, 0

    def _sweep(self, now):
        self._since_sweep = 0
        for key in [k for k, q in self.calls.items() if not q or q[-1] <= now - self.window]:
            del self.calls[key]


# ---------------------------------------------------------------- Phần S: bộ đếm cửa sổ trượt (SON VIẾT allow)
#
# RateLimiter ở trên giữ MỌI mốc thời gian trong cửa sổ: bộ nhớ O(limit) cho mỗi khóa (120 lời gọi/phút là 120 số
# float), và một đợt dồn dập cũng tốn bấy nhiêu. WindowCounter chỉ giữ 3 số cho mỗi khóa và ước lượng số lời gọi trong
# cửa sổ trượt bằng hai cửa sổ cố định liền nhau (cách của Cloudflare, nginx limit_req dùng ý tương tự):
#
#     i       = floor(now / W)                         cửa sổ cố định hiện tại
#     e       = now − i·W                              đã trôi bao lâu trong cửa sổ i, 0 ≤ e < W
#     ước     = c_trước · (W − e) / W + c_nay          c_trước: số lời gọi được nhận trong cửa sổ i−1, c_nay: trong i
#     nhận    ⇔ ước < limit        (nhận thì c_nay += 1;   từ chối thì KHÔNG cộng)
#
# Giả định lời gọi trong cửa sổ trước rải đều. Sai số so với cửa sổ trượt thật nhỏ khi tải đều; tệ nhất là một đợt
# dồn ở cuối cửa sổ trước. Đo bằng experiments/ratelimit_bench.py.

LOG, COUNTER = "log", "counter"


class WindowCounter:
    """Cùng giao diện với RateLimiter: allow(key, limit) -> (True, 0) hoặc (False, số giây nên chờ ≥ 1)."""

    def __init__(self, window=60.0, clock=time.monotonic, sweep_every=1000):
        self.window, self.clock, self.lock = window, clock, Lock()
        self.state = {}       # khóa -> [i, c_trước, c_nay]: đúng 3 số, không phình theo số lời gọi
        self.sweep_every, self._since_sweep = sweep_every, 0

    def allow(self, key, limit):
        """SON VIẾT theo công thức ở trên.

        - Khóa mới, hoặc đã im lặng từ 2 cửa sổ trở lên: c_trước = c_nay = 0.
        - Sang cửa sổ kế tiếp (i tăng đúng 1): c_trước ← c_nay, c_nay ← 0.
        - Từ chối: trả (False, wait) với wait là số nguyên giây, 1 ≤ wait ≤ ceil(W), ước lượng lúc ước giảm dưới limit
          (đơn giản nhất: thời gian tới hết cửa sổ hiện tại, làm tròn lên, tối thiểu 1).
        - Mọi đọc/ghi self.state nằm trong `with self.lock`; gọi self._maybe_sweep(i) mỗi lần (đã viết sẵn).
        """
        raise NotImplementedError("SON VIẾT: WindowCounter.allow (app/ratelimit.py)")

    def _maybe_sweep(self, i):
        """Gọi trong lock. Xóa khóa đã im lặng từ 2 cửa sổ trở lên (không còn ảnh hưởng tới ước lượng)."""
        self._since_sweep += 1
        if self._since_sweep >= self.sweep_every:
            self._since_sweep = 0
            for key in [k for k, st in self.state.items() if st[0] < i - 1]:
                del self.state[key]


def make(mode, window=60.0):
    """PORTAL_RATELIMIT_MODE=log (mặc định, như cũ) hoặc counter (phần S)."""
    if mode == LOG:
        return RateLimiter(window=window)
    if mode == COUNTER:
        return WindowCounter(window=window)
    raise SystemExit(f"PORTAL_RATELIMIT_MODE phải là {LOG} hoặc {COUNTER}")


def check_config(mode):
    """Gọi lúc cổng web khởi động: chọn counter mà WindowCounter.allow chưa có code thì dừng ngay, báo rõ."""
    lim = make(mode)
    if mode == COUNTER:
        try:
            lim.allow("thử", 1)
        except NotImplementedError as e:
            raise SystemExit(f"PORTAL_RATELIMIT_MODE=counter nhưng app/ratelimit.py chưa có code: {e}") from e


def client_key(host):
    """Khóa giới hạn cho một địa chỉ: IPv4 giữ nguyên; IPv6 gộp theo mạng /64, vì một máy thường được cấp cả dải /64
    và đổi địa chỉ trong dải đó dễ dàng. Không đọc được địa chỉ thì gộp chung vào một khóa (chặt hơn, không lỏng hơn)."""
    try:
        ip = ipaddress.ip_address(host or "")
    except ValueError:
        return "ip:không-rõ"
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.version == 6:
        return f"ip:{ipaddress.ip_network(f'{ip}/64', strict=False)}"
    return f"ip:{ip}"
