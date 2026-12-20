"""Chiến dịch nội dung trên cổng web (ADR 0023): gợi ý bài, chặn chỗ trống, người tạo không tự duyệt, hủy.
Delivery Service giả bằng httpx.MockTransport."""
import json
from datetime import datetime

import httpx

from app import campaigns
from app import curriculum as cur
from app.main import create_app
from tests.test_portal import ROOT, env, login, setup_faculty  # noqa: F401  (env là fixture)


def fake_delivery():
    store, calls = {}, []

    def handler(request):
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if request.method == "PUT" and path.endswith("/programs"):
            return httpx.Response(200, json={"programs": body["programs"]})
        if request.method == "POST" and path == "/campaigns":
            cid = len(store) + 1
            store[cid] = {"id": cid, "faculty": body["faculty"], "program": body["program"], "title": body["title"],
                          "audience": body["audience"], "status": "draft", "created_by": body["actor"],
                          "approved_by": None, "cancelled_by": None,
                          "posts": [{"seq": i, "send_at": p["send_at"] + ":00+07:00", "title": p["title"], "body": p["body"],
                                     "link": p["link"], "status": "waiting", "messages": None, "deliveries": {}}
                                    for i, p in enumerate(body["posts"], 1)]}
            return httpx.Response(201, json=store[cid])
        if request.method == "GET" and path == "/campaigns":
            return httpx.Response(200, json={"campaigns": [{**c, "post_count": len(c["posts"]), "released_count": 0,
                                                            "next_at": c["posts"][0]["send_at"]} for c in store.values()]})
        if not path.startswith("/campaigns/"):
            return httpx.Response(404, json={"detail": "không có"})
        cid = int(path.split("/")[2])
        c = store.get(cid)
        if c is None:
            return httpx.Response(404, json={"detail": "Không có chiến dịch này"})
        if request.method == "GET":
            return httpx.Response(200, json=c)
        if path.endswith("/approve"):
            if body["actor"] == c["created_by"]:
                return httpx.Response(409, json={"detail": "Người duyệt phải khác người soạn"})
            c.update(status="scheduled", approved_by=body["actor"])
            return httpx.Response(200, json=c)
        if path.endswith("/cancel"):
            n = sum(p["status"] == "waiting" for p in c["posts"])
            for p in c["posts"]:
                p["status"] = "cancelled"
            c.update(status="cancelled", cancelled_by=body["actor"])
            return httpx.Response(200, json={**c, "cancelled_posts": n})
        return httpx.Response(404, json={"detail": "không có"})

    http = httpx.Client(base_url="http://delivery.test", transport=httpx.MockTransport(handler))
    return http, store, calls


def test_suggest_uses_real_curriculum_data():
    board = cur.board(ROOT / "curriculum" / "data", "cs")
    posts = campaigns.suggest(board, datetime.fromisoformat("2027-01-05T08:00"), 7, 5)
    assert [p["send_at"] for p in posts] == ["2027-01-05T08:00", "2027-01-12T08:00", "2027-01-19T08:00",
                                             "2027-01-26T08:00", "2027-02-02T08:00"]
    assert board["version"] in posts[0]["title"]
    first_term = next(c["code"] for c in board["terms"][0]["cards"] if not c.get("slot"))
    assert first_term in posts[1]["body"]                      # "Năm nhất học gì?" liệt kê môn thật
    assert campaigns.unfilled(posts) == [3, 5]                 # "môn hot nhất", "việc làm": khoa tự viết
    assert len(campaigns.suggest(board, datetime.fromisoformat("2027-01-05"), 7, 99)) == campaigns.MAX_POSTS


