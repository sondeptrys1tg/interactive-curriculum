"""Hai người cùng ghi một lúc: không ai được nhận lỗi 500 "database is locked".

Nguyên nhân cũ: FastAPI lên lịch commit của `conn_dep` từ event loop. Một route `async def` chạy SQL ngay trên event loop
phải đợi khóa ghi của yêu cầu khác, mà yêu cầu đó lại đợi event loop rảnh để commit. Hai bên đợi nhau đến khi SQLite
hết thời gian chờ (5 giây)."""
import asyncio
import inspect
import threading

import httpx
from fastapi.routing import APIRoute

from app import db
from app.main import create_app
from tests.test_campaigns import fake_delivery
from tests.test_portal import env, login, setup_faculty  # noqa: F401  (env là fixture)


def test_two_writers_at_the_same_time(env, monkeypatch):  # noqa: F811
    app, _ = env
    http, store, _ = fake_delivery()
    app = create_app(app.state.cfg, app.state.repo, delivery_http=http)
    admin = setup_faculty(app)
    editor = login(app, "soan@truong.test")

    first_wrote, second_writing = threading.Event(), threading.Event()
    real_log = db.log

    def log(conn, actor, action, *args, **kwargs):
        if action == "campaign-create":
            second_writing.set()
            return real_log(conn, actor, action, *args, **kwargs)
        real_log(conn, actor, action, *args, **kwargs)     # đã giữ khóa ghi, chưa commit
        first_wrote.set()
        second_writing.wait(4)                             # chỉ xong khi người thứ hai bắt đầu ghi

    monkeypatch.setattr(db, "log", log)
    campaign = {"program": "cs", "title": "Giới thiệu CS", "audience": "group", "send_at_1": "2030-01-05T08:00",
                "title_1": "Ra mắt", "body_1": "Nội dung", "link_1": ""}

    async def run():
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with (httpx.AsyncClient(transport=transport, base_url="http://testserver", cookies=admin.cookies) as a,
                    httpx.AsyncClient(transport=transport, base_url="http://testserver", cookies=editor.cookies) as b):
            one = asyncio.create_task(a.post("/khoa/cntt/thanh-vien", data={"email": "moi@truong.test", "role": "editor"}))
            assert await asyncio.to_thread(first_wrote.wait, 10)
            two = asyncio.create_task(b.post("/khoa/cntt/chien-dich", data=campaign))
            return await asyncio.gather(one, two)

    one, two = asyncio.run(run())
    assert second_writing.is_set()
    assert (one.status_code, two.status_code) == (303, 303)
    assert len(store) == 1


def test_no_route_runs_sql_on_the_event_loop(env):  # noqa: F811
    """Route dùng `def` thường để FastAPI chạy trong threadpool. Cần đọc form thì dùng `form=Depends(form_dep)`."""
    app, _ = env
    found = [r.path for r in app.routes if isinstance(r, APIRoute) and inspect.iscoroutinefunction(r.endpoint)]
    assert found == []
