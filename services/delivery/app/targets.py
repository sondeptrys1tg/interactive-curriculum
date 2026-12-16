"""Các hệ thống đích phải phản ánh phiên bản mới nhất của mỗi ngành (đồng bộ G4, xem app/sync.py).

Mỗi đích có:
    name, mode        "push" (đẩy được) hoặc "observe" (chỉ kiểm tra được)
    observe(program, payload) -> phiên bản đích đang có, None nếu đích chưa có ngành này
    apply(program, payload)   (chỉ đích "push") đẩy phiên bản mong muốn lên đích
Lỗi mạng, hết giờ, HTTP 5xx, 429 hoặc 4xx đều ném TargetError: đối soát cứ thử lại theo backoff,
vì trạng thái mong muốn không đổi nên không có tin nào "chết" như ở deliveries.

Thêm đích mới (ví dụ Moodle thật): viết một lớp cùng ba thành phần trên rồi thêm vào enabled().
"""
import json
import urllib.error
import urllib.parse
import urllib.request


class TargetError(Exception):
    """Đích không trả lời được hoặc từ chối. Thông điệp ngắn, ghi vào last_error."""


def _call(method, url, timeout, body=None, token=""):
    headers = {"Accept": "application/json", "User-Agent": "curriculum-sync"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise TargetError(f"không kết nối được: {getattr(e, 'reason', e)}") from e


def _version(status, raw, what):
    if status == 404:
        return None
    if status != 200:
        raise TargetError(f"{what} trả HTTP {status}")
    try:
        return str(json.loads(raw)["version"])
    except (ValueError, KeyError, TypeError) as e:
        raise TargetError(f"{what} trả dữ liệu không có version") from e


class Lms:
    """LMS có REST API tối thiểu: GET/PUT {LMS_URL}/api/programs/<ngành>, body có version.
    Trong test là tests/mock_lms.py. Moodle thật cần một lớp chuyển đổi riêng (web service core_course_*)."""

    name, mode = "lms", "push"

    def __init__(self, url, token, timeout):
        self.url, self.token, self.timeout = url, token, timeout

    def endpoint(self, payload):
        """Máy chủ sẽ gọi: dùng làm khóa của circuit breaker (một LMS cho mọi ngành)."""
        return urllib.parse.urlsplit(self.url).netloc

    def observe(self, program, payload):
        status, raw = _call("GET", f"{self.url}/api/programs/{program}", self.timeout, token=self.token)
        return _version(status, raw, "LMS")

    def apply(self, program, payload):
        status, _ = _call("PUT", f"{self.url}/api/programs/{program}", self.timeout, body=payload, token=self.token)
        if status not in (200, 201, 204):
            raise TargetError(f"LMS từ chối cập nhật: HTTP {status}")


class Pages:
    """Trang GitHub Pages: chỉ kiểm tra <ngành>.json có đúng phiên bản. Đẩy lên Pages là việc của workflow publish,
    nên đích này lệch (ví dụ sau khi publish tự rollback) thì chỉ báo 'waiting', không tự sửa."""

    name, mode = "pages", "observe"

    def __init__(self, timeout):
        self.timeout = timeout

    def endpoint(self, payload):
        """Mỗi sự kiện có link trang riêng: trang của web A sập không được chặn việc kiểm tra trang của web B."""
        return urllib.parse.urlsplit(payload.get("catalog_url") or "").netloc

    def observe(self, program, payload):
        url = payload.get("catalog_url")
        if not url:
            raise TargetError("sự kiện không có link trang chương trình")
        status, raw = _call("GET", url, self.timeout)
        return _version(status, raw, "Pages")


def catalog_url(links):
    """links.site là <trang>/<ngành>.html; dữ liệu cùng phiên bản nằm ở <trang>/<ngành>.json."""
    site = (links or {}).get("site") or ""
    return site[:-5] + ".json" if site.endswith(".html") else ""


def enabled(cfg, data):
    """Các đích cần đồng bộ cho một sự kiện phát hành."""
    out = []
    if cfg.lms_url:
        out.append(Lms(cfg.lms_url, cfg.lms_token, cfg.sync_timeout))
    if cfg.sync_pages and catalog_url(data.get("links")):
        out.append(Pages(cfg.sync_timeout))
    return out


def by_name(cfg, name):
    if name == "lms" and cfg.lms_url:
        return Lms(cfg.lms_url, cfg.lms_token, cfg.sync_timeout)
    if name == "pages" and cfg.sync_pages:
        return Pages(cfg.sync_timeout)
    return None
