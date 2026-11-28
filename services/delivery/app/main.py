"""API của dịch vụ gửi thông báo.

    POST /events                    nhận sự kiện phát hành (CloudEvents 1.0, ký HMAC) → ghi outbox
    GET  /events/{id}               (quản trị) số tin theo kênh và trạng thái
    POST /events/{id}/retry         (quản trị) gửi lại các tin 'dead' của sự kiện
    GET  /deliveries                (quản trị) danh sách tin, địa chỉ được che
    POST /subscribers/import        (quản trị) nạp người nhận, giữ nguyên lựa chọn kênh của họ
    GET  /preferences?token=...     trang tự chọn kênh nhận tin;  POST /preferences lưu lựa chọn
    GET  /unsubscribe?token=...     hủy nhận tin
    GET  /sync                      (quản trị) trạng thái đồng bộ từng hệ thống đích (LMS, Pages) theo ngành
    GET  /sync/log                  (quản trị) nhật ký đồng bộ;  POST /sync/reconcile  đối soát ngay
    GET  /healthz, GET /metrics     kiểm tra sống, số liệu Prometheus

Chạy: uvicorn app.main:app --host 0.0.0.0 --port 8080
"""
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from html import escape
from urllib.parse import parse_qs

import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import db, messages, sync
from .config import Config
from .queue import GROUP, stream
from .security import SIGNATURE_HEADER, mask, same_token, verify

EVENT_TYPE = "org.interactive-curriculum.release.published"
TAG_RE = re.compile(r"^[a-z]+-\d{4}\.\d+$")
CHANNELS = ("email", "telegram", "teams")

cfg = Config()
state = {}


@asynccontextmanager
async def lifespan(_app):
    db.migrate(cfg.database_url)
    state["pool"] = ConnectionPool(cfg.database_url, min_size=1, max_size=10, open=True,
                                   kwargs={"row_factory": dict_row, "autocommit": True})
    state["redis"] = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    yield
    state["pool"].close()


app = FastAPI(title="Curriculum delivery service", lifespan=lifespan)


def pool():
    return state["pool"]


def admin(authorization: str | None = Header(default=None)):
    if not cfg.admin_token:
        raise HTTPException(403, "API quản trị đang tắt (chưa đặt ADMIN_TOKEN)")
    if not same_token(f"Bearer {cfg.admin_token}", authorization):
        raise HTTPException(401, "Sai hoặc thiếu token quản trị")


# ---------------------------------------------------------------- sự kiện phát hành


def parse_event(raw):
    try:
        ev = json.loads(raw)
    except ValueError as e:
        raise HTTPException(400, "Body không phải JSON") from e
    if not isinstance(ev, dict):
        raise HTTPException(400, "Sự kiện phải là object JSON")
    missing = [k for k in ("specversion", "id", "source", "type", "data") if k not in ev]
    if missing:
        raise HTTPException(400, f"Thiếu trường CloudEvents: {', '.join(missing)}")
    if ev["specversion"] != "1.0" or ev["type"] != EVENT_TYPE:
        raise HTTPException(400, f"Chỉ nhận CloudEvents 1.0, type {EVENT_TYPE}")
    data = ev["data"]
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) for k in ("program", "version", "tag")):
        raise HTTPException(400, "data phải có program, version, tag")
    if not TAG_RE.match(data["tag"]) or data["tag"] != f"{data['program']}-{data['version']}":
        raise HTTPException(400, "tag phải có dạng <ngành>-<phiên bản> và khớp program, version")
    return ev


@app.post("/events")
async def receive_event(request: Request):
    raw = await request.body()
    if not verify(cfg.secret, raw, request.headers.get(SIGNATURE_HEADER)):
        raise HTTPException(401, f"Sai chữ ký {SIGNATURE_HEADER}")
    ev = parse_event(raw)
    data = ev["data"]
    with pool().connection() as conn, conn.transaction():
        inserted = conn.execute(
            "INSERT INTO events (id, type, source, tag, data) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (id) DO NOTHING RETURNING id",
            (ev["id"], ev["type"], ev["source"], data["tag"], json.dumps(data))).fetchone()
        if not inserted:
            return JSONResponse({"event": ev["id"], "duplicate": True, "created": 0}, status_code=200)
        rows = conn.execute("SELECT * FROM subscribers").fetchall()
        msgs = messages.build(data, rows, cfg)
        # Một câu INSERT cho cả lô; trùng idem_key (cùng tag, kênh, người nhận) thì bỏ qua.
        cur = conn.execute(
            "INSERT INTO deliveries (event_id, idem_key, recipient, kind, channel, address, subject, body) "
            "SELECT %s, x.idem_key, x.recipient, x.kind, x.channel, x.address, x.subject, x.body "
            "FROM jsonb_to_recordset(%s::jsonb) AS x(idem_key text, recipient text, kind text, channel text, "
            "address text, subject text, body text) ON CONFLICT (idem_key) DO NOTHING",
            (ev["id"], json.dumps(msgs)))
        created = cur.rowcount
        synced = sync.desire(conn, data, cfg)   # trạng thái mong muốn của LMS, Pages: cùng giao dịch với outbox
    return JSONResponse({"event": ev["id"], "duplicate": False, "created": created, "skipped": len(msgs) - created,
                         "sync_targets": synced}, status_code=202)


