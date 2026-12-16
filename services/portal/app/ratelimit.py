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
