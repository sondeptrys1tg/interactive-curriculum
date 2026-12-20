"""Chiến dịch nội dung (ADR 0023): một nội dung chia thành nhiều bài, mỗi bài một giờ đăng, đăng dần qua các kênh.

Gợi ý ở buổi họp 14/12: phát hành không chỉ "gửi một tin rồi thôi". Khoa có thể lên kế hoạch, ví dụ tuần đầu nói về
môn nổi bật, tuần sau về môn hot nhất ngành, tuần sau nữa về các môn nền tảng, trong 1-3 tháng, như chiến dịch email
marketing. Người soạn lên lịch một lần, người duyệt duyệt một lần, hệ thống tự đăng đúng giờ.

    POST /campaigns               ──► campaigns (draft) + campaign_posts (waiting)
    POST /campaigns/{id}/approve  ──► scheduled (người duyệt phải khác người soạn)
    run_due()  mỗi CAMPAIGN_INTERVAL_SECONDS:
        bài tới giờ ──► chọn người nhận NGAY LÚC ĐÓ ──► ghi tin vào outbox (deliveries) và đánh dấu bài 'released'
                        TRONG CÙNG MỘT GIAO DỊCH; relay, worker, thử lại, giới hạn tốc độ... giữ nguyên như tin phát hành.
    POST /campaigns/{id}/cancel   ──► bài chưa tới giờ thành 'cancelled'; bài đã đăng thì không rút lại được

Vì sao không ghi sẵn tin vào outbox với next_attempt_at = giờ đăng: người nhận chọn lúc duyệt có thể đã hủy nhận
trước giờ đăng, khoa có thể đổi kênh, và hủy chiến dịch sẽ phải xóa tin trong outbox. Chọn người nhận lúc tới giờ thì
hủy chỉ là đổi trạng thái bài, và người đã hủy nhận không bao giờ nhận thêm.

Không gửi trùng: idem_key = campaign|<id bài>|<kênh>|<người nhận> là khóa UNIQUE của outbox; bài được khóa
FOR UPDATE SKIP LOCKED nên nhiều tiến trình chạy cùng lúc cũng chỉ một tiến trình đăng một bài.

Ai nhận (cột audience):
    group      kênh chung của khoa: nhóm Telegram, kênh Teams, kênh Discord của ngành
    followers  người đã chọn "mọi lần phát hành" của ngành (mode = all), đã xác nhận, nhận ngay (frequency = now),
               qua các kênh riêng họ chọn. Người chỉ muốn tin "liên quan tới môn của tôi" hoặc chọn bản tin tuần thì
               KHÔNG nhận bài chiến dịch: đó là nội dung giới thiệu, không phải thay đổi của họ.

Chạy: python -m app.campaign
"""
import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import accounts as acc
from . import db
from .channels import discord_webhook
from .config import Config
from .crypto import KeyError_
from .messages import PRIORITY_DIGEST, SHORT_LIMIT, teams_payload
from .queue import Stopper

KIND = "chiến dịch"
AUDIENCES = ("group", "followers")
AUDIENCE_LABELS = {"group": "Kênh chung của khoa (nhóm Telegram, Teams, Discord)",
                   "followers": "Người đăng ký nhận mọi tin của ngành (email, Telegram, Zalo, Messenger)"}
MAX_POSTS = 20
MAX_TITLE = 200
MAX_BODY = 4000
MAX_SPAN = timedelta(days=366)
PRIORITY = PRIORITY_DIGEST       # nội dung giới thiệu đi sau mọi tin phát hành (ADR 0017)


class Invalid(ValueError):
    pass


# ---------------------------------------------------------------- kiểm tra đầu vào (hàm thuần)


def parse_time(value, tz):
    """'2027-01-05T08:00' (giờ địa phương, như ô datetime-local của trình duyệt) hoặc ISO có múi giờ → datetime có múi giờ."""
    if not isinstance(value, str) or not value.strip():
        raise Invalid("Thiếu giờ đăng")
    try:
        t = datetime.fromisoformat(value.strip())
    except ValueError as e:
        raise Invalid(f"Giờ đăng không đúng dạng: {value}") from e
    return t if t.tzinfo else t.replace(tzinfo=ZoneInfo(tz))


