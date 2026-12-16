"""Khóa riêng cho từng bên tích hợp Release API (ADR 0020): phạm vi khoa, thu hồi, giới hạn lời gọi, nhật ký.

Kịch bản: khoa cntt (ngành cs) và khoa dtvt (ngành ce). Bên "web-nhom" có khóa chỉ cho cntt. Dù web-nhom gửi email
của người duyệt khoa dtvt, hay email của quản trị nền tảng, khóa đó cũng không đụng được tới ngành ce.
"""
import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import apikeys, db
from app.main import create_app
from app.ratelimit import RateLimiter
from app.repo import LocalRepo
from tests.test_portal import ADMIN, TOOLS, env, setup_faculty  # noqa: F401  (env là fixture)

SWAP = [{"type": "move", "course": "IT013IU", "term": 3, "swap": "IT089IU"}]
EE_APPROVER = "duyet.dtvt@hcmiu.edu.vn"


def h(key, email):
    return {"Authorization": f"Bearer {key}", "X-User-Email": email}


@pytest.fixture
def portal(env):  # noqa: F811
    """Hai khoa; quản trị cấp khóa cho web-nhom (chỉ cntt) qua trang Quản trị."""
    app, repo = env
    admin = setup_faculty(app)
    admin.post("/admin/khoa", data={"action": "create", "slug": "dtvt", "name": "Khoa Điện tử"})
    admin.post("/admin/khoa", data={"action": "assign", "slug": "dtvt", "program": "ce"})
    admin.post("/khoa/dtvt/thanh-vien", data={"email": EE_APPROVER, "role": "approver"})
    page = admin.post("/admin/khoa-api", data={"name": "web-nhom", "faculty": ["cntt"], "rate": "120"})
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    key = re.search(r"(icp_[0-9a-f]{8}\.[A-Za-z0-9_-]+)", page.text)[1]
    return app, repo, admin, key


def test_key_shown_once_and_only_hash_stored(portal, tmp_path):
    app, _, admin, key = portal
    kid, secret = key[4:].split(".")
    assert secret not in admin.get("/admin").text                       # tải lại trang không thấy khóa nữa
    with app.state.engine.connect() as conn:
        row = conn.execute(select(db.api_clients)).mappings().one()
    assert row["id"] == kid and row["faculties"] == ["cntt"] and secret not in str(dict(row))
    assert secret.encode() not in (tmp_path / "portal.db").read_bytes()


def test_scope_is_intersection_of_key_and_user_roles(portal):
    app, _, _, key = portal
    c = TestClient(app)
    assert [p["program"] for p in c.get("/v1/programs", headers=h(key, "soan@hcmiu.edu.vn")).json()["items"]] == ["cs"]
    # Người duyệt khoa dtvt, gọi qua khóa của cntt: không thấy ce, không xem trước được ce
    assert c.get("/v1/programs", headers=h(key, EE_APPROVER)).json() == {"items": []}
    r = c.post("/v1/changes/preview", headers=h(key, EE_APPROVER), json={"program": "ce", "changes": []})
    assert r.status_code == 403
    # Quản trị nền tảng gọi qua khóa này cũng chỉ trong phạm vi cntt
    items = c.get("/v1/programs", headers=h(key, ADMIN)).json()["items"]
    assert [(p["program"], p["role"], p["can_approve"]) for p in items] == [("cs", "approver", True)]
    assert c.get("/v1/programs/ce", headers=h(key, ADMIN)).status_code == 403


def test_bad_wrong_or_revoked_key_is_401(portal):
    app, _, admin, key = portal
    c = TestClient(app)
    kid = key[4:12]
    for bad in ("icp_" + kid + ".sai-bi-mat-nhung-du-dai-1234", "icp_00000000." + key.split(".")[1], "khong-phai-khoa"):
        assert c.get("/v1/programs", headers=h(bad, "soan@hcmiu.edu.vn")).status_code == 401
    assert c.get("/v1/programs", headers=h(key, "soan@hcmiu.edu.vn")).status_code == 200
    admin.post(f"/admin/khoa-api/{kid}/thu-hoi")
    r = c.get("/v1/programs", headers=h(key, "soan@hcmiu.edu.vn"))
    assert r.status_code == 401 and "thu hồi" in r.json()["detail"]
    assert "đã thu hồi" in admin.get("/admin").text


