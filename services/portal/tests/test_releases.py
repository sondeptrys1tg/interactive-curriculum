"""Trang Trạng thái phát hành: giờ gửi/duyệt, ghép với Delivery Service, quyền xem, CSV, nâng cấp DB cũ."""
import csv
import io
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import create_engine, select, text

from app import db, releases
from app.main import create_app
from tests.test_portal import ADMIN, env, login, request_id, setup_faculty  # noqa: F401  (env là fixture)

T = datetime(2027, 1, 2, 1, 0, tzinfo=UTC)


def at(minutes):
    return T + timedelta(minutes=minutes)


def req(**over):
    return {"id": 7, "program": "cs", "release": {"version": "2026.9"}, "first_submitted_at": at(-60),
            "submitted_at": at(0), "approved_at": at(10), **over}


def sent(channels=(), targets=(), tag="cs-2026.9"):
    program, version = tag.split("-")
    return {"tag": tag, "program": program, "version": version, "received_at": at(14).isoformat(), "digest": 0,
            "channels": [{"channel": c, "total": n, "sent": ok, "dead": dead, "waiting": n - ok - dead,
                          "first_sent_at": at(14).isoformat(), "last_sent_at": at(m).isoformat() if ok else None}
                         for c, n, ok, dead, m in channels],
            "targets": [{"target": t, "status": s, "synced_at": at(m).isoformat() if m else None,
                         "observed_version": None, "last_error": e} for t, s, m, e in targets]}


def test_times_of_each_stage():
    [r] = releases.build([req()], [sent([("email", 3, 3, 0, 15)], [("lms", "in_sync", 20, None)])])
    assert r["state"] == "done"
    assert (r["approve"], r["publish"], r["distribute"], r["total"]) == (600, 240, 360, 80 * 60)
    k = releases.summary([r])
    assert k["total"] == {"median": 80 * 60, "n": 1} and k["errors"] == 0


@pytest.mark.parametrize("channels,targets,state", [
    ([("email", 3, 1, 0, 15)], [], "running"),
    ([("email", 3, 1, 1, 15)], [], "error"),
    ([("email", 3, 3, 0, 15)], [("lms", "failing", None, "HTTP 503")], "error"),
    ([("email", 3, 3, 0, 15)], [("pages", "waiting", None, "chờ")], "running"),
    ([("email", 3, 3, 0, 15)], [("lms", "skipped", None, None)], "superseded"),
    ([], [], "empty"),
])
def test_no_delivered_time_until_everything_arrived(channels, targets, state):
    [r] = releases.build([req()], [sent(channels, targets)])
    assert r["state"] == state and r["delivered"] is None and r["total"] is None


def test_target_failing_after_it_arrived_keeps_the_measured_time():
    [r] = releases.build([req()], [sent([("email", 3, 3, 0, 15)], [("lms", "failing", 20, "HTTP 503")])])
    assert r["state"] == "error" and r["cells"]["lms"]["text"] == "Đã tới, nay đang lỗi" and r["distribute"] == 360


def test_releases_only_on_one_side():
    rows = releases.build([req()], [sent([("email", 1, 1, 0, 15)], tag="ce-2026.3")])
    ce, cs = rows
    assert ce["request"] is None and ce["approve"] is None and ce["distribute"] == 60
    assert cs["state"] == "none" and cs["approve"] == 600
    assert releases.build([req()], [], known=False)[0]["state"] == "unknown"   # dịch vụ lỗi: không nói "chưa phân phối"
    assert releases.build([req(release=None)], []) == []                       # duyệt mà không phát hành


def test_duration_text():
    assert [releases.duration(s) for s in (None, 0, 59, 90, 3600, 11100, 86399, 180000)] == \
        ["–", "0 giây", "59 giây", "2 phút", "1 giờ", "3 giờ 5 phút", "1 ngày", "2 ngày 2 giờ"]


def delivery(answer, calls):
    def handler(request):
        calls.append(str(request.url))
        if request.url.path == "/releases":
            return answer()
        return httpx.Response(200, json={"programs": []})
    return httpx.Client(base_url="http://delivery.test", transport=httpx.MockTransport(handler),
                        headers={"Authorization": "Bearer t"})


def release_cs(app):
    """Soạn, gửi, bị trả lại, gửi lại, duyệt một bản phát hành của cs. Trả về (người soạn, số yêu cầu)."""
    editor, approver = login(app, "soan@truong.test"), login(app, "duyet@truong.test")
    rid = request_id(editor.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3, "swap": "IT089IU"}).text)
    form = {"reason": "Đổi chỗ", "release_form": "1", "enabled": "on", "version": "2099.1"}
    editor.post(f"/yeu-cau/{rid}/gui", data=form)
    approver.post(f"/yeu-cau/{rid}/tra-lai", data={"note": "xem lại"})
    editor.post(f"/yeu-cau/{rid}/gui", data=form)
    approver.post(f"/yeu-cau/{rid}/duyet")
    return editor, rid