def test_posts_from_form_drops_empty_posts():
    form = {"send_at_1": "2027-01-05T08:00", "title_1": "A", "body_1": "x\r\ny", "link_1": "",
            "send_at_2": "2027-01-12T08:00", "title_2": "", "body_2": "  ",
            "send_at_3": "2027-01-19T08:00", "title_3": "C", "body_3": "z", "link_3": "https://a"}
    assert campaigns.posts_from_form(form) == [
        {"send_at": "2027-01-05T08:00", "title": "A", "body": "x\ny", "link": ""},
        {"send_at": "2027-01-19T08:00", "title": "C", "body": "z", "link": "https://a"}]


def test_vntime():
    assert campaigns.vntime("2027-01-05T01:00:00+00:00") == "05/01/2027 08:00"


def test_editor_creates_other_approver_approves(env):  # noqa: F811
    app, _ = env
    http, store, calls = fake_delivery()
    app = create_app(app.state.cfg, app.state.repo, delivery_http=http)
    setup_faculty(app)

    editor = login(app, "soan@hcmiu.edu.vn")
    assert "Chiến dịch nội dung" in editor.get("/khoa/cntt").text
    page = editor.get("/khoa/cntt/chien-dich/moi?program=cs&start=2027-01-05T08:00&every=7&count=4").text
    assert "Năm nhất học gì?" in page and 'value="2027-01-26T08:00"' in page

    form = {"program": "cs", "title": "Giới thiệu CS", "audience": ["group", "followers"],
            "send_at_1": "2027-01-05T08:00", "title_1": "Ra mắt", "body_1": "Nội dung",
            "send_at_2": "2027-01-12T08:00", "title_2": "Môn hot", "body_2": "[Khoa điền: tên môn]"}
    r = editor.post("/khoa/cntt/chien-dich", data=form)
    assert r.status_code == 400 and "Còn chỗ trống chưa điền ở bài 2" in r.text and not store
    form["body_2"] = "Học máy"
    r = editor.post("/khoa/cntt/chien-dich", data=form, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/khoa/cntt/chien-dich/1"
    sent = next(c for c in calls if c[1] == "/campaigns")[2]
    assert sent["faculty"] == "cntt" and sent["actor"] == "soan@hcmiu.edu.vn" and len(sent["posts"]) == 2
    assert sent["audience"] == ["group", "followers"]
    r = editor.post("/khoa/cntt/chien-dich", data={**form, "program": "ce"})
    assert r.status_code == 403                                  # ngành không thuộc khoa

    page = editor.get("/khoa/cntt/chien-dich/1").text
    assert "Chờ duyệt" in page and "Duyệt và lên lịch" not in page and "05/01/2027 08:00" in page
    assert editor.post("/khoa/cntt/chien-dich/1/duyet").status_code == 403    # người soạn không có quyền duyệt

    approver = login(app, "duyet@hcmiu.edu.vn")
    assert "Duyệt và lên lịch" in approver.get("/khoa/cntt/chien-dich/1").text
    page = approver.post("/khoa/cntt/chien-dich/1/duyet", follow_redirects=True).text
    assert "Đã duyệt" in page and store[1]["approved_by"] == "duyet@hcmiu.edu.vn"
    assert "Giới thiệu CS" in approver.get("/khoa/cntt/chien-dich").text

    page = editor.post("/khoa/cntt/chien-dich/1/huy", follow_redirects=True).text
    assert "Đã hủy 2 bài" in page and store[1]["status"] == "cancelled"
    assert "campaign-approve" in approver.get("/khoa/cntt").text


def test_other_faculty_cannot_see_campaign(env):  # noqa: F811
    app, _ = env
    http, store, _ = fake_delivery()
    app = create_app(app.state.cfg, app.state.repo, delivery_http=http)
    setup_faculty(app)
    store[1] = {"id": 1, "faculty": "khac", "posts": [], "status": "draft"}
    assert login(app, "soan@hcmiu.edu.vn").get("/khoa/cntt/chien-dich/1").status_code == 404
    assert login(app, "nguoi-la@hcmiu.edu.vn").get("/khoa/cntt/chien-dich").status_code == 403