def validate(payload, tz, now, programs=None):
    """payload từ API → dict đã chuẩn hóa, hoặc ném Invalid với câu báo lỗi tiếng Việt.
    now: chặn giờ đăng đã qua (tạo nhầm thì cả loạt bài đi ngay một lúc)."""
    if not isinstance(payload, dict):
        raise Invalid("Body phải là object JSON")
    program = str(payload.get("program") or "").strip().lower()
    if not program or (programs is not None and program not in programs):
        raise Invalid(f"Ngành không hợp lệ: {program or '(trống)'}")
    title = str(payload.get("title") or "").strip()
    if not title or len(title) > MAX_TITLE:
        raise Invalid(f"Tên chiến dịch phải có và không quá {MAX_TITLE} ký tự")
    audience = payload.get("audience") or ["group"]
    if isinstance(audience, str):
        audience = [audience]
    audience = sorted({str(a) for a in audience})
    if not audience or any(a not in AUDIENCES for a in audience):
        raise Invalid(f"Người nhận chỉ gồm: {', '.join(AUDIENCES)}")
    posts = payload.get("posts")
    if not isinstance(posts, list) or not posts:
        raise Invalid("Chiến dịch cần ít nhất một bài")
    if len(posts) > MAX_POSTS:
        raise Invalid(f"Tối đa {MAX_POSTS} bài mỗi chiến dịch")
    out = []
    for i, p in enumerate(posts, 1):
        if not isinstance(p, dict):
            raise Invalid(f"Bài {i}: phải là object")
        t = parse_time(p.get("send_at"), tz)
        if t <= now:
            raise Invalid(f"Bài {i}: giờ đăng {t:%d/%m/%Y %H:%M} đã qua")
        if t - now > MAX_SPAN:
            raise Invalid(f"Bài {i}: giờ đăng quá xa (tối đa 1 năm)")
        pt = str(p.get("title") or "").strip()
        body = str(p.get("body") or "").strip()
        link = str(p.get("link") or "").strip()
        if not pt or len(pt) > MAX_TITLE:
            raise Invalid(f"Bài {i}: tiêu đề phải có và không quá {MAX_TITLE} ký tự")
        if not body or len(body) > MAX_BODY:
            raise Invalid(f"Bài {i}: nội dung phải có và không quá {MAX_BODY} ký tự")
        if link and not link.startswith(("https://", "http://")):
            raise Invalid(f"Bài {i}: link phải bắt đầu bằng http:// hoặc https://")
        out.append({"send_at": t, "title": pt, "body": body, "link": link})
    out.sort(key=lambda p: p["send_at"])
    tag = str(payload.get("tag") or "").strip() or None
    return {"program": program, "tag": tag, "title": title, "audience": audience, "posts": out,
            "actor": str(payload.get("actor") or "").strip()[:200]}


# ---------------------------------------------------------------- tin của một bài (hàm thuần)


def short(title, body, link, manage):
    tail = "".join(f"\n{x}" for x in (link, f"Đổi cách nhận: {manage}" if manage else "") if x)
    room = SHORT_LIMIT - len(title) - len(tail) - 2
    text = body if len(body) <= room else body[:max(room - 1, 0)] + "…"
    return (f"{title}\n{text}{tail}")[:SHORT_LIMIT]


def plan_post(post, campaign, rows, cfg, accounts):
    """Các tin của một bài: list dict giống messages.plan (recipient, kind, channel, address, subject, body,
    unsubscribe_url, priority, idem_key). rows: người nhận ứng viên (đã lọc trong SQL, lọc lại ở đây cho chắc).
    accounts: {kênh: cấu hình} của khoa (có = khoa hoặc hệ thống đã kết nối kênh đó)."""
    program = campaign["program"]
    subject = f"[{program.upper()}] {post['title']}"
    text = post["body"] + (f"\n\nXem thêm: {post['link']}" if post["link"] else "")
    out = []
    if "group" in campaign["audience"]:
        tg = accounts.get("telegram") or {}
        if tg.get("chat_id"):
            out.append({"recipient": "broadcast", "channel": "telegram", "address": str(tg["chat_id"]),
                        "body": f"{subject}\n\n{text}"})
        if "teams" in accounts:
            out.append({"recipient": "broadcast", "channel": "teams", "address": "webhook",
                        "body": json.dumps(teams_payload(subject, [x for x in post["body"].splitlines() if x.strip()],
                                                         post["link"]), ensure_ascii=False)})
        if "discord" in accounts and discord_webhook(accounts["discord"], program):
            out.append({"recipient": "broadcast", "channel": "discord", "address": program,
                        "body": f"**{subject}**\n{text}"})
    if "followers" in campaign["audience"]:
        for r in rows:
            if not (r.get("active", True) and r.get("confirmed", True) and r.get("mode") == "all"
                    and r.get("frequency", "now") == "now"):
                continue
            follows = {p.lower() for p in (r.get("programs") or [])}
            if r.get("kind") == "student" and r.get("program"):
                follows.add(r["program"].lower())
            if program not in follows:
                continue
            manage = f"{cfg.public_url}/preferences?token={r['token']}"
            unsubscribe = f"{cfg.public_url}/unsubscribe?token={r['token']}"
            email = (f"Chào {r['name']},\n\n{text}\n\n--\nBạn nhận tin này vì đã chọn nhận mọi tin của ngành "
                     f"{program.upper()}.\nChọn kênh, chủ đề, tần suất: {manage}\nHủy nhận tin: {unsubscribe}\n")
            brief = short(subject, post["body"], post["link"], manage)
            for channel, address, body, unsub in (("email", r.get("email"), email, unsubscribe),
                                                  ("telegram", r.get("telegram_chat_id"), f"{subject}\n\n{text}", None),
                                                  ("zalo", r.get("zalo_user_id"), brief, None),
                                                  ("messenger", r.get("messenger_psid"), brief, None)):
                if channel in (r.get("channels") or []) and address and channel in accounts:
                    out.append({"recipient": r["id"], "channel": channel, "address": str(address), "body": body,
                                "unsubscribe_url": unsub})
    for m in out:
        m.update(kind=KIND, subject=subject, priority=PRIORITY,
                 idem_key=f"campaign|{post['id']}|{m['channel']}|{m['recipient']}")
        m.setdefault("unsubscribe_url", None)
    return out


