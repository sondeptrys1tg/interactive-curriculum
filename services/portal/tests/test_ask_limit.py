"""Hỏi đáp công khai /nhung/hoi-dap: giới hạn theo IP (IPv6 theo /64) và trần chung, để một máy hay một đám máy không
dùng hết ngân sách AI trong ngày (ADR 0021)."""
from dataclasses import replace

from fastapi.testclient import TestClient

from app.main import create_app
from app.ratelimit import RateLimiter, client_key
from tests.test_ai_link import fake_ai
from tests.test_portal import env, setup_faculty  # noqa: F401  (env là fixture)


def qa_app(app, **limits):
    http, calls = fake_ai()
    app = create_app(replace(app.state.cfg, **limits), app.state.repo, ai_http=http)
    setup_faculty(app)
    return app, calls


def ask(app, ip):
    return TestClient(app, client=(ip, 50000)).post("/nhung/hoi-dap", data={"q": "IT013IU học kỳ mấy?", "program": "cs"})


def test_per_ip_limit(env):  # noqa: F811
    app, calls = qa_app(env[0], ask_per_ip_per_min=2, ask_total_per_min=0)
    assert [ask(app, "203.0.113.7").status_code for _ in range(2)] == [200, 200]
    r = ask(app, "203.0.113.7")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1 and "hỏi nhanh quá" in r.text
    assert "frame-ancestors" in r.headers["content-security-policy"]   # trang lỗi vẫn nhúng được
    assert len(calls) == 2                                               # câu thứ ba không tới AI
    assert ask(app, "198.51.100.9").status_code == 200                   # IP khác không bị ảnh hưởng
    # IPv6: đổi địa chỉ trong cùng dải /64 không lách được
    assert [ask(app, f"2001:db8:1:2::{i}").status_code for i in (1, 2, 3)] == [200, 200, 429]
    assert ask(app, "2001:db8:1:3::1").status_code == 200


def test_total_limit_and_off(env):  # noqa: F811
    app, calls = qa_app(env[0], ask_per_ip_per_min=5, ask_total_per_min=3)
    codes = [ask(app, f"203.0.113.{i}").status_code for i in range(1, 6)]
    assert codes == [200, 200, 200, 429, 429] and len(calls) == 3

    app, calls = qa_app(env[0], ask_per_ip_per_min=0, ask_total_per_min=0)
    assert {ask(app, "203.0.113.7").status_code for _ in range(8)} == {200}


def test_logged_in_page_not_limited(env):  # noqa: F811
    """Chỉ trang công khai bị giới hạn; GET trang hỏi đáp không tính lượt."""
    app, _ = qa_app(env[0], ask_per_ip_per_min=1, ask_total_per_min=0)
    c = TestClient(app, client=("203.0.113.7", 50000))
    for _ in range(3):
        assert c.get("/nhung/hoi-dap").status_code == 200
    assert ask(app, "203.0.113.7").status_code == 200


def test_limiter_window_and_sweep():
    t = [0.0]
    lim = RateLimiter(window=60, clock=lambda: t[0], sweep_every=3)
    assert lim.allow("a", 1) == (True, 0)
    assert lim.allow("a", 1) == (False, 61)
    t[0] = 30
    assert lim.allow("b", 1) == (True, 0)          # lượt thứ 3: dọn, "a" còn trong cửa sổ nên giữ
    assert set(lim.calls) == {"a", "b"}
    t[0] = 61
    assert lim.allow("a", 1) == (True, 0)
    lim.allow("c", 1)
    t[0] = 200
    lim.allow("d", 1)                               # lượt thứ 6: dọn mọi khóa đã hết hạn
    assert set(lim.calls) == {"d"}


def test_client_key():
    assert client_key("203.0.113.7") == "ip:203.0.113.7"
    assert client_key("::ffff:203.0.113.7") == "ip:203.0.113.7"
    assert client_key("2001:db8:1:2:aaaa::1") == client_key("2001:db8:1:2:bbbb::9") == "ip:2001:db8:1:2::/64"
    assert client_key("") == client_key("testclient") == "ip:không-rõ"