def test_rotation_two_keys_then_revoke_old(portal):
    app, _, admin, old = portal
    page = admin.post("/admin/khoa-api", data={"name": "web-nhom", "faculty": ["cntt"], "rate": "120"}).text
    new = re.search(r"(icp_[0-9a-f]{8}\.[A-Za-z0-9_-]+)", page)[1]
    c = TestClient(app)
    assert all(c.get("/v1/programs", headers=h(k, "soan@hcmiu.edu.vn")).status_code == 200 for k in (old, new))
    admin.post(f"/admin/khoa-api/{old[4:12]}/thu-hoi")
    assert c.get("/v1/programs", headers=h(old, "soan@hcmiu.edu.vn")).status_code == 401
    assert c.get("/v1/programs", headers=h(new, "soan@hcmiu.edu.vn")).status_code == 200


def test_rate_limit_per_key_returns_429_with_retry_after(portal):
    app, _, admin, key = portal
    page = admin.post("/admin/khoa-api", data={"name": "doi-tac-cham", "faculty": ["cntt"], "rate": "2"}).text
    slow = re.search(r"(icp_[0-9a-f]{8}\.[A-Za-z0-9_-]+)", page)[1]
    c = TestClient(app)
    codes = [c.get("/v1/programs", headers=h(slow, "soan@hcmiu.edu.vn")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    r = c.get("/v1/programs", headers=h(slow, "soan@hcmiu.edu.vn"))
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert c.get("/v1/programs", headers=h(key, "soan@hcmiu.edu.vn")).status_code == 200   # khóa khác không bị ảnh hưởng


def test_audit_names_the_integration(portal):
    app, _, admin, key = portal
    c = TestClient(app)
    rid = c.post("/v1/requests", headers=h(key, "soan@hcmiu.edu.vn"), json={"program": "cs", "changes": SWAP}).json()["id"]
    hist = c.get(f"/v1/requests/{rid}", headers=h(key, "soan@hcmiu.edu.vn")).json()["history"]
    assert hist[0]["actor"] == "soan@hcmiu.edu.vn qua web-nhom"
    log = admin.get("/admin").text
    assert "api-key-create" in log and "web-nhom" in log


def test_shared_token_only_in_dev(env, tmp_path):  # noqa: F811
    app, repo = env
    setup_faculty(app)
    prod = replace(app.state.cfg, dev_login=False, release_api_token="chung")
    c = TestClient(create_app(prod, LocalRepo(repo, TOOLS)))
    r = c.get("/v1/programs", headers=h("chung", "soan@hcmiu.edu.vn"))
    assert r.status_code == 503                                          # chạy thật, chưa có khóa nào: /v1 tắt
    with app.state.engine.begin() as conn:
        _, key = apikeys.create(conn, "web-nhom", ["cntt"])
    r = c.get("/v1/programs", headers=h("chung", "soan@hcmiu.edu.vn"))
    assert r.status_code == 401 and "chỉ dùng khi thử" in r.json()["detail"]
    assert c.get("/v1/programs", headers=h(key, "soan@hcmiu.edu.vn")).status_code == 200
    dev = TestClient(create_app(replace(app.state.cfg, release_api_token="chung"), LocalRepo(repo, TOOLS)))
    assert dev.get("/v1/programs", headers=h("chung", "soan@hcmiu.edu.vn")).status_code == 200


def test_create_rejects_bad_input(env):  # noqa: F811
    app, _ = env
    setup_faculty(app)
    with app.state.engine.begin() as conn:
        for name, facs, rate in (("Web Nhom", ["cntt"], 10), ("web", [], 10), ("web", ["khong-co"], 10), ("web", ["cntt"], 0)):
            with pytest.raises(apikeys.KeyInputError):
                apikeys.create(conn, name, facs, rate)


def test_rate_limiter_sliding_window():
    t = [0.0]
    lim = RateLimiter(window=60, clock=lambda: t[0])
    assert [lim.allow("a", 2)[0] for _ in range(3)] == [True, True, False]
    assert lim.allow("b", 2)[0] is True
    t[0] = 59.0
    ok, wait = lim.allow("a", 2)
    assert not ok and wait >= 1
    t[0] = 60.5
    assert lim.allow("a", 2)[0] is True
