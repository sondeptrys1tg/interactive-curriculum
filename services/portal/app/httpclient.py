"""Gọi các dịch vụ nội bộ của cổng web (gửi thông báo, AI, kênh chat giả) và giải thích lỗi kết nối bằng lời thường.

Ba điều hay làm hỏng kết nối khi chạy trên máy (đã gặp khi demo trên Windows):
- Địa chỉ gõ thiếu http:// (ví dụ DELIVERY_URL=localhost:8080): chuẩn hóa thành http://localhost:8080.
- Máy có HTTP_PROXY/HTTPS_PROXY mà NO_PROXY không có localhost: httpx gửi cả yêu cầu tới localhost qua proxy. Với
  địa chỉ localhost/127.x/::1 thì bỏ qua biến proxy (trust_env=False).
- Dịch vụ vừa khởi động lại (docker compose down/up) trong khi cổng web vẫn chạy: kết nối cũ trong pool đã chết và
  yêu cầu đầu tiên báo "Server disconnected". Với GET/PUT/DELETE (gửi lại không gây hậu quả) thử lại một lần; kết
  nối không mở được thì transport tự thử lại 2 lần.
Câu lỗi luôn kèm địa chỉ và loại lỗi để người chạy biết sửa ở đâu."""
import ipaddress
from urllib.parse import urlsplit

import httpx

RETRY_METHODS = {"GET", "HEAD", "PUT", "DELETE"}
STALE = (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)


def normalize_url(url):
    """'  "localhost:8080/" ' → 'http://localhost:8080'. Chuỗi rỗng giữ nguyên (dịch vụ không bật)."""
    url = (url or "").strip().strip("'\"").strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url


def is_loopback(url):
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def make_client(base_url, timeout, headers=None):
    """httpx.Client cho một dịch vụ; None khi không có địa chỉ."""
    base_url = normalize_url(base_url)
    if not base_url:
        return None
    if is_loopback(base_url):
        # Không đọc HTTP_PROXY (trust_env=False); kết nối không mở được thì thử lại 2 lần (dịch vụ đang khởi động).
        return httpx.Client(base_url=base_url, timeout=timeout, headers=headers or {}, trust_env=False,
                            transport=httpx.HTTPTransport(retries=2))
    # Địa chỉ ngoài: giữ nguyên cách cũ, theo HTTP_PROXY/NO_PROXY của máy (truyền transport riêng sẽ làm httpx bỏ proxy).
    return httpx.Client(base_url=base_url, timeout=timeout, headers=headers or {})


def request(http, method, path, **kw):
    """http.request, thử lại một lần khi kết nối cũ trong pool đã chết (chỉ với phương thức gửi lại an toàn)."""
    try:
        return http.request(method, path, **kw)
    except STALE:
        if method.upper() not in RETRY_METHODS:
            raise
        return http.request(method, path, **kw)


def explain(e, http=None):
    """Lỗi httpx → câu tiếng Việt nói rõ địa chỉ, nguyên nhân hay gặp và loại lỗi."""
    url = str(http.base_url).rstrip("/") if http is not None else ""
    at = f" {url}" if url else ""
    if isinstance(e, httpx.UnsupportedProtocol):
        why = f"địa chỉ{at} không hợp lệ, phải bắt đầu bằng http:// hoặc https://"
    elif isinstance(e, httpx.ConnectTimeout):
        why = f"quá thời gian chờ khi mở kết nối tới{at}: sai địa chỉ, hoặc bị tường lửa hay proxy chặn"
    elif isinstance(e, httpx.TimeoutException):
        why = f"{at.strip() or 'dịch vụ'} không trả lời kịp: dịch vụ đang quá tải hoặc treo"
    elif isinstance(e, httpx.ConnectError):
        why = f"không mở được kết nối tới{at}: dịch vụ chưa chạy, sai cổng, hoặc bị proxy chặn"
    elif isinstance(e, STALE):
        why = f"kết nối tới{at} bị ngắt giữa chừng, thường do dịch vụ vừa khởi động lại; bấm lại một lần"
    else:
        why = f"lỗi khi gọi{at}"
    detail = str(e).strip()
    return f"{why} ({type(e).__name__}{': ' + detail[:200] if detail else ''})"


def health(http, path, timeout=3):
    """(ok, câu mô tả) cho trang Quản trị: dịch vụ có trả lời ở địa chỉ đã cấu hình không."""
    if http is None:
        return None, "chưa cấu hình"
    try:
        r = request(http, "GET", path, timeout=timeout)
    except Exception as e:  # noqa: BLE001  (trang Quản trị không được sập vì một dịch vụ lỗi)
        return False, explain(e, http)
    if r.status_code >= 400:
        return False, f"{str(http.base_url).rstrip('/')}{path} trả {r.status_code}"
    return True, f"{str(http.base_url).rstrip('/')} trả lời bình thường"
