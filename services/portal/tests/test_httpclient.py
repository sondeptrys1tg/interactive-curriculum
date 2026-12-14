"""Gọi dịch vụ nội bộ: chuẩn hóa địa chỉ, bỏ proxy cho localhost, thử lại kết nối cũ đã chết, câu lỗi nói rõ lý do."""
import httpx
import pytest

from app import delivery as dlv
from app import httpclient
from app.config import Config
from app.main import create_app
from tests.test_portal import ADMIN, env, login  # noqa: F401  (env là fixture)


@pytest.mark.parametrize("raw, want", [
    ("localhost:8080", "http://localhost:8080"),
    (' "http://localhost:8080/" ', "http://localhost:8080"),
    ("https://delivery.example.edu.vn/", "https://delivery.example.edu.vn"),
    ("", ""),
])
def test_normalize_url(raw, want):
    assert httpclient.normalize_url(raw) == want


def test_config_normalizes_service_urls(monkeypatch):
    monkeypatch.setenv("DELIVERY_URL", "localhost:8080")
    monkeypatch.setenv("AI_URL", "'http://localhost:8000/'")
    cfg = Config()
    assert cfg.delivery_url == "http://localhost:8080"
    assert cfg.delivery_public_url == "http://localhost:8080"
    assert cfg.ai_url == "http://localhost:8000"


def test_loopback_ignores_proxy_env(monkeypatch):
    for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    assert httpclient.is_loopback("http://localhost:8080")
    assert httpclient.is_loopback("http://127.0.0.1:8080")
    assert httpclient.is_loopback("http://[::1]:8080")
    assert not httpclient.is_loopback("https://delivery.example.edu.vn")
    local = httpclient.make_client("localhost:8080", 5)
    assert local.base_url == httpx.URL("http://localhost:8080")
    assert not local._mounts                      # không mount proxy nào: đi thẳng tới localhost
    remote = httpclient.make_client("https://delivery.example.edu.vn", 5)
    assert remote._mounts                         # địa chỉ ngoài vẫn theo HTTP_PROXY như cũ
    assert httpclient.make_client("", 5) is None


def flaky(fail_times, exc=httpx.RemoteProtocolError):
    calls = []

    def handler(request):
        calls.append(request.method)
        if len(calls) <= fail_times:
            raise exc("Server disconnected without sending a response.")
        return httpx.Response(200, json={"ok": True})
    return httpx.Client(base_url="http://localhost:8080", transport=httpx.MockTransport(handler)), calls


def test_stale_connection_retried_once_for_safe_methods():
    http, calls = flaky(1)
    assert dlv.channels(http, "cse") == {"ok": True}
    assert calls == ["GET", "GET"]
    http, calls = flaky(1)
    assert dlv.set_programs(http, "cse", ["cs"]) == {"ok": True}
    assert calls == ["PUT", "PUT"]


def test_post_not_retried_and_error_explains():
    http, calls = flaky(1)
    with pytest.raises(dlv.DeliveryError) as e:
        dlv.test(http, "cse", "discord", "", "duyet@hcmiu.edu.vn")
    assert calls == ["POST"]                      # Gửi thử không tự gửi lại: có thể đã tới nền tảng
    msg = str(e.value)
    assert "http://localhost:8080" in msg and "vừa khởi động lại" in msg and "RemoteProtocolError" in msg


@pytest.mark.parametrize("exc, words", [
    (httpx.ConnectError("[WinError 10061] No connection could be made"), "dịch vụ chưa chạy, sai cổng"),
    (httpx.ConnectTimeout("timed out"), "tường lửa hay proxy"),
    (httpx.ReadTimeout("timed out"), "không trả lời kịp"),
    (httpx.UnsupportedProtocol("Request URL is missing an 'http://' or 'https://' protocol."), "không hợp lệ"),
])
def test_error_names_cause(exc, words):
    def boom(request):
        raise exc
    http = httpx.Client(base_url="http://localhost:8080", transport=httpx.MockTransport(boom))
    with pytest.raises(dlv.DeliveryError) as e:
        dlv.channels(http, "cse")
    msg = str(e.value)
    assert msg.startswith("Không gọi được dịch vụ gửi thông báo: ")
    assert words in msg and type(exc).__name__ in msg and "DELIVERY_URL" in msg


def test_admin_page_shows_service_status(env):  # noqa: F811
    app, _ = env

    def down(request):
        raise httpx.ConnectError("refused")

    def up(request):
        return httpx.Response(200, json={"status": "ok"})
    delivery_http = httpx.Client(base_url="http://localhost:8080", transport=httpx.MockTransport(down))
    ai_http = httpx.Client(base_url="http://localhost:8000", transport=httpx.MockTransport(up))
    app = create_app(app.state.cfg, app.state.repo, ai_http=ai_http, delivery_http=delivery_http)
    page = login(app, ADMIN).get("/admin").text
    assert "Kết nối dịch vụ" in page
    assert "không mở được kết nối tới http://localhost:8080" in page
    assert "http://localhost:8000 trả lời bình thường" in page
    assert "chưa cấu hình" in page                # MOCK_CHAT_URL không đặt


def test_missing_admin_token_named_not_header_error():
    cfg = Config(delivery_url="http://localhost:8080", delivery_admin_token="")
    http = dlv.client(cfg)
    assert "authorization" not in http.headers   # không gửi "Bearer " rỗng (httpx từ chối: LocalProtocolError)
    with pytest.raises(dlv.DeliveryError) as e:
        dlv.channels(http, "cse")                  # báo ngay, không gọi mạng
    assert "Chưa đặt DELIVERY_ADMIN_TOKEN" in str(e.value)
    ok = dlv.client(Config(delivery_url="http://localhost:8080", delivery_admin_token="test-admin"))
    assert ok.headers["authorization"] == "Bearer test-admin" and dlv.problem(ok) is None


def test_wrong_admin_token_explained():
    http = httpx.Client(base_url="http://localhost:8080", headers={"Authorization": "Bearer sai"},
                        transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"detail": "Sai hoặc thiếu token quản trị"})))
    with pytest.raises(dlv.DeliveryError) as e:
        dlv.channels(http, "cse")
    assert "phải trùng ADMIN_TOKEN" in str(e.value)


def test_admin_page_flags_missing_token(env):  # noqa: F811
    app, _ = env
    http = dlv.client(Config(delivery_url="http://localhost:8080", delivery_admin_token=""))
    http._transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "ok"}))
    app = create_app(app.state.cfg, app.state.repo, delivery_http=http)
    page = login(app, ADMIN).get("/admin").text
    assert "Chưa đặt DELIVERY_ADMIN_TOKEN" in page