# ---------------------------------------------------------------- Postgres


def create(conn, faculty, data):
    with conn.transaction():
        cid = conn.execute(
            "INSERT INTO campaigns (faculty, program, tag, title, audience, created_by) VALUES (%s, %s, %s, %s, %s, %s) "
            "RETURNING id", (faculty, data["program"], data["tag"], data["title"], data["audience"], data["actor"])
        ).fetchone()["id"]
        for seq, p in enumerate(data["posts"], 1):
            conn.execute("INSERT INTO campaign_posts (campaign_id, seq, send_at, title, body, link) "
                         "VALUES (%s, %s, %s, %s, %s, %s)", (cid, seq, p["send_at"], p["title"], p["body"], p["link"]))
    return cid


def get(conn, cid):
    c = conn.execute("SELECT * FROM campaigns WHERE id = %s", (cid,)).fetchone()
    if not c:
        return None
    posts = conn.execute(
        "SELECT p.*, (SELECT jsonb_object_agg(s.status, s.n) FROM (SELECT status, count(*) AS n FROM deliveries d "
        "WHERE d.campaign_post_id = p.id GROUP BY status) s) AS deliveries "
        "FROM campaign_posts p WHERE campaign_id = %s ORDER BY seq", (cid,)).fetchall()
    return {**c, "posts": [{**p, "deliveries": p["deliveries"] or {}} for p in posts]}


def listing(conn, faculty=None, program=None, limit=50):
    where, params = ["true"], []
    if faculty:
        where.append("c.faculty = %s")
        params.append(faculty)
    if program:
        where.append("c.program = %s")
        params.append(program)
    return conn.execute(
        "SELECT c.*, count(p.id) AS post_count, count(p.id) FILTER (WHERE p.status = 'released') AS released_count, "
        "min(p.send_at) FILTER (WHERE p.status = 'waiting') AS next_at FROM campaigns c "
        f"LEFT JOIN campaign_posts p ON p.campaign_id = c.id WHERE {' AND '.join(where)} "   # nosec B608 (chỉ hằng)
        "GROUP BY c.id ORDER BY c.id DESC LIMIT %s", (*params, limit)).fetchall()


def approve(conn, cid, actor, now):
    """draft → scheduled. Trả (ok, lý do). Người duyệt phải khác người soạn (như yêu cầu sửa chương trình)."""
    with conn.transaction():
        c = conn.execute("SELECT * FROM campaigns WHERE id = %s FOR UPDATE", (cid,)).fetchone()
        if not c:
            return False, "Không có chiến dịch này"
        if c["status"] != "draft":
            return False, f"Chiến dịch đang ở trạng thái {c['status']}, chỉ duyệt được bản nháp"
        if not actor:
            return False, "Thiếu người duyệt"
        if actor.lower() == (c["created_by"] or "").lower():
            return False, "Người duyệt phải khác người soạn"
        late = conn.execute("SELECT min(seq) AS seq FROM campaign_posts WHERE campaign_id = %s AND send_at <= %s",
                            (cid, now)).fetchone()["seq"]
        if late:
            return False, f"Bài {late} có giờ đăng đã qua: hủy và tạo lại chiến dịch với giờ mới"
        conn.execute("UPDATE campaigns SET status = 'scheduled', approved_by = %s, approved_at = now() WHERE id = %s",
                     (actor, cid))
    return True, ""