def test_page_csv_and_access(env):  # noqa: F811
    app, _ = env
    calls, down = [], []

    def answer():
        if down:
            return httpx.Response(500, json={"detail": "hỏng"})
        now = db.now().isoformat()
        d = sent([("email", 2, 2, 0, 15)], [("lms", "failing", None, 'HTTP 503 "x"<b>')], tag="cs-2099.1")
        d["received_at"] = d["channels"][0]["last_sent_at"] = now
        return httpx.Response(200, json={"releases": [d]})
    app = create_app(app.state.cfg, app.state.repo, delivery_http=delivery(answer, calls))
    setup_faculty(app)
    editor, rid = release_cs(app)
    with app.state.engine.connect() as conn:
        row = conn.execute(select(db.requests).where(db.requests.c.id == rid)).mappings().first()
    assert row["status"] == "merged" and row["first_submitted_at"] < row["submitted_at"] < row["approved_at"]

    page = editor.get("/phat-hanh").text
    assert "cs-2099.1" in page and "Đã gửi 2/2" in page and "Lỗi, đang thử lại" in page and "Có lỗi" in page
    assert f'href="/yeu-cau/{rid}"' in page and "&lt;b&gt;" in page and '"x"<b>' not in page
    assert "programs=cs&" in calls[-1]
    assert "/phat-hanh?nganh=cs" in editor.get(f"/yeu-cau/{rid}").text
    editor.get("/phat-hanh?nganh=ds")                       # ngành khoa khác: bỏ qua bộ lọc, không hỏi thay
    assert "ds" not in calls[-1]

    body = editor.get("/phat-hanh.csv").content.decode("utf-8-sig")
    [line] = csv.DictReader(io.StringIO(body))
    assert line["tag"] == "cs-2099.1" and line["state"] == "error" and float(line["approve_seconds"]) >= 0
    assert line["submitted_at"].endswith("+00:00") and "@" not in body

    n = len(calls)
    stranger = login(app, "la@truong.test")                 # chưa thuộc khoa nào: không thấy gì, không gọi dịch vụ
    assert "cs-2099.1" not in stranger.get("/phat-hanh").text and len(calls) == n

    down.append(1)
    page = editor.get("/phat-hanh").text
    assert "hỏng" in page and "cs-2099.1" in page and "Chưa rõ" in page
    assert editor.get("/phat-hanh.csv").status_code == 502


def test_page_without_delivery_service(env):  # noqa: F811
    app, _ = env
    setup_faculty(app)
    editor, _rid = release_cs(app)
    page = editor.get("/phat-hanh").text
    assert "cs-2099.1" in page and "DELIVERY_URL" in page and "Chưa rõ" in page
    assert editor.get("/phat-hanh.csv").status_code == 200


def test_old_database_gets_times_from_audit(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    old = create_engine(url)
    db.meta.create_all(old)
    with old.begin() as conn:
        conn.execute(db.faculties.insert().values(slug="k", name="K", status="active"))
        for i in (1, 12):
            conn.execute(db.requests.insert().values(id=i, faculty="k", program="cs", author="a@t", status="merged", updated_at=at(99)))
        for minutes, action, detail in ((0, "submit", "#1 gửi duyệt: a"), (5, "reject", "#1 trả lại: b"),
                                        (20, "submit", "#1 gửi duyệt: a"), (30, "approve", "#1 duyệt và phát hành"),
                                        (40, "submit", "#12 gửi duyệt: c")):
            conn.execute(db.audit.insert().values(at=at(minutes), actor="a@t", action=action, detail=detail, faculty="k"))
        for c in db.TIMES:
            conn.execute(text(f"ALTER TABLE requests DROP COLUMN {c}"))
    old.dispose()
    for _ in range(2):                                      # khởi động lại lần nữa không đổi gì
        engine = db.make_engine(url)
        with engine.connect() as conn:
            rows = {r["id"]: r for r in conn.execute(select(db.requests)).mappings()}
        assert [releases.when(rows[1][c]) for c in db.TIMES] == [at(0), at(20), at(30)]
        assert [releases.when(rows[12][c]) for c in db.TIMES] == [at(40), at(40), None]
        assert releases.when(rows[1]["updated_at"]) == at(99)
        engine.dispose()
