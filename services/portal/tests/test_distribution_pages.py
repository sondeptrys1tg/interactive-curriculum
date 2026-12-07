"""Ba trang phân phối trong cổng web (12/2026): trang tự đăng ký của Delivery Service, tin đã gửi và thống kê của máy
chủ chat giả (httpx.MockTransport thay cho services/delivery/tests/mock_chat.py)."""
from dataclasses import replace

import httpx

from app.main import create_app
from tests.test_portal import ADMIN, env, login, setup_faculty  # noqa: F401  (env là fixture)

STATE = {
    "telegram": [{"chat_id": "-200", "text": "[CS 2026.9] Chương trình thay đổi\nchi tiết", "token": "bot-cntt"}],
    "teams": [{"type": "message", "attachments": [{"content": {"body": [{"type": "TextBlock", "text": "CS 2026.9 Teams"}]}}]}],
    "discord": [{"content": "Gửi thử từ cổng web", "token": "khoa-cntt"}, {"content": "Gửi thử từ cổng web", "token": "khoa-cntt"}],
    "zalo": [{"recipient": {"user_id": "z1"}, "message": {"text": "Zalo cho z1"}, "token": "oa-1"}],
    "messenger": [], "oauth": 0, "fail": 0, "status": 500, "requests": 7, "limits": {}, "limited": {"zalo": 3},
}
STATS = {"requests": 7, "oauth": 0, "limited": {"zalo": 3}, "channels": {
    "telegram": {"received": 1, "unique": 1, "duplicates": 0}, "teams": {"received": 1, "unique": 1, "duplicates": 0},
    "discord": {"received": 2, "unique": 1, "duplicates": 1}, "zalo": {"received": 1, "unique": 1, "duplicates": 0},
    "messenger": {"received": 0, "unique": 0, "duplicates": 0}}}


def fake_mock(up=True):
    def handler(request):
        if not up:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"/admin/messages": STATE, "/admin/stats": STATS}[request.url.path])
    return httpx.Client(base_url="http://mock.test", transport=httpx.MockTransport(handler))


def portal(env, up=True, **cfg):  # noqa: F811
    app, _ = env
    cfg = replace(app.state.cfg, delivery_url="http://localhost:8080", delivery_public_url="http://localhost:8080",
                  mock_chat_url="http://mock.test", **cfg)
    return create_app(cfg, app.state.repo, mock_http=fake_mock(up))


def test_sidebar_links_and_subscribe_page(env):  # noqa: F811
    app = portal(env)
    setup_faculty(app)
    approver = login(app, "duyet@hcmiu.edu.vn")
    home = approver.get("/").text
    for href in ("/dang-ky-nhan-tin", "/kenh-gia/tin-nhan", "/kenh-gia/thong-ke"):
        assert f'href="{href}"' in home
    page = approver.get("/dang-ky-nhan-tin").text
    assert '<iframe src="http://localhost:8080/subscribe"' in page
    assert "Nhúng vào website khoa" in page and 'aria-current="page"' in page


def test_editor_sees_subscribe_but_not_mock_channels(env):  # noqa: F811
    app = portal(env)
    setup_faculty(app)
    editor = login(app, "soan@hcmiu.edu.vn")
    home = editor.get("/").text
    assert 'href="/dang-ky-nhan-tin"' in home and 'href="/kenh-gia/tin-nhan"' not in home
    assert editor.get("/kenh-gia/tin-nhan").status_code == 403
    assert editor.get("/api/kenh-gia/thong-ke").status_code == 403


def test_messages_table_and_channel_filter(env):  # noqa: F811
    app = portal(env)
    admin = login(app, ADMIN)
    page = admin.get("/kenh-gia/tin-nhan").text
    assert "bot-cntt" in page and "khoa-cntt" in page and "CS 2026.9 Teams" in page
    assert "<summary>[CS 2026.9] Chương trình thay đổi</summary>" in page   # tin nhiều dòng: bấm để xem hết
    only = admin.get("/kenh-gia/tin-nhan?kenh=zalo").text
    assert "Zalo cho z1" in only and "Chương trình thay đổi" not in only


def test_stats_page_and_json(env):  # noqa: F811
    app = portal(env)
    admin = login(app, ADMIN)
    page = admin.get("/kenh-gia/thong-ke").text
    assert 'data-k="received">5<' in page and 'data-k="limited">3<' in page
    d = admin.get("/api/kenh-gia/thong-ke").json()
    assert d["duplicates"] == 1 and d["received"] == 5
    assert {c["channel"]: c["pct"] for c in d["channels"]}["discord"] == 100.0


def test_mock_down_shows_hint_not_500(env):  # noqa: F811
    app = portal(env, up=False)
    admin = login(app, ADMIN)
    r = admin.get("/kenh-gia/thong-ke")
    assert r.status_code == 200 and "Không đọc được máy chủ chat giả" in r.text
    assert admin.get("/api/kenh-gia/thong-ke").status_code == 502


def test_pages_hidden_without_config(env):  # noqa: F811
    app, _ = env
    admin = login(app, ADMIN)
    home = admin.get("/").text
    assert "/dang-ky-nhan-tin" not in home and "/kenh-gia/" not in home
    assert admin.get("/dang-ky-nhan-tin").status_code == 404
    assert admin.get("/kenh-gia/tin-nhan").status_code == 404
