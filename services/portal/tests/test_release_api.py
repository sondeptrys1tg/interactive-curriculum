"""Release API /v1: test đóng vai web của nhóm (chưa có web thật vẫn thử được trọn luồng phát hành).

Web gọi từ máy chủ của nó với token chung + email người dùng; ở đây TestClient đóng vai đó.
"""
import subprocess
from dataclasses import replace

import pytest
import yaml
from fastapi.testclient import TestClient

from app.main import create_app
from app.repo import LocalRepo, RepoError
from tests.test_portal import ADMIN, TOOLS, env, setup_faculty  # noqa: F401  (env là fixture)

TOKEN = "web-secret-for-tests"
SWAP = [{"type": "move", "course": "IT013IU", "term": 3, "swap": "IT089IU"}]


def as_user(email, token=TOKEN):
    return {"Authorization": f"Bearer {token}", "X-User-Email": email}


EDITOR, APPROVER = as_user("soan@hcmiu.edu.vn"), as_user("duyet@hcmiu.edu.vn")


@pytest.fixture
def web(env):  # noqa: F811
    """Cổng bật Release API; khoa cntt có ngành cs, một người soạn và một người duyệt."""
    app, repo = env
    app = create_app(replace(app.state.cfg, release_api_token=TOKEN), LocalRepo(repo, TOOLS))
    setup_faculty(app)
    return TestClient(app), repo


def test_disabled_without_token(env):  # noqa: F811
    app, _ = env
    r = TestClient(app).get("/v1/programs", headers=EDITOR)
    assert r.status_code == 503 and "RELEASE_API_TOKEN" in r.json()["detail"]


