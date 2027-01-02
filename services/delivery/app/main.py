"""API của dịch vụ gửi thông báo.

    POST /events                    nhận sự kiện phát hành (CloudEvents 1.0, ký HMAC) → ghi outbox
    GET  /events/{id}               (quản trị) số tin theo kênh và trạng thái
    POST /events/{id}/retry         (quản trị) gửi lại các tin 'dead' của sự kiện
    GET  /releases?programs=cs,ce   (quản trị, cổng web gọi) mỗi bản phát hành đã tới kênh, hệ thống đích nào, lúc nào
    GET  /deliveries                (quản trị) danh sách tin, địa chỉ được che
    POST /subscribers/import        (quản trị) nạp người nhận, giữ nguyên lựa chọn kênh của họ
    GET  /subscribe                 trang tự đăng ký (ai cũng vào được);  POST /subscribe gửi thư xác nhận
    GET  /confirm?token=...         trang xác nhận (nút bấm);  POST /confirm xác nhận
    GET  /preferences?token=...     trang tự chọn kênh, chủ đề, tần suất;  POST /preferences lưu lựa chọn
    GET  /unsubscribe?token=...     hủy nhận tin;  POST /unsubscribe  hủy một chạm (RFC 8058, nút của Gmail/Outlook)
    POST /digest/run                (quản trị) gom bản tin tuần ngay, không chờ lịch
    POST /campaigns                 (quản trị, cổng web gọi) tạo chiến dịch nội dung: nhiều bài, mỗi bài một giờ đăng
    GET  /campaigns, /campaigns/{id}                (quản trị) danh sách, chi tiết từng bài và số tin đã gửi
    POST /campaigns/{id}/approve    (quản trị) duyệt (người duyệt khác người soạn);  POST /campaigns/{id}/cancel  hủy
    POST /campaigns/run             (quản trị) đăng ngay các bài đã tới giờ, không chờ lịch
    PUT  /faculties/{khoa}/programs                 (quản trị, cổng web gọi) ngành thuộc khoa
    GET  /faculties/{khoa}/channels                 (quản trị) tài khoản kênh của khoa, dạng che
    PUT  /faculties/{khoa}/channels/{kênh}          (quản trị) khoa kết nối hoặc thay tài khoản kênh
    DELETE /faculties/{khoa}/channels/{kênh}        (quản trị) ngắt kết nối
    POST /faculties/{khoa}/channels/{kênh}/test     (quản trị) gửi thử một tin, không qua outbox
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
from datetime import UTC, datetime
from html import escape
from urllib.parse import parse_qs

import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import accounts as acc
from . import campaign, db, digest, hardening, messages, pages, releases, sync
from .channels import SENDERS, AuthError, PermanentError, RetryLater
from .config import Config
from .crypto import KeyError_, aad_for
from .queue import GROUP, stream
from .security import SIGNATURE_HEADER, mask, same_token

EVENT_TYPE = "org.interactive-curriculum.release.published"
TAG_RE = re.compile(r"^[a-z]+-\d{4}\.\d+$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CHANNELS = acc.CHANNELS

cfg = Config()
state = {}


@asynccontextmanager
async def lifespan(_app):
    db.migrate(cfg.database_url)
    state["pool"] = ConnectionPool(cfg.database_url, min_size=1, max_size=10, open=True,
                                   kwargs={"row_factory": dict_row, "autocommit": True})
    state["redis"] = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    hardening.check_config(cfg)          # phần S: công tắc bật mà app/hardening.py chưa có code thì dừng ngay
    state["box"] = acc.make_box(cfg)     # sai CHANNEL_SECRET_KEY thì không khởi động, báo rõ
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
    if not hardening.check_signature(cfg, raw, request.headers):
        want = SIGNATURE_HEADER if cfg.signature_mode == hardening.V1 else hardening.V2_HEADER
        raise HTTPException(401, f"Sai chữ ký {want}" + ("" if cfg.signature_mode == hardening.V1 else
                                                         " (hoặc lệch giờ quá SIGNATURE_TOLERANCE_SECONDS)"))
    ev = parse_event(raw)
    data = ev["data"]
    with pool().connection() as conn, conn.transaction():
        inserted = conn.execute(
            "INSERT INTO events (id, type, source, tag, data) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (id) DO NOTHING RETURNING id",
            (ev["id"], ev["type"], ev["source"], data["tag"], json.dumps(data))).fetchone()
        if not inserted:
            return JSONResponse({"event": ev["id"], "duplicate": True, "created": 0}, status_code=200)
        # Chọn trước trong SQL (messages.candidates): 10.000 người nhưng chỉ vài nghìn có thể liên quan tới sự kiện.
        where, params = messages.candidates(data)
        rows = conn.execute(f"SELECT * FROM subscribers WHERE {where}", params).fetchall()  # nosec B608
        faculty = acc.faculty_of(conn, data["program"])
        accounts = {}
        for ch in CHANNELS:
            try:
                a = acc.resolve(conn, state["box"], cfg, faculty, ch)
            except KeyError_:
                a = None
            if a:
                accounts[ch] = a.config
        planned = messages.plan(data, rows, cfg, accounts)
        msgs = planned["messages"]
        for m in msgs:
            m["faculty"] = faculty
        # Một câu INSERT cho cả lô; trùng idem_key (cùng tag, kênh, người nhận) thì bỏ qua.
        cur = conn.execute(
            "INSERT INTO deliveries (event_id, idem_key, recipient, kind, channel, address, subject, body, faculty, "
            "unsubscribe_url, priority) SELECT %s, x.idem_key, x.recipient, x.kind, x.channel, x.address, x.subject, "
            "x.body, x.faculty, x.unsubscribe_url, x.priority FROM jsonb_to_recordset(%s::jsonb) AS x(idem_key text, "
            "recipient text, kind text, channel text, address text, subject text, body text, faculty text, "
            "unsubscribe_url text, priority smallint) ON CONFLICT (idem_key) DO NOTHING",
            (ev["id"], json.dumps(msgs)))
        created = cur.rowcount
        # Người chọn gộp tuần: một mục bản tin, gom vào thứ Hai (app/digest.py).
        cur = conn.execute(
            "INSERT INTO digest_items (subscriber_id, event_id, tag, relation, subject, lines) "
            "SELECT x.subscriber_id, %s, %s, x.relation, x.subject, x.lines FROM jsonb_to_recordset(%s::jsonb) "
            "AS x(subscriber_id text, relation text, subject text, lines jsonb) ON CONFLICT DO NOTHING",
            (ev["id"], data["tag"], json.dumps(planned["digest"])))
        digested = cur.rowcount
        synced = sync.desire(conn, data, cfg)   # trạng thái mong muốn của LMS, Pages: cùng giao dịch với outbox
    return JSONResponse({"event": ev["id"], "duplicate": False, "created": created, "skipped": len(msgs) - created,
                         "digest": digested, "unavailable_channels": planned["skipped"], "faculty": faculty,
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


@app.get("/releases", dependencies=[Depends(admin)])
def list_releases(programs: str | None = None, limit: int = 50):
    """programs: danh sách ngành cách nhau dấu phẩy. Không gửi tham số = mọi ngành; gửi rỗng = không ngành nào."""
    wanted = None if programs is None else [p.strip().lower() for p in programs.split(",") if p.strip()]
    with pool().connection() as conn:
        return {"releases": releases.load(conn, wanted, min(max(limit, 1), 200))}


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
    mode, freq = p.get("mode", "affected"), p.get("frequency", "now")
    if mode not in pages.MODES or freq not in pages.FREQS:
        raise HTTPException(400, f"mode/frequency không hợp lệ: {p['id']}")
    channels = [c for c in p.get("channels", ["email"]) if c in acc.PERSONAL]

    def opt(k):
        return str(p[k]) if p.get(k) else None
    return (p["id"], kind, p["name"], p.get("email"), p.get("program") if kind == "student" else None,
            list(courses), opt("telegram_chat_id"), secrets.token_urlsafe(24),
            [x.lower() for x in p.get("programs", [])], mode, freq, opt("zalo_user_id"), opt("messenger_psid"), channels)


@app.post("/subscribers/import", dependencies=[Depends(admin)])
async def import_subscribers(request: Request):
    """Body: JSON cùng dạng subscribers.yaml ({students: [...], teachers: [...], followers: [...]}).
    Người do quản trị nạp coi như đã xác nhận. Cập nhật tên, email, ngành, môn, địa chỉ Zalo/Messenger/Telegram;
    giữ nguyên những gì người nhận TỰ chọn: kênh, chủ đề, tần suất, trạng thái hủy, token."""
    body = await request.json()
    rows = [_person(p, "student") for p in body.get("students", [])] + \
           [_person(p, "teacher") for p in body.get("teachers", [])] + \
           [_person(p, "follower") for p in body.get("followers", [])]
    with pool().connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO subscribers (id, kind, name, email, program, courses, telegram_chat_id, token, programs, mode, "
            "frequency, zalo_user_id, messenger_psid, channels, confirmed, source) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, 'import') "
            "ON CONFLICT (id) DO UPDATE SET kind = EXCLUDED.kind, "
            "name = EXCLUDED.name, email = EXCLUDED.email, program = EXCLUDED.program, courses = EXCLUDED.courses, "
            "telegram_chat_id = COALESCE(EXCLUDED.telegram_chat_id, subscribers.telegram_chat_id), "
            "zalo_user_id = COALESCE(EXCLUDED.zalo_user_id, subscribers.zalo_user_id), "
            "messenger_psid = COALESCE(EXCLUDED.messenger_psid, subscribers.messenger_psid), updated_at = now()",
            rows)
    return {"upserted": len(rows)}


def _by_token(conn, token):
    row = conn.execute("SELECT * FROM subscribers WHERE token = %s", (token or "",)).fetchone()
    if not row:
        raise HTTPException(404, "Link không hợp lệ hoặc đã hết hạn")
    return row


def _programs(conn):
    rows = conn.execute("SELECT program FROM program_faculties ORDER BY program").fetchall()
    return [r["program"] for r in rows] or list(cfg.programs)


def _form_data(raw):
    return parse_qs(raw.decode(), keep_blank_values=True)


def _faculties_of(conn, row):
    progs = set(row.get("programs") or []) | ({row["program"].lower()} if row.get("program") else set())
    return {f for p in progs if (f := acc.faculty_of(conn, p))} or {None}


def _personal_channels(conn, row):
    """Kênh cá nhân hiện trên trang tự quản lý: người này có địa chỉ, VÀ khoa của ngành họ theo dõi đã kết nối
    kênh đó (hoặc hệ thống có tài khoản chung). Kênh khoa chưa kết nối thì không mời chọn."""
    avail = set()
    for f in _faculties_of(conn, row):
        avail |= acc.available(conn, state["box"], cfg, f)
    has = {"email": row["email"], "telegram": row["telegram_chat_id"], "zalo": row["zalo_user_id"],
           "messenger": row["messenger_psid"]}
    return [ch for ch in acc.PERSONAL if has[ch] and ch in avail]


def _prefs(conn, row, note=""):
    view = {**row, "email_masked": mask(row["email"] or "")}
    return HTMLResponse(pages.preferences_form(view, _programs(conn), _personal_channels(conn, row), note))


def _queue_mail(conn, row, kind, subject, body, key):
    """Thư hệ thống (xác nhận, link quản lý) đi qua outbox như mọi tin khác: SMTP chậm hay sập thì trang vẫn trả lời
    ngay, và thư được thử lại."""
    faculty = next(iter(_faculties_of(conn, row)))
    conn.execute("INSERT INTO deliveries (event_id, idem_key, recipient, kind, channel, address, subject, body, faculty, "
                 "priority) VALUES (NULL, %s, %s, %s, 'email', %s, %s, %s, %s, 0) ON CONFLICT (idem_key) DO NOTHING",
                 (key, row["id"], kind, row["email"], subject, body, faculty))


@app.get("/subscribe")
def subscribe_page():
    with pool().connection() as conn:
        return HTMLResponse(pages.subscribe_form(_programs(conn)))


@app.post("/subscribe")
async def subscribe(request: Request):
    form = _form_data(await request.body())
    with pool().connection() as conn:
        programs = _programs(conn)
        try:
            v = pages.parse_signup(form, programs, cfg.subscribe_domains)
        except pages.Invalid as e:
            flat = {k: (vals if k in ("programs",) else vals[0]) for k, vals in form.items()}
            flat["courses"] = [c.strip() for c in flat.get("courses", "").split(",") if c.strip()]
            return HTMLResponse(pages.subscribe_form(programs, flat, str(e)), status_code=400)
        with conn.transaction():
            row = conn.execute("SELECT * FROM subscribers WHERE lower(email) = %s ORDER BY source = 'web', id LIMIT 1 "
                               "FOR UPDATE", (v["email"],)).fetchone()
            if row is None:
                row = conn.execute(
                    "INSERT INTO subscribers (id, kind, name, email, program, courses, programs, mode, frequency, token, "
                    "channels, confirmed, source) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, '{email}', false, 'web') "
                    "RETURNING *",
                    (f"WEB-{secrets.token_hex(5)}", v["kind"], v["name"], v["email"], v["program"], v["courses"],
                     v["programs"], v["mode"], v["frequency"], secrets.token_urlsafe(24))).fetchone()
            # Đã có người với email này: KHÔNG đổi lựa chọn của họ (nếu không, ai biết email người khác cũng đổi được),
            # chỉ gửi lại thư; và chỉ một thư mỗi CONFIRM_COOLDOWN_SECONDS để trang này không thành công cụ spam.
            recent = conn.execute("SELECT confirm_sent_at > now() - make_interval(secs => %s) AS r FROM subscribers "
                                  "WHERE id = %s", (cfg.confirm_cooldown, row["id"])).fetchone()["r"]
            if not recent:
                n = row["confirm_count"] + 1
                if row["confirmed"]:
                    subject = "Link quản lý thông báo chương trình đào tạo"
                    body = (f"Chào {row['name']},\n\nCó người (có thể là bạn) vừa đăng ký lại bằng email này. "
                            f"Bạn đã đăng ký từ trước; đổi lựa chọn tại:\n{cfg.public_url}/preferences?token={row['token']}\n")
                else:
                    subject = "Xác nhận nhận thông báo chương trình đào tạo"
                    body = (f"Chào {row['name']},\n\nBấm link dưới đây để xác nhận nhận thông báo khi chương trình đào tạo "
                            f"thay đổi:\n{cfg.public_url}/confirm?token={row['token']}\n\n"
                            "Nếu không phải bạn đăng ký, hãy bỏ qua thư này: bạn sẽ không nhận thêm thư nào.\n")
                _queue_mail(conn, row, "xác nhận", subject, body, f"confirm|{row['id']}|{n}")
                conn.execute("UPDATE subscribers SET confirm_sent_at = now(), confirm_count = %s WHERE id = %s", (n, row["id"]))
    return HTMLResponse(pages.done_page(), status_code=202)


@app.get("/confirm")
def confirm_page(token: str = ""):
    with pool().connection() as conn:
        row = _by_token(conn, token)
    return HTMLResponse(pages.confirm_page(row, done=row["confirmed"]))


@app.post("/confirm")
async def confirm(request: Request):
    form = _form_data(await request.body())
    with pool().connection() as conn:
        row = _by_token(conn, (form.get("token") or [""])[0])
        row = conn.execute("UPDATE subscribers SET confirmed = true, active = true, updated_at = now() WHERE id = %s "
                           "RETURNING *", (row["id"],)).fetchone()
    return HTMLResponse(pages.confirm_page(row, done=True))


@app.get("/preferences")
def preferences(token: str = ""):
    with pool().connection() as conn:
        return _prefs(conn, _by_token(conn, token))


@app.post("/preferences")
async def save_preferences(request: Request):
    form = _form_data(await request.body())
    first = {k: v[0] for k, v in form.items()}
    with pool().connection() as conn:
        row = _by_token(conn, first.get("token"))
        allowed = set(_personal_channels(conn, row)) | set(row["channels"])
        channels = [ch for ch in acc.PERSONAL if first.get(ch) == "on" and ch in allowed]
        if first.get("v") != "2":   # form cũ (chỉ có kênh và bật/tắt): giữ nguyên chủ đề
            row = conn.execute("UPDATE subscribers SET channels = %s, active = %s, updated_at = now() WHERE id = %s "
                               "RETURNING *", (channels, first.get("active") == "on", row["id"])).fetchone()
            return _prefs(conn, row, "<p class=ok>Đã lưu.</p>")
        try:
            t = pages.parse_topics(form, _programs(conn), row["kind"], row["program"])
        except pages.Invalid as e:
            return _prefs(conn, row, f"<p class=err>{escape(str(e))}</p>")
        row = conn.execute(
            "UPDATE subscribers SET channels = %s, active = %s, programs = %s, courses = %s, mode = %s, frequency = %s, "
            "updated_at = now() WHERE id = %s RETURNING *",
            (channels, first.get("active") == "on", t["programs"], t["courses"], t["mode"], t["frequency"],
             row["id"])).fetchone()
    with pool().connection() as conn:
        return _prefs(conn, row, "<p class=ok>Đã lưu.</p>")


def _unsubscribe(token):
    with pool().connection() as conn:
        row = _by_token(conn, token)
        conn.execute("UPDATE subscribers SET active = false, updated_at = now() WHERE id = %s", (row["id"],))
    return row


@app.get("/unsubscribe")
def unsubscribe(token: str = ""):
    row = _unsubscribe(token)
    body = (f"<p>Đã hủy nhận thông báo cho {escape(row['name'])}.</p>"
            f"<p><a href=\"preferences?token={escape(row['token'])}\">Nhận lại thông báo</a></p>")
    return HTMLResponse(pages.page("Đã hủy nhận thông báo", body))


@app.post("/unsubscribe")
def unsubscribe_one_click(token: str = ""):
    """RFC 8058: Gmail/Outlook gửi POST (body List-Unsubscribe=One-Click) khi người dùng bấm "Hủy đăng ký"."""
    _unsubscribe(token)
    return PlainTextResponse("ok")


# ---------------------------------------------------------------- bản tin gộp tuần


@app.post("/digest/run", dependencies=[Depends(admin)])
def digest_now():
    with pool().connection() as conn:
        return {"created": digest.run_digest(conn, cfg, state["box"])}


# ---------------------------------------------------------------- chiến dịch nội dung (ADR 0023)
# Cổng web kiểm tra quyền (người soạn tạo, người duyệt của khoa duyệt) và gửi tên người bấm trong "actor";
# dịch vụ chỉ tin token quản trị, nhưng vẫn tự chặn người duyệt trùng người soạn.


def _now():
    return datetime.now(UTC)


def _campaign_json(c):
    def conv(v):
        return v.isoformat() if isinstance(v, datetime) else v
    out = {k: conv(v) for k, v in c.items() if k != "posts"}
    if "posts" in c:
        out["posts"] = [{k: conv(v) for k, v in p.items()} for p in c["posts"]]
    return out


@app.post("/campaigns", dependencies=[Depends(admin)], status_code=201)
async def create_campaign(request: Request):
    try:
        payload = json.loads(await request.body())
    except ValueError as e:
        raise HTTPException(400, "Body không phải JSON") from e
    with pool().connection() as conn:
        known = {r["program"] for r in conn.execute("SELECT program FROM program_faculties").fetchall()} | set(cfg.programs)
        try:
            data = campaign.validate(payload, cfg.digest_tz, _now(), known)
        except campaign.Invalid as e:
            raise HTTPException(400, str(e)) from e
        faculty = payload.get("faculty") if isinstance(payload, dict) else None
        faculty = _slug(faculty) if faculty else acc.faculty_of(conn, data["program"])
        cid = campaign.create(conn, faculty, data)
        return _campaign_json(campaign.get(conn, cid))


@app.get("/campaigns", dependencies=[Depends(admin)])
def list_campaigns(faculty: str | None = None, program: str | None = None, limit: int = 50):
    with pool().connection() as conn:
        rows = campaign.listing(conn, faculty, program, max(1, min(limit, 200)))
    return {"campaigns": [_campaign_json(r) for r in rows]}


@app.post("/campaigns/run", dependencies=[Depends(admin)])
def run_campaigns():
    with pool().connection() as conn:
        done = campaign.run_due(conn, cfg, state["box"])
    return {"released": len(done), "messages": sum(done.values())}


@app.get("/campaigns/{cid}", dependencies=[Depends(admin)])
def campaign_detail(cid: int):
    with pool().connection() as conn:
        c = campaign.get(conn, cid)
    if not c:
        raise HTTPException(404, "Không có chiến dịch này")
    return _campaign_json(c)


async def _actor(request):
    try:
        body = json.loads(await request.body() or b"{}")
    except ValueError:
        body = {}
    return str(body.get("actor") or "").strip()[:200] if isinstance(body, dict) else ""


@app.post("/campaigns/{cid}/approve", dependencies=[Depends(admin)])
async def approve_campaign(cid: int, request: Request):
    actor = await _actor(request)
    with pool().connection() as conn:
        ok, why = campaign.approve(conn, cid, actor, _now())
        if not ok:
            raise HTTPException(404 if why.startswith("Không có") else 409, why)
        return _campaign_json(campaign.get(conn, cid))


@app.post("/campaigns/{cid}/cancel", dependencies=[Depends(admin)])
async def cancel_campaign(cid: int, request: Request):
    actor = await _actor(request)
    with pool().connection() as conn:
        n = campaign.cancel(conn, cid, actor)
        if n is None:
            raise HTTPException(409, "Chỉ hủy được chiến dịch đang soạn hoặc đã duyệt mà chưa đăng hết")
        return {**_campaign_json(campaign.get(conn, cid)), "cancelled_posts": n}


# ---------------------------------------------------------------- tài khoản kênh của khoa (bước 1.5b)
# Cổng web gọi các API này thay cho người duyệt (approver) của khoa; cổng web kiểm tra quyền theo khoa,
# Delivery Service chỉ tin token quản trị. Token kênh đi một chiều: ghi vào được, không bao giờ đọc ra bản rõ.


def _slug(faculty):
    if not SLUG_RE.match(faculty or ""):
        raise HTTPException(400, "Mã khoa không hợp lệ")
    return faculty


def _channel(channel):
    if channel not in CHANNELS:
        raise HTTPException(404, f"Kênh không hỗ trợ: {channel}")
    return channel


def _audit(conn, faculty, channel, action, actor, detail=""):
    conn.execute("INSERT INTO channel_audit (faculty, channel, action, actor, detail) VALUES (%s, %s, %s, %s, %s)",
                 (faculty, channel, action, actor[:200], detail[:300]))


@app.put("/faculties/{faculty}/programs", dependencies=[Depends(admin)])
async def set_programs(faculty: str, request: Request):
    body = await request.json()
    progs = sorted({str(p).lower() for p in body.get("programs", []) if re.match(r"^[a-z]{2,10}$", str(p).lower())})
    with pool().connection() as conn, conn.transaction():
        conn.execute("DELETE FROM program_faculties WHERE faculty = %s AND NOT (program = ANY(%s))", (_slug(faculty), progs))
        for p in progs:
            conn.execute("INSERT INTO program_faculties (program, faculty) VALUES (%s, %s) "
                         "ON CONFLICT (program) DO UPDATE SET faculty = EXCLUDED.faculty", (p, faculty))
    return {"faculty": faculty, "programs": progs}


@app.get("/faculties/{faculty}/channels", dependencies=[Depends(admin)])
def list_channels(faculty: str):
    with pool().connection() as conn:
        rows = conn.execute("SELECT channel, summary, status, last_error, last_checked_at, updated_by, updated_at "
                            "FROM channel_accounts WHERE faculty = %s", (_slug(faculty),)).fetchall()
        log = conn.execute("SELECT channel, action, actor, detail, at FROM channel_audit WHERE faculty = %s "
                           "ORDER BY id DESC LIMIT 30", (faculty,)).fetchall()
    have = {r["channel"]: r for r in rows}
    out = []
    for ch in CHANNELS:
        r = have.get(ch)
        out.append({"channel": ch, "connected": bool(r), "shared_fallback": cfg.channel_enabled(ch),
                    "fields": [{"name": n, "required": req, "secret": sec} for n, req, sec in acc.FIELDS[ch]],
                    **({"summary": r["summary"], "status": r["status"], "last_error": r["last_error"],
                        "last_checked_at": r["last_checked_at"].isoformat() if r["last_checked_at"] else None,
                        "updated_by": r["updated_by"], "updated_at": r["updated_at"].isoformat()} if r else {})})
    for entry in log:
        entry["at"] = entry["at"].isoformat()
    return {"faculty": faculty, "encryption": state["box"].enabled, "channels": out, "log": log}


@app.put("/faculties/{faculty}/channels/{channel}", dependencies=[Depends(admin)])
async def set_channel(faculty: str, channel: str, request: Request):
    body = await request.json()
    _slug(faculty), _channel(channel)
    if not state["box"].enabled:
        raise HTTPException(503, "Chưa đặt CHANNEL_SECRET_KEY nên không lưu được tài khoản kênh")
    try:
        config = acc.validate(channel, body.get("config") or {})
    except acc.Invalid as e:
        raise HTTPException(400, str(e)) from e
    actor = str(body.get("actor") or "")
    with pool().connection() as conn, conn.transaction():
        conn.execute(
            "INSERT INTO channel_accounts (faculty, channel, config, summary, status, last_error, updated_by) "
            "VALUES (%s, %s, %s, %s, 'connected', NULL, %s) ON CONFLICT (faculty, channel) DO UPDATE SET "
            "config = EXCLUDED.config, summary = EXCLUDED.summary, status = 'connected', last_error = NULL, "
            "updated_by = EXCLUDED.updated_by, updated_at = now()",
            (faculty, channel, state["box"].seal(config, aad_for(faculty, channel)), json.dumps(acc.summary(channel, config)), actor))
        _audit(conn, faculty, channel, "set", actor)
        # Tin đang chờ vì tài khoản cũ hỏng: gửi lại ngay, không đợi hết thời gian chờ.
        cur = conn.execute("UPDATE deliveries SET next_attempt_at = now(), updated_at = now() WHERE status = 'pending' "
                           "AND faculty = %s AND channel = %s", (faculty, channel))
    return {"faculty": faculty, "channel": channel, "summary": acc.summary(channel, config), "resumed": cur.rowcount}


@app.delete("/faculties/{faculty}/channels/{channel}", dependencies=[Depends(admin)])
def delete_channel(faculty: str, channel: str, actor: str = ""):
    with pool().connection() as conn, conn.transaction():
        cur = conn.execute("DELETE FROM channel_accounts WHERE faculty = %s AND channel = %s",
                           (_slug(faculty), _channel(channel)))
        if cur.rowcount:
            _audit(conn, faculty, channel, "delete", actor)
    return {"deleted": cur.rowcount}


@app.post("/faculties/{faculty}/channels/{channel}/test", dependencies=[Depends(admin)])
async def test_channel(faculty: str, channel: str, request: Request):
    """Gửi thử ngay một tin bằng tài khoản của khoa (không qua outbox, không thử lại), ghi kết quả vào trạng thái.
    Kênh riêng (email, Zalo, Messenger, Telegram cá nhân) cần `address` của người thử; kênh chung gửi vào nhóm."""
    body = await request.json()
    _slug(faculty), _channel(channel)
    actor = str(body.get("actor") or "")
    with pool().connection() as conn:
        row = conn.execute("SELECT config FROM channel_accounts WHERE faculty = %s AND channel = %s",
                           (faculty, channel)).fetchone()
        if not row:
            raise HTTPException(404, "Khoa chưa kết nối kênh này")
        try:
            config = state["box"].open(row["config"], aad_for(faculty, channel))
        except KeyError_ as e:
            # Bản mã không mở được (sai khóa, hoặc bị chép từ dòng của khoa/kênh khác khi bật AEAD): báo rõ, không 500.
            raise HTTPException(409, f"{e}. Hãy kết nối lại tài khoản kênh của khoa.") from e
        address = str(body.get("address") or "")
        if channel == "telegram" and not address:
            address = str(config.get("chat_id") or "")
        if channel == "discord":
            address = next(iter(config["webhooks"]))
        if channel == "teams":
            address = "webhook"
        if not address:
            raise HTTPException(400, "Cần địa chỉ người nhận thử (email, user id Zalo, PSID Messenger, chat id)")
        text = f"Tin thử của khoa {faculty}: kênh {channel} đã kết nối với hệ thống thông báo chương trình đào tạo."
        d = {"address": address, "subject": "Tin thử", "idem_key": f"test|{faculty}|{channel}|{secrets.token_hex(4)}",
             "unsubscribe_url": None,
             "body": json.dumps({"type": "message", "text": text}) if channel == "teams" else text}
        try:
            SENDERS[channel](cfg, config, d)
            ok, error = True, None
        except (AuthError, PermanentError, RetryLater) as e:
            ok, error = False, str(e)
        except Exception as e:  # noqa: BLE001  (mạng, DNS...: báo nguyên văn cho người thử)
            ok, error = False, f"{type(e).__name__}: {e}"
        conn.execute("UPDATE channel_accounts SET status = %s, last_error = %s, last_checked_at = now() "
                     "WHERE faculty = %s AND channel = %s", ("connected" if ok else "failing", error, faculty, channel))
        _audit(conn, faculty, channel, "test", actor, "ok" if ok else (error or "")[:200])
    return {"ok": ok, "error": error}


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
        accounts = conn.execute("SELECT channel, status, count(*) AS n FROM channel_accounts GROUP BY channel, status").fetchall()
        posts = conn.execute("SELECT status, count(*) AS n FROM campaign_posts GROUP BY status").fetchall()
        digest_pending = conn.execute("SELECT count(*) AS n FROM digest_items WHERE digest_key IS NULL").fetchone()["n"]
        subs = conn.execute("SELECT kind, source, confirmed, count(*) AS n FROM subscribers WHERE active "
                            "GROUP BY kind, source, confirmed").fetchall()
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
    metric("delivery_channel_accounts", "Tài khoản kênh khoa đã kết nối, theo trạng thái", "gauge",
           [({"channel": r["channel"], "status": r["status"]}, r["n"]) for r in accounts])
    metric("delivery_campaign_posts", "Bài của chiến dịch nội dung theo trạng thái", "gauge",
           [({"status": r["status"]}, r["n"]) for r in posts])
    metric("delivery_digest_pending", "Mục bản tin tuần chưa gom", "gauge", [({}, digest_pending)])
    metric("delivery_subscribers", "Người nhận đang bật, theo loại, nguồn, đã xác nhận", "gauge",
           [({"kind": r["kind"], "source": r["source"], "confirmed": str(r["confirmed"]).lower()}, r["n"]) for r in subs])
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
