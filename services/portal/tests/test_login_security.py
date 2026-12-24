"""Đăng nhập bằng link qua email: bốn lỗ hổng tìm thấy khi rà soát bảo mật ngày 24/12, mỗi lỗ hổng một test.

1. Chuyển hướng mở: `next=//evil.com` không được đưa người vừa đăng nhập ra trang ngoài (CWE-601).
2. Bảng login_tokens chỉ giữ SHA-256 của token, không giữ token dùng được.
3. Một link chỉ dùng được một lần, kể cả khi đã đọc được dòng trước lúc đánh dấu (hai lần bấm cùng lúc).
4. Giới hạn số lần xin link theo IP và theo email, để không ai dùng cổng spam hộp thư người khác.
"""
import hashlib
import re
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app import db
from app.main import create_app
from tests.test_portal import env  # noqa: F401  (env là fixture)

EMAIL = "soan@truong.test"


def ask_link(c, email=EMAIL, next="/"):
    r = c.post("/dang-nhap", data={"email": email, "next": next})
    m = re.search(r'href="http://testserver(/xac-thuc\?[^"]+)"', r.text)
    return r, (m[1].replace("&amp;", "&") if m else None)


@pytest.mark.parametrize("bad", ["//evil.com", "//evil.com/khoa", "/\\evil.com", "/\\/evil.com", "https://evil.com",
                                 "javascript:alert(1)", "/%0d%0aSet-Cookie:x=1", "/ok\r\nLocation: //evil.com", ""])
def test_open_redirect_blocked(env, bad):  # noqa: F811
    app, _ = env
    c = TestClient(app, follow_redirects=False)
    _, link = ask_link(c, next=bad)
    r = c.get(link)
    assert r.status_code == 303
    target = r.headers["location"]
    assert not urlsplit(target).netloc and not target.startswith(("//", "/\\")), target
    # trang /dang-nhap cũng không nhét next lạ vào form
    page = c.get("/dang-nhap", params={"next": bad}).text
    assert "evil.com" not in page


def test_internal_next_kept(env):  # noqa: F811
    app, _ = env
    c = TestClient(app, follow_redirects=False)
    _, link = ask_link(c, next="/khoa/cntt?tab=yeu-cau&x=1")
    assert c.get(link).headers["location"] == "/khoa/cntt?tab=yeu-cau&x=1"   # ký tự ?, & đi qua link nguyên vẹn
    r = TestClient(app, follow_redirects=False).get("/yeu-cau/1")
    assert r.status_code == 303 and r.headers["location"] == "/dang-nhap?next=/yeu-cau/1"


def test_token_stored_hashed(env):  # noqa: F811
    app, _ = env
    c = TestClient(app, follow_redirects=False)
    _, link = ask_link(c)
    token = parse_qs(urlsplit(link).query)["token"][0]
    with app.state.engine.begin() as conn:
        stored = [r.token for r in conn.execute(select(db.login_tokens))]
    assert stored == [hashlib.sha256(token.encode()).hexdigest()] and token not in stored
    # biết giá trị trong DB không đăng nhập được
    r = c.get("/xac-thuc", params={"token": stored[0]})
    assert r.headers["location"] == "/dang-nhap" and c.get("/", follow_redirects=False).status_code == 303


def test_link_single_use(env):  # noqa: F811
    app, _ = env
    c1 = TestClient(app, follow_redirects=False)
    _, link = ask_link(c1)
    assert c1.get(link).headers["location"] == "/"
    c2 = TestClient(app, follow_redirects=False)
    assert c2.get(link).headers["location"] == "/dang-nhap"
    assert c2.get("/", follow_redirects=False).status_code == 303


def test_concurrent_click_cannot_both_log_in(env):  # noqa: F811
    """Hai lần bấm cùng lúc: lần này vừa đọc dòng (used = false) thì lần kia đánh dấu đã dùng. Lần này phải bị từ chối."""
    app, _ = env
    c = TestClient(app, follow_redirects=False)
    _, link = ask_link(c)

    def other_click_wins(conn, cursor, statement, *_):
        if statement.lstrip().upper().startswith("SELECT") and "login_tokens" in statement:
            cursor.connection.execute("UPDATE login_tokens SET used = 1")   # lần bấm kia ghi xen vào giữa

    event.listen(app.state.engine, "after_cursor_execute", other_click_wins)
    try:
        r = c.get(link)
    finally:
        event.remove(app.state.engine, "after_cursor_execute", other_click_wins)
    assert r.headers["location"] == "/dang-nhap"
    assert c.get("/", follow_redirects=False).status_code == 303
    with app.state.engine.begin() as conn:
        assert not [r for r in conn.execute(select(db.audit)) if r.action == "login"]


def test_login_rate_limit(env):  # noqa: F811
    app, _ = env
    app = create_app(replace(app.state.cfg, login_per_ip_per_min=3, login_per_email_per_15min=2), app.state.repo)
    c = TestClient(app, client=("203.0.113.7", 50000))
    assert [ask_link(c, f"a{i}@truong.test")[0].status_code for i in range(3)] == [200, 200, 200]
    r, link = ask_link(c, "a9@truong.test")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1 and link is None
    assert "nhanh quá" in r.text
    # theo email: IP khác nhau vẫn không xin quá 2 link cho cùng một người trong 15 phút
    codes = [ask_link(TestClient(app, client=(f"198.51.100.{i}", 50000)), "nan-nhan@truong.test")[0].status_code
             for i in range(3)]
    assert codes == [200, 200, 429]
    with app.state.engine.begin() as conn:
        n = sum(1 for r in conn.execute(select(db.login_tokens)) if r.email == "nan-nhan@truong.test")
    assert n == 2   # lần bị chặn không tạo token, không gửi email