def test_auth_is_json_and_checks_token_email_and_role(web):
    c, _ = web
    assert c.get("/v1/programs").status_code == 401                                   # không chuyển hướng sang trang đăng nhập
    assert c.get("/v1/programs", headers=as_user("soan@hcmiu.edu.vn", "sai")).status_code == 401
    r = c.get("/v1/programs", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 401 and "X-User-Email" in r.json()["detail"]
    # Có token nhưng người này không thuộc khoa nào: không thấy ngành, không xem trước được
    stranger = as_user("la@hcmiu.edu.vn")
    assert c.get("/v1/programs", headers=stranger).json() == {"items": []}
    assert c.post("/v1/changes/preview", headers=stranger, json={"program": "cs", "changes": SWAP}).status_code == 403
    assert c.get("/v1/programs/khong-co", headers=EDITOR).status_code == 404


def test_programs_and_board_for_drag_drop(web):
    c, _ = web
    items = c.get("/v1/programs", headers=EDITOR).json()["items"]
    assert items == [{"program": "cs", "name": "Computer Science", "version": items[0]["version"], "faculty": "cntt",
                      "role": "editor", "can_approve": False}]
    assert c.get("/v1/programs", headers=APPROVER).json()["items"][0]["can_approve"] is True
    prog = c.get("/v1/programs/cs", headers=EDITOR).json()
    term4 = next(t for t in prog["board"]["terms"] if t["term"] == 4)
    assert "IT013IU" in [card.get("code") for card in term4["cards"]]
    assert prog["pending_requests"] == []


def test_preview_valid_swap_counts_only(web):
    c, _ = web
    pv = c.post("/v1/changes/preview", headers=EDITOR, json={"program": "cs", "changes": SWAP}).json()
    assert pv["ok"] and pv["applied"] and pv["errors"] == []
    assert pv["risk"] == "trung bình"
    assert pv["affected"]["downstream_courses"] == ["IT017IU"]
    assert pv["affected"]["students_direct"] >= 1
    assert "SV001" not in str(pv)                               # không lộ mã sinh viên ra web
    term3 = next(t for t in pv["board"]["terms"] if t["term"] == 3)
    assert any(card.get("code") == "IT013IU" and card["changed"] for card in term3["cards"])


def test_preview_broken_move_explains_in_vietnamese(web):
    c, _ = web
    pv = c.post("/v1/changes/preview", headers=EDITOR,
                json={"program": "cs", "changes": [{"type": "move", "course": "IT079IU", "term": 8}]}).json()
    assert not pv["ok"] and pv["applied"] and pv["risk"] == "cao"
    rules = {e["rule"] for e in pv["errors"]}
    assert {"term-credits", "prerequisite-order"} <= rules
    assert all(e["hint"] for e in pv["errors"])
    # Môn không có: không áp được, lý do ở error
    pv = c.post("/v1/changes/preview", headers=EDITOR,
                json={"program": "cs", "changes": [{"type": "move", "course": "XX999IU", "term": 3}]}).json()
    assert not pv["applied"] and "XX999IU" in pv["error"] and pv["board"] is None


def test_preview_rejects_malformed_input(web):
    c, _ = web
    bad = [
        {"program": "cs", "changes": [{"type": "move", "course": "IT013IU"}]},                    # thiếu kỳ
        {"program": "cs", "changes": [{"type": "move", "course": "IT013IU", "term": 0}]},
        {"program": "cs", "changes": [{"type": "delete", "course": "IT013IU"}]},
        {"program": "cs", "changes": [{"type": "edit", "course": "IT013IU", "field": "credits", "value": "5"}]},
        {"program": "cs", "changes": [], "release": {"version": "9"}},
        {"program": "cs", "changes": [], "extra": 1},
    ]
    for body in bad:
        assert c.post("/v1/changes/preview", headers=EDITOR, json=body).status_code == 422, body


def test_full_flow_submit_dedupe_four_eyes_approve(web):
    c, repo = web
    body = {"program": "cs", "changes": SWAP, "release": {"version": "2026.99"}, "reason": "Cân bằng tải kỳ 3"}
    r = c.post("/v1/requests", headers=EDITOR, json=body)
    assert r.status_code == 201, r.text
    req = r.json()
    assert r.headers["location"] == f"/v1/requests/{req['id']}"
    assert req["status"] == "submitted" and req["pr"]["ref"] == f"cong-web/{req['id']}"
    assert req["changes"] == [{**SWAP[0]}] and req["release"] == {"version": "2026.99"}

    # Web bấm gửi hai lần: không mở PR thứ hai
    again = c.post("/v1/requests", headers=EDITOR, json=body)
    assert again.status_code == 200 and again.json()["id"] == req["id"]
    assert len(c.get("/v1/requests?status=submitted", headers=APPROVER).json()["items"]) == 1
    assert c.get("/v1/programs/cs", headers=EDITOR).json()["pending_requests"] == [req["id"]]

    st = c.get(f"/v1/requests/{req['id']}", headers=APPROVER).json()
    assert st["checks"]["ci"] == "success" and st["history"][0]["action"] == "submit"

    # Bốn mắt: người soạn không tự duyệt; người ngoài khoa không thấy yêu cầu
    assert c.post(f"/v1/requests/{req['id']}/approve", headers=EDITOR).status_code == 403
    assert c.get(f"/v1/requests/{req['id']}", headers=as_user("la@hcmiu.edu.vn")).status_code == 404

    done = c.post(f"/v1/requests/{req['id']}/approve", headers=APPROVER).json()
    assert done["status"] == "merged" and done["reviewer"] == "duyet@hcmiu.edu.vn"
    assert done["release_tag"] == "cs-2026.99" and done["checks"] is None
    tags = subprocess.run(["git", "tag"], cwd=repo, capture_output=True, text=True, check=True).stdout.split()
    assert "cs-2026.99" in tags
    cs = yaml.safe_load((repo / "curriculum/data/programs/cs.yaml").read_text(encoding="utf-8"))
    assert "IT013IU" in next(t for t in cs["terms"] if t["term"] == 3)["courses"]
    assert c.post(f"/v1/requests/{req['id']}/approve", headers=APPROVER).status_code == 409   # duyệt lần hai

    # Phiên bản đã phát hành thì xem trước báo ngay, gửi duyệt bị chặn kèm kết quả xem trước
    r = c.post("/v1/requests", headers=EDITOR, json={**body, "changes": []})
    assert r.status_code == 422 and "đã phát hành" in r.json()["preview"]["error"]


def test_submit_with_errors_returns_preview(web):
    c, _ = web
    r = c.post("/v1/requests", headers=EDITOR, json={"program": "cs", "changes": [{"type": "move", "course": "IT079IU", "term": 8}]})
    assert r.status_code == 422
    assert r.json()["preview"]["errors"] and "còn lỗi" in r.json()["detail"]
    assert c.get("/v1/requests", headers=EDITOR).json() == {"items": []}           # không tạo yêu cầu rác
    r = c.post("/v1/requests", headers=EDITOR, json={"program": "cs", "changes": []})
    assert r.status_code == 422                                                        # không có thay đổi nào


def test_reject_by_approver_and_withdraw_by_author(web):
    c, repo = web
    rid = c.post("/v1/requests", headers=EDITOR, json={"program": "cs", "changes": SWAP}).json()["id"]
    assert c.post(f"/v1/requests/{rid}/reject", headers=as_user("la@hcmiu.edu.vn"), json={}).status_code == 404
    out = c.post(f"/v1/requests/{rid}/reject", headers=APPROVER, json={"note": "Giữ IT013IU ở kỳ 4."}).json()
    assert out["status"] == "rejected" and out["review_note"] == "Giữ IT013IU ở kỳ 4."
    branches = subprocess.run(["git", "branch"], cwd=repo, capture_output=True, text=True, check=True).stdout
    assert f"cong-web/{rid}" not in branches                                           # PR (nhánh) đã đóng
    assert c.post(f"/v1/requests/{rid}/approve", headers=APPROVER).status_code == 409

    rid2 = c.post("/v1/requests", headers=EDITOR, json={"program": "cs", "changes": SWAP}).json()["id"]
    assert rid2 != rid
    out = c.post(f"/v1/requests/{rid2}/reject", headers=EDITOR).json()              # người soạn rút lại, không cần body
    assert out["status"] == "closed" and out["reviewer"] is None
    actions = [h["action"] for h in c.get(f"/v1/requests/{rid2}", headers=EDITOR).json()["history"]]
    assert actions == ["submit", "withdraw"]


def test_edit_syllabus_via_api(web):
    c, _ = web
    change = {"type": "edit", "course": "IT013IU", "field": "reading", "value": ["Sách A", "Sách B"], "official": True}
    pv = c.post("/v1/changes/preview", headers=EDITOR, json={"program": "cs", "changes": [change]}).json()
    assert pv["ok"] and len(pv["lines"]) == 1
    req = c.post("/v1/requests", headers=EDITOR, json={"program": "cs", "changes": [change]}).json()
    assert req["changes"] == [change]


def test_repo_failure_is_502_and_leaves_no_open_request(web, monkeypatch):
    c, _ = web
    repo = c.app.state.repo

    def boom(*a, **k):
        raise RepoError("GitHub trả 401")

    monkeypatch.setattr(repo, "propose", boom)
    r = c.post("/v1/requests", headers=EDITOR, json={"program": "cs", "changes": SWAP})
    assert r.status_code == 502 and "GitHub trả 401" in r.json()["detail"]
    assert c.get("/v1/requests", headers=EDITOR).json() == {"items": []}           # không để lại yêu cầu treo


def test_approver_cannot_approve_own_request(web):
    c, _ = web
    rid = c.post("/v1/requests", headers=APPROVER, json={"program": "cs", "changes": SWAP}).json()["id"]
    r = c.post(f"/v1/requests/{rid}/approve", headers=APPROVER)
    assert r.status_code == 403 and "không tự duyệt" in r.json()["detail"]
    assert c.post(f"/v1/requests/{rid}/approve", headers=as_user(ADMIN)).json()["status"] == "merged"


def test_portal_and_api_share_requests(web):
    """Yêu cầu gửi qua API hiện trên trang duyệt của cổng (người duyệt chưa có web mới vẫn duyệt được)."""
    from tests.test_portal import login

    c, _ = web
    rid = c.post("/v1/requests", headers=EDITOR, json={"program": "cs", "changes": SWAP}).json()["id"]
    approver = login(c.app, "duyet@hcmiu.edu.vn")
    assert f"#{rid}" in approver.get("/").text
    assert c.get("/v1/requests", headers=as_user(ADMIN)).json()["items"][0]["id"] == rid   # quản trị thấy mọi khoa


def test_docs_serve_contract_and_board_carries_relations(web):
    from tests.test_portal import login

    c, _ = web
    spec = c.get("/v1/openapi.json").json()                        # không cần token: chỉ là tài liệu
    assert spec["info"]["title"] == "Interactive Curriculum Release API" and "/v1/changes/preview" in spec["paths"]
    assert "swagger" in c.get("/v1/docs").text.lower()
    editor = login(c.app, "soan@hcmiu.edu.vn")
    page = editor.get("/nganh/cs").text
    assert "Giao diện mẫu" not in page and 'id="board-data"' in page     # cổng web là giao diện chính thức (19/12)
    board = c.get("/v1/programs/cs", headers=as_user("soan@hcmiu.edu.vn")).json()["board"]
    assert {"code": "IT069IU", "name": "Object-Oriented Programming", "type": "previous", "label": "học trước"} \
        in board["relations"]["IT013IU"]["before"]
    assert all(t["state"] in ("ok", "under", "over") for t in board["terms"])