@app.get("/events/{event_id}", dependencies=[Depends(admin)])
def event_status(event_id: str):
    with pool().connection() as conn:
        ev = conn.execute("SELECT id, tag, received_at FROM events WHERE id = %s", (event_id,)).fetchone()
        if not ev:
            raise HTTPException(404, "Không có sự kiện này")
        rows = conn.execute("SELECT channel, status, count(*) AS n, sum(attempts) AS attempts FROM deliveries "
                            "WHERE event_id = %s GROUP BY channel, status ORDER BY channel, status", (event_id,)).fetchall()
    by = {}
    for r in rows:
        by.setdefault(r["channel"], {})[r["status"]] = r["n"]
    total = sum(r["n"] for r in rows)
    done = sum(r["n"] for r in rows if r["status"] in ("sent", "dead"))
    return {"event": ev["id"], "tag": ev["tag"], "received_at": ev["received_at"].isoformat(), "total": total,
            "done": done == total, "attempts": sum(r["attempts"] or 0 for r in rows), "by_channel": by}


@app.post("/events/{event_id}/retry", dependencies=[Depends(admin)])
def retry_dead(event_id: str):
    with pool().connection() as conn:
        cur = conn.execute("UPDATE deliveries SET status = 'pending', attempts = 0, next_attempt_at = now(), "
                           "last_error = NULL, updated_at = now() WHERE event_id = %s AND status = 'dead'", (event_id,))
    return {"event": event_id, "requeued": cur.rowcount}


@app.get("/deliveries", dependencies=[Depends(admin)])
def list_deliveries(event: str | None = None, status: str | None = None, limit: int = 100):
    q = ("SELECT id, event_id, recipient, kind, channel, address, status, attempts, last_error, created_at, sent_at "
         "FROM deliveries WHERE true")
    args = []
    if event:
        q, args = q + " AND event_id = %s", args + [event]
    if status:
        q, args = q + " AND status = %s", args + [status]
    with pool().connection() as conn:
        rows = conn.execute(q + " ORDER BY id LIMIT %s", (*args, min(max(limit, 1), 1000))).fetchall()
    for r in rows:
        r["address"] = mask(r["address"]) if r["channel"] != "teams" else "webhook"
    return rows


# ---------------------------------------------------------------- đồng bộ hệ thống đích (G4)


@app.get("/sync", dependencies=[Depends(admin)])
def sync_status(program: str | None = None, target: str | None = None):
    q, args = ("SELECT target, program, tag, mode, expected_version, observed_version, status, attempts, applies, "
               "drift_count, last_error, desired_at, synced_at, last_checked_at, next_check_at, "
               "extract(epoch FROM synced_at - desired_at) AS converge_seconds FROM sync_targets WHERE true"), []
    if program:
        q, args = q + " AND program = %s", args + [program]
    if target:
        q, args = q + " AND target = %s", args + [target]
    with pool().connection() as conn:
        rows = conn.execute(q + " ORDER BY program, target", args).fetchall()
    for r in rows:
        for k in ("desired_at", "synced_at", "last_checked_at", "next_check_at"):
            r[k] = r[k].isoformat() if r[k] else None
        r["converge_seconds"] = round(float(r["converge_seconds"]), 1) if r["converge_seconds"] is not None else None
    return {"in_sync": all(r["status"] == "in_sync" for r in rows), "targets": rows}


@app.get("/sync/log", dependencies=[Depends(admin)])
def sync_log(program: str | None = None, limit: int = 50):
    q, args = "SELECT * FROM sync_log WHERE true", []
    if program:
        q, args = q + " AND program = %s", args + [program]
    with pool().connection() as conn:
        rows = conn.execute(q + " ORDER BY id DESC LIMIT %s", (*args, min(max(limit, 1), 500))).fetchall()
    for r in rows:
        r["at"] = r["at"].isoformat()
    return rows


