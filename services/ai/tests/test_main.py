from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_review_ok():
    r = client.post("/v1/plan/review", json={"program": "CS", "plan": [{"term": 1, "courses": ["IT101"]}]})
    assert r.status_code == 200
    assert r.json()["comments"][0]["severity"] == "info"


def test_review_warns_on_overloaded_term():
    courses = [f"IT{n}" for n in range(101, 108)]
    r = client.post("/v1/plan/review", json={"program": "IT", "plan": [{"term": 2, "courses": courses}]})
    assert r.json()["comments"][0] == {
        "course": None, "term": 2, "severity": "warning", "message": "Kỳ 2 có 7 môn, có thể quá tải.",
    }


def test_rejects_unknown_program():
    r = client.post("/v1/plan/review", json={"program": "XX", "plan": []})
    assert r.status_code == 422
