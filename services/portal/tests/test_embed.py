"""Chế độ nhúng: trang /nhung/... công khai, chỉ đọc, chỉ nhúng được vào web trong PORTAL_EMBED_ORIGINS; mọi trang
khác cấm nhúng (chống clickjacking nút Phát hành)."""
from dataclasses import replace

from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from tests.test_ai_link import fake_ai
from tests.test_portal import env, login, request_id, setup_faculty  # noqa: F401  (env là fixture)


def with_origins(app, *origins, **kw):
    cfg = replace(app.state.cfg, embed_origins=tuple(origins))
    return create_app(cfg, app.state.repo, **kw)


def test_embed_public_readonly_and_frame_headers(env):  # noqa: F811
    app, _ = env
    app = with_origins(app, "https://scse.hcmiu.edu.vn", "https://*.hcmiu.edu.vn")
    c = TestClient(app)

    # Chưa có khoa nào hoạt động: không lộ ngành nào
    assert "Chưa có ngành nào" in c.get("/nhung/").text
    assert c.get("/nhung/nganh/cs").status_code == 404

    setup_faculty(app)   # khoa cntt hoạt động, có ngành cs
    r = c.get("/nhung/")
    assert r.status_code == 200 and "/nhung/nganh/cs" in r.text and "/nhung/nganh/ce" not in r.text
    assert r.headers["content-security-policy"] == \
        "frame-ancestors 'self' https://scse.hcmiu.edu.vn https://*.hcmiu.edu.vn"
    assert "x-frame-options" not in r.headers

    page = c.get("/nhung/nganh/cs")
    assert page.status_code == 200 and "IT013IU" in page.text and "Kỳ 4" in page.text
    # Chỉ đọc: không có form chuyển kỳ, không kéo thả, không có thanh bên
    assert "/chuyen" not in page.text and "draggable" not in page.text and "sidebar" not in page.text
    assert c.get("/nhung/nganh/ce").status_code == 404     # ngành chưa gán cho khoa nào

    # Trang thường (đăng nhập, duyệt...) cấm nhúng hẳn
    for path in ("/dang-nhap", "/healthz", "/static/portal.css"):
        h = c.get(path).headers
        assert h["content-security-policy"] == "frame-ancestors 'none'" and h["x-frame-options"] == "DENY", path


def test_embed_draft_not_shown(env):  # noqa: F811
    """Thay đổi đang soạn hoặc chờ duyệt không hiện trên web trường cho tới khi phát hành."""
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@hcmiu.edu.vn")
    page = editor.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3, "swap": "IT089IU"}).text
    request_id(page)
    before = TestClient(app).get("/nhung/nganh/cs").text
    assert before.index("Kỳ 3") < before.index("Kỳ 4") < before.index("IT013IU") < before.index("Kỳ 5")  # vẫn ở kỳ 4


def test_embed_qa_and_help_page(env):  # noqa: F811
    app, _ = env
    c = TestClient(app)
    assert c.get("/nhung/hoi-dap").status_code == 404      # AI tắt thì không có trang hỏi đáp

    http, calls = fake_ai()
    app = with_origins(app, "https://scse.hcmiu.edu.vn", ai_http=http)
    setup_faculty(app)
    c = TestClient(app)
    assert 'value="CS" selected' in c.get("/nhung/hoi-dap?nganh=cs").text
    r = c.post("/nhung/hoi-dap", data={"q": "IT013IU học kỳ mấy?", "program": "cs"})
    assert r.status_code == 200 and "IT013IU ở kỳ 4." in r.text and 'target="_self"' in r.text
    assert calls[-1] == ("/v1/curriculum/ask", {"question": "IT013IU học kỳ mấy?", "program": "CS"})

    # Trang hướng dẫn nhúng cần đăng nhập, có đoạn script cho từng ngành công khai
    assert TestClient(app).get("/nhung-vao-web", follow_redirects=False).status_code == 303
    help_page = login(app, "soan@hcmiu.edu.vn").get("/nhung-vao-web").text
    assert 'data-view="nganh/cs"' in help_page and 'data-view="hoi-dap"' in help_page
    assert "https://scse.hcmiu.edu.vn" in help_page


def test_embed_origins_parsing(monkeypatch):
    monkeypatch.setenv("PORTAL_EMBED_ORIGINS", "https://scse.hcmiu.edu.vn/, https://*.hcmiu.edu.vn, *, https:, "
                       "https://a.edu.vn/x, http://localhost:3000, https://e.com;script-src, ftp://x.vn")
    assert Config().embed_origins == ("https://scse.hcmiu.edu.vn", "https://*.hcmiu.edu.vn", "http://localhost:3000")
    monkeypatch.delenv("PORTAL_EMBED_ORIGINS")
    assert Config().embed_origins == ()