@app.post("/sync/reconcile", dependencies=[Depends(admin)])
def sync_now(program: str | None = None, target: str | None = None):
    """Đối soát ngay, không chờ lịch (ví dụ vừa sửa LMS xong). Không đổi phiên bản mong muốn."""
    q, args = "UPDATE sync_targets SET next_check_at = now() WHERE true", []
    if program:
        q, args = q + " AND program = %s", args + [program]
    if target:
        q, args = q + " AND target = %s", args + [target]
    with pool().connection() as conn:
        cur = conn.execute(q, args)
    return {"scheduled": cur.rowcount}


# ---------------------------------------------------------------- người nhận


def _person(p, kind):
    if not p.get("id") or not p.get("name"):
        raise HTTPException(400, f"Người nhận thiếu id hoặc name: {p}")
    courses = p.get("plan", []) if kind == "student" else p.get("courses", [])
    return (p["id"], kind, p["name"], p.get("email"), p.get("program") if kind == "student" else None,
            list(courses), str(p["telegram_chat_id"]) if p.get("telegram_chat_id") else None, secrets.token_urlsafe(24))


@app.post("/subscribers/import", dependencies=[Depends(admin)])
async def import_subscribers(request: Request):
    """Body: JSON cùng dạng subscribers.yaml ({students: [...], teachers: [...]}).
    Cập nhật tên, email, ngành, môn; giữ nguyên kênh đã chọn, trạng thái hủy và token của người cũ."""
    body = await request.json()
    rows = [_person(p, "student") for p in body.get("students", [])] + \
           [_person(p, "teacher") for p in body.get("teachers", [])]
    with pool().connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO subscribers (id, kind, name, email, program, courses, telegram_chat_id, token) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET kind = EXCLUDED.kind, "
            "name = EXCLUDED.name, email = EXCLUDED.email, program = EXCLUDED.program, courses = EXCLUDED.courses, "
            "telegram_chat_id = COALESCE(EXCLUDED.telegram_chat_id, subscribers.telegram_chat_id), updated_at = now()",
            rows)
    return {"upserted": len(rows)}


