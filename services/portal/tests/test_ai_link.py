"""Cổng web gọi dịch vụ AI (giả bằng httpx.MockTransport): thông báo mẫu và hỏi đáp; AI tắt thì cổng vẫn chạy."""
import json

import httpx

from app.main import create_app
from tests.test_portal import env, login, request_id, setup_faculty  # noqa: F401  (env là fixture)


def fake_ai():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == "/v1/change/message":
            return httpx.Response(200, json={"subject": f"[{body['program']} {body['version']}] cho {body['audience']}",
                                             "text": f"{body['audience']}/{body['relation']}: " + "; ".join(body["changes"]),
                                             "source": "ai", "model_version": "fake", "notes": []})
        if request.url.path == "/v1/curriculum/ask":
            return httpx.Response(200, json={"answer": "IT013IU ở kỳ 4.", "courses": ["IT013IU"],
                                             "sources": [{"program": "CS", "version": "2026.8"}], "found": True,
                                             "source": "ai", "model_version": "fake"})
        return httpx.Response(404)

    return httpx.Client(base_url="http://ai.test", transport=httpx.MockTransport(handler)), calls


def test_sample_messages_and_ask(env):  # noqa: F811
    app, _ = env
    http, calls = fake_ai()
    app = create_app(app.state.cfg, app.state.repo, ai_http=http)
    setup_faculty(app)
    editor = login(app, "soan@hcmiu.edu.vn")
    page = editor.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3, "swap": "IT089IU"}).text
    rid = request_id(page)
    assert "Xem thông báo mẫu sẽ gửi" in editor.get(f"/yeu-cau/{rid}").text

    page = editor.get(f"/yeu-cau/{rid}/thong-bao?kenh=discord").text
    sent = [b for p, b in calls if p == "/v1/change/message"]
    assert [b["audience"] for b in sent][-1] == "dean" and sent[0]["audience"] == "student"
    assert all(b["channel"] == "discord" and b["risk"] == "trung bình" for b in sent)
    assert "IT017IU" in sent[0]["downstream"] and not any(c.startswith("Phát hành ") for c in sent[0]["changes"])
    assert "Viết bởi AI" in page and "IT013IU" in page

    assert "Hỏi đáp" in editor.get("/").text
    page = editor.post("/hoi-dap", data={"q": "IT013IU học kỳ mấy?", "program": "CS"}).text
    assert "IT013IU ở kỳ 4." in page and calls[-1] == ("/v1/curriculum/ask", {"question": "IT013IU học kỳ mấy?", "program": "CS"})


def test_portal_works_without_ai(env):  # noqa: F811
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@hcmiu.edu.vn")
    rid = request_id(editor.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3, "swap": "IT089IU"}).text)
    assert "Xem thông báo mẫu" not in editor.get(f"/yeu-cau/{rid}").text
    assert "Hỏi đáp" not in editor.get("/").text
    assert "Chưa bật dịch vụ AI" in editor.get(f"/yeu-cau/{rid}/thong-bao").text
