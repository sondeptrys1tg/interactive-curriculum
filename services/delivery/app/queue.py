"""Tên stream Redis và tiện ích dùng chung cho relay và worker."""
import signal

GROUP = "workers"
DEAD_STREAM = "deliveries:dead"
MAXLEN = 100_000   # cắt bớt stream cũ, trạng thái thật nằm trong Postgres


def stream(channel):
    return f"deliveries:{channel}"


class Stopper:
    """Bắt SIGTERM/SIGINT để dừng sau khi xong tin đang xử lý (docker stop, deploy)."""

    def __init__(self):
        self.stop = False
        signal.signal(signal.SIGTERM, self._handle)
        signal.signal(signal.SIGINT, self._handle)

    def _handle(self, *_):
        self.stop = True