def cancel(conn, cid, actor):
    """Hủy bản nháp hoặc phần chưa đăng của chiến dịch đã duyệt. Trả số bài bị hủy, hoặc None nếu không hủy được."""
    with conn.transaction():
        c = conn.execute("SELECT status FROM campaigns WHERE id = %s FOR UPDATE", (cid,)).fetchone()
        if not c or c["status"] not in ("draft", "scheduled"):
            return None
        n = conn.execute("UPDATE campaign_posts SET status = 'cancelled' WHERE campaign_id = %s AND status = 'waiting'",
                         (cid,)).rowcount
        conn.execute("UPDATE campaigns SET status = 'cancelled', cancelled_by = %s, cancelled_at = now() WHERE id = %s",
                     (actor, cid))
    return n


def _accounts(conn, box, cfg, faculty):
    out = {}
    for ch in acc.CHANNELS:
        try:
            a = acc.resolve(conn, box, cfg, faculty, ch)
        except KeyError_:
            a = None
        if a:
            out[ch] = a.config
    return out


CANDIDATES = ("SELECT * FROM subscribers WHERE active AND confirmed AND mode = 'all' AND frequency = 'now' AND ("
              "(kind = 'student' AND lower(program) = %(p)s) OR EXISTS (SELECT 1 FROM unnest(programs) AS x "
              "WHERE lower(x) = %(p)s))")


def run_due(conn, cfg, box=None, now=None):
    """Đăng mọi bài đã tới giờ của các chiến dịch đã duyệt. Mỗi bài một giao dịch. Trả {bài: số tin}."""
    box = box or acc.make_box(cfg)
    done = {}
    while True:
        with conn.transaction():
            post = conn.execute(
                "SELECT p.* FROM campaign_posts p JOIN campaigns c ON c.id = p.campaign_id WHERE p.status = 'waiting' "
                "AND c.status = 'scheduled' AND p.send_at <= coalesce(%s, now()) ORDER BY p.send_at, p.id "
                "LIMIT 1 FOR UPDATE OF p SKIP LOCKED", (now,)).fetchone()
            if not post:
                break
            c = conn.execute("SELECT * FROM campaigns WHERE id = %s", (post["campaign_id"],)).fetchone()
            rows = conn.execute(CANDIDATES, {"p": c["program"]}).fetchall() if "followers" in c["audience"] else []
            msgs = plan_post(post, c, rows, cfg, _accounts(conn, box, cfg, c["faculty"]))
            for m in msgs:
                m["faculty"] = c["faculty"]
            created = conn.execute(
                "INSERT INTO deliveries (event_id, campaign_post_id, idem_key, recipient, kind, channel, address, subject, "
                "body, faculty, unsubscribe_url, priority) SELECT NULL, %s, x.idem_key, x.recipient, x.kind, x.channel, "
                "x.address, x.subject, x.body, x.faculty, x.unsubscribe_url, x.priority FROM jsonb_to_recordset(%s::jsonb) "
                "AS x(idem_key text, recipient text, kind text, channel text, address text, subject text, body text, "
                "faculty text, unsubscribe_url text, priority smallint) ON CONFLICT (idem_key) DO NOTHING",
                (post["id"], json.dumps(msgs))).rowcount
            conn.execute("UPDATE campaign_posts SET status = 'released', released_at = now(), messages = %s WHERE id = %s",
                         (created, post["id"]))
            conn.execute("UPDATE campaigns SET status = 'done' WHERE id = %s AND NOT EXISTS (SELECT 1 FROM campaign_posts "
                         "WHERE campaign_id = %s AND status = 'waiting')", (c["id"], c["id"]))
            done[post["id"]] = created
    return done


def main():
    cfg = Config()
    db.migrate(cfg.database_url)
    conn = db.connect(cfg.database_url)
    conn.autocommit = True
    box = acc.make_box(cfg)
    stopper = Stopper()
    print(f"campaign: bắt đầu, kiểm tra mỗi {cfg.campaign_interval:g} giây", flush=True)
    while not stopper.stop:
        for post, n in run_due(conn, cfg, box).items():
            print(f"campaign: đăng bài {post}, {n} tin", flush=True)
        end = time.monotonic() + cfg.campaign_interval
        while not stopper.stop and time.monotonic() < end:
            time.sleep(0.5)
    print("campaign: dừng", flush=True)


if __name__ == "__main__":
    main()
