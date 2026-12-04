"""Người duyệt của khoa tự kết nối tài khoản kênh qua cổng web (Delivery Service giả bằng httpx.MockTransport)."""
import json

import httpx

from app.main import create_app
from tests.test_portal import env, login, setup_faculty  # noqa: F401  (env là fixture)

FIELDS = {"discord": [{"name": "webhooks", "required": True, "secret": True}],
          "zalo": [{"name": "access_token", "required": True, "secret": True},
                   {"name": "refresh_token", "required": False, "secret": True}]}


def fake_delivery():
    calls, saved = [], {}

    def handler(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body, request.headers.get("authorization")))
        path = request.url.path
        if request.method == "GET" and path == "/faculties/cntt/channels":
            return httpx.Response(200, json={"faculty": "cntt", "encryption": True, "log": [], "channels": [
                {"channel": ch, "connected": ch in saved, "shared_fallback": False, "fields": FIELDS[ch],
                 **({"summary": {"webhooks": {"cs": "…abcd"}}, "status": "connected", "updated_by": "duyet@hcmiu.edu.vn",
                     "last_error": None} if ch in saved else {})} for ch in FIELDS]})
        if request.method == "PUT" and path == "/faculties/cntt/programs":
            return httpx.Response(200, json={"faculty": "cntt", "programs": body["programs"]})
        if request.method == "PUT" and path.startswith("/faculties/cntt/channels/"):
            ch = path.rsplit("/", 1)[1]
            if ch == "zalo" and "access_token" not in body["config"]:
                return httpx.Response(400, json={"detail": "Thiếu: access_token"})
            saved[ch] = body["config"]
            return httpx.Response(200, json={"summary": {}, "resumed": 0})
        if request.method == "POST" and path.endswith("/test"):
            return httpx.Response(200, json={"ok": False, "error": "Discord 404: webhook sai hoặc đã bị xóa"})
        if request.method == "DELETE":
            saved.pop(path.rsplit("/", 1)[1], None)
            return httpx.Response(200, json={"deleted": 1})
        return httpx.Response(404, json={"detail": "không có"})

    http = httpx.Client(base_url="http://delivery.test", transport=httpx.MockTransport(handler),
                        headers={"Authorization": "Bearer admin-token"})
    return http, calls, saved


def test_approver_connects_channel_editor_cannot(env):  # noqa: F811
    app, _ = env
    http, calls, saved = fake_delivery()
    app = create_app(app.state.cfg, app.state.repo, delivery_http=http)
    setup_faculty(app)

    editor = login(app, "soan@hcmiu.edu.vn")
    assert "Kênh thông báo của khoa" not in editor.get("/khoa/cntt").text
    r = editor.post("/khoa/cntt/kenh/discord", data={"f_webhooks": "https://discord.com/api/webhooks/1/x"})
    assert r.status_code == 403 and not saved

    approver = login(app, "duyet@hcmiu.edu.vn")
    page = approver.get("/khoa/cntt").text
    assert "Kênh thông báo của khoa" in page and "Discord" in page and "chưa kết nối" in page
    approver.post("/khoa/cntt/kenh/discord",
                  data={"f_webhooks": "cs=https://discord.com/api/webhooks/1/a\nhttps://discord.com/api/webhooks/2/b"})
    assert saved["discord"] == {"webhooks": {"cs": "https://discord.com/api/webhooks/1/a",
                                             "*": "https://discord.com/api/webhooks/2/b"}}
    sent = [c for c in calls if c[0] == "PUT"]
    assert sent[0][1] == "/faculties/cntt/programs" and sent[0][2] == {"programs": ["cs"]}   # lúc quản trị gán ngành
    assert sent[-2][1] == "/faculties/cntt/programs"                                         # và trước khi lưu kênh
    assert sent[-1][2]["actor"] == "duyet@hcmiu.edu.vn" and sent[-1][3] == "Bearer admin-token"
    page = approver.get("/khoa/cntt").text
    assert "đã kết nối" in page and "…abcd" in page and "https://discord.com/api/webhooks/1/a" not in page

    page = approver.post("/khoa/cntt/kenh/zalo", data={"f_refresh_token": "r"}, follow_redirects=True).text
    assert "Thiếu: access_token" in page and "zalo" not in saved

    page = approver.post("/khoa/cntt/kenh/discord/thu", data={}, follow_redirects=True).text
    assert "Gửi thử Discord thất bại" in page and "404" in page

    approver.post("/khoa/cntt/kenh/discord/xoa")
    assert "discord" not in saved
    assert "channel-delete" in approver.get("/khoa/cntt").text


def test_faculty_page_without_delivery(env):  # noqa: F811
    app, _ = env
    setup_faculty(app)
    approver = login(app, "duyet@hcmiu.edu.vn")
    assert "Kênh thông báo của khoa" not in approver.get("/khoa/cntt").text
    assert approver.post("/khoa/cntt/kenh/discord", data={}).status_code == 404


def test_delivery_down_shows_error(env):  # noqa: F811
    app, _ = env

    def boom(request):
        raise httpx.ConnectError("down")
    http = httpx.Client(base_url="http://delivery.test", transport=httpx.MockTransport(boom))
    app = create_app(app.state.cfg, app.state.repo, delivery_http=http)
    setup_faculty(app)
    page = login(app, "duyet@hcmiu.edu.vn").get("/khoa/cntt").text
    assert "Không gọi được dịch vụ gửi thông báo" in page