PAGE = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:560px;margin:40px auto;padding:0 16px;color:#1d2433}}
label{{display:block;margin:10px 0}}button{{padding:8px 16px}}.muted{{color:#5d6678}}</style></head>
<body><h1>{title}</h1>{body}</body></html>"""


def _by_token(conn, token):
    row = conn.execute("SELECT * FROM subscribers WHERE token = %s", (token or "",)).fetchone()
    if not row:
        raise HTTPException(404, "Link không hợp lệ hoặc đã hết hạn")
    return row


def _form(row, note=""):
    checks = []
    for ch, label, ok in (("email", f"Email ({mask(row['email'] or '')})", bool(row["email"])),
                          ("telegram", "Telegram (tin riêng)", bool(row["telegram_chat_id"]))):
        if ok:
            checked = " checked" if ch in row["channels"] else ""
            checks.append(f"<label><input type=checkbox name={ch}{checked}> {escape(label)}</label>")
    active = " checked" if row["active"] else ""
    body = (f"<p>Xin chào {escape(row['name'])}. Chọn kênh nhận thông báo khi chương trình đào tạo thay đổi.</p>"
            f"{note}<form method=post action=preferences><input type=hidden name=token value=\"{escape(row['token'])}\">"
            f"<label><input type=checkbox name=active{active}> Nhận thông báo</label>{''.join(checks)}"
            "<button>Lưu</button></form>")
    return HTMLResponse(PAGE.format(title="Nhận thông báo chương trình đào tạo", body=body))


@app.get("/preferences")
def preferences(token: str = ""):
    with pool().connection() as conn:
        return _form(_by_token(conn, token))


@app.post("/preferences")
async def save_preferences(request: Request):
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    channels = [ch for ch in ("email", "telegram") if form.get(ch) == "on"]
    with pool().connection() as conn:
        row = _by_token(conn, form.get("token"))
        row = conn.execute("UPDATE subscribers SET channels = %s, active = %s, updated_at = now() WHERE id = %s "
                           "RETURNING *", (channels, form.get("active") == "on", row["id"])).fetchone()
    return _form(row, "<p class=muted>Đã lưu.</p>")


@app.get("/unsubscribe")
def unsubscribe(token: str = ""):
    with pool().connection() as conn:
        row = _by_token(conn, token)
        conn.execute("UPDATE subscribers SET active = false, updated_at = now() WHERE id = %s", (row["id"],))
    body = (f"<p>Đã hủy nhận thông báo cho {escape(row['name'])}.</p>"
            f"<p><a href=\"preferences?token={escape(row['token'])}\">Nhận lại thông báo</a></p>")
    return HTMLResponse(PAGE.format(title="Đã hủy nhận thông báo", body=body))


# ---------------------------------------------------------------- vận hành


@app.get("/healthz")
def healthz():
    try:
        with pool().connection() as conn:
            conn.execute("SELECT 1")
        state["redis"].ping()
    except Exception as e:  # noqa: BLE001  (healthz báo mọi lỗi phụ thuộc là 503)
        return JSONResponse({"ok": False, "error": type(e).__name__}, status_code=503)
    return {"ok": True}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    """Số liệu tính từ Postgres (trạng thái thật) và Redis (độ dài hàng đợi)."""
    out = []

    def metric(name, help_, kind, samples):
        out.append(f"# HELP {name} {help_}\n# TYPE {name} {kind}")
        for labels, value in samples:
            lab = ",".join(f'{k}="{v}"' for k, v in labels.items())
            out.append(f"{name}{{{lab}}} {value}" if lab else f"{name} {value}")

    with pool().connection() as conn:
        rows = conn.execute("SELECT channel, status, count(*) AS n, coalesce(sum(attempts), 0) AS a "
                            "FROM deliveries GROUP BY channel, status").fetchall()
        lat = conn.execute(
            "SELECT channel, percentile_cont(0.5) WITHIN GROUP (ORDER BY s) AS p50, "
            "percentile_cont(0.95) WITHIN GROUP (ORDER BY s) AS p95 FROM "
            "(SELECT channel, extract(epoch FROM sent_at - created_at) AS s FROM deliveries "
            " WHERE status = 'sent' AND sent_at > now() - interval '1 day') t GROUP BY channel").fetchall()
        events = conn.execute("SELECT count(*) AS n FROM events").fetchone()["n"]
        targets = conn.execute("SELECT target, program, status, drift_count, "
                               "extract(epoch FROM synced_at - desired_at) AS converge, "
                               "extract(epoch FROM now() - desired_at) AS age FROM sync_targets").fetchall()
    metric("delivery_messages", "Số tin theo kênh và trạng thái", "gauge",
           [({"channel": r["channel"], "status": r["status"]}, r["n"]) for r in rows])
    metric("delivery_attempts", "Tổng số lần thử gửi", "gauge",
           [({"channel": r["channel"], "status": r["status"]}, r["a"]) for r in rows])
    metric("delivery_latency_seconds", "Thời gian từ lúc nhận sự kiện tới lúc gửi xong (24 giờ qua)", "gauge",
           [({"channel": r["channel"], "quantile": q}, round(r[k], 3)) for r in lat for q, k in (("0.5", "p50"), ("0.95", "p95"))])
    metric("delivery_events", "Số sự kiện phát hành đã nhận", "gauge", [({}, events)])
    queue = []
    for ch in CHANNELS:
        try:
            info = state["redis"].xpending(stream(ch), GROUP)
            queue.append(({"channel": ch}, info["pending"]))
        except redis.ResponseError:
            queue.append(({"channel": ch}, 0))
    metric("delivery_queue_unacked", "Tin worker đã nhận nhưng chưa xong", "gauge", queue)
    status_count = {}
    for t in targets:
        key = (t["target"], t["status"])
        status_count[key] = status_count.get(key, 0) + 1
    metric("delivery_sync_targets", "Số cặp (đích, ngành) theo trạng thái đồng bộ", "gauge",
           [({"target": k[0], "status": k[1]}, n) for k, n in sorted(status_count.items())])
    metric("delivery_sync_drift", "Số lần đích tự lệch sau khi đã khớp (phiên bản hiện tại)", "gauge",
           [({"target": t["target"], "program": t["program"]}, t["drift_count"]) for t in targets])
    metric("delivery_sync_lag_seconds", "Đích chưa khớp: số giây từ lúc có phiên bản mới; đã khớp: thời gian hội tụ", "gauge",
           [({"target": t["target"], "program": t["program"]},
             round(float(t["converge"] if t["converge"] is not None else t["age"]), 1)) for t in targets])
    metric("delivery_scrape_timestamp_seconds", "Thời điểm lấy số liệu", "gauge", [({}, int(time.time()))])
    return "\n".join(out) + "\n"
