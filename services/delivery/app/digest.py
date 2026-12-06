"""Bản tin gộp tuần: người chọn 'weekly' nhận MỘT tin mỗi tuần liệt kê mọi phiên bản đã phát hành trong tuần,
thay vì một tin cho mỗi lần phát hành. Giảm số tin (một yêu cầu của bài toán chịu tải) và bớt làm phiền.

    POST /events  ──► digest_items (mỗi người weekly, mỗi sự kiện một mục; cùng giao dịch với outbox)
    run_digest()  ──► với mỗi người còn mục chưa gom: một tin mỗi kênh họ chọn, ghi vào outbox,
                      và đánh dấu các mục đã gom, TRONG CÙNG MỘT GIAO DỊCH.

Vì sao gửi trùng không xảy ra: mục chỉ được gom khi tin chứa nó được ghi; chạy lại thì không còn mục chưa gom.
idem_key = digest|<người>|<id mục đầu>-<id mục cuối>|<kênh>: chạy lại sau khi lỗi giữa chừng cho cùng khóa,
có mục mới thì ra khóa mới. Không dùng thời điểm chạy trong khóa (chạy hai lần trong một giây sẽ ra hai khóa).

Lịch: tiến trình `python -m app.digest` kiểm tra mỗi 5 phút; lần gom theo lịch gần nhất (DIGEST_WEEKDAY,
DIGEST_HOUR, giờ DIGEST_TZ) chưa có trong digest_runs (khóa chính) thì chạy. Nhờ vậy nhiều tiến trình cũng chỉ chạy
một lần mỗi lịch, và máy tắt đúng giờ gom thì bật lên là chạy bù.
Quản trị gọi POST /digest/run để chạy ngay (demo, test).
"""
import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import db
from .accounts import Cache, make_box
from .config import Config
from .queue import Stopper

KIND = "bản tin tuần"


def compose(cfg, row, items):
    """(subject, body email, body ngắn) cho một người từ các mục của họ, cũ trước mới sau."""
    tags = [i["tag"] for i in items]
    subject = f"Bản tin chương trình đào tạo: {len(items)} phiên bản mới ({', '.join(tags)})"
    blocks = []
    for i in items:
        lines = i["lines"] if isinstance(i["lines"], list) else json.loads(i["lines"])
        blocks.append(f"{i['subject']}\n" + "\n".join(f"- {l}" for l in lines[:10])
                      + (f"\n- (và {len(lines) - 10} thay đổi khác)" if len(lines) > 10 else ""))
    manage = f"{cfg.public_url}/preferences?token={row['token']}"
    body = (f"Chào {row['name']},\n\nTrong tuần qua có {len(items)} phiên bản chương trình mới bạn đang theo dõi.\n\n"
            + "\n\n".join(blocks)
            + f"\n\n--\nĐổi sang nhận ngay hoặc đổi chủ đề: {manage}\n"
            + f"Hủy nhận tin: {cfg.public_url}/unsubscribe?token={row['token']}\n")
    short = (f"{subject}\n" + "\n".join(f"- {i['subject']}" for i in items) + f"\nĐổi cách nhận: {manage}")[:900]
    return subject, body, short


def run_digest(conn, cfg, box=None):
    """Gom mọi mục chưa gom thành tin trong outbox. Trả số tin đã tạo. Mỗi người một giao dịch."""
    box = box or make_box(cfg)
    accounts = Cache(conn, box, cfg, ttl=0)
    created = 0
    people = conn.execute("SELECT DISTINCT subscriber_id FROM digest_items WHERE digest_key IS NULL").fetchall()
    for p in people:
        with conn.transaction():
            row = conn.execute("SELECT * FROM subscribers WHERE id = %s FOR UPDATE", (p["subscriber_id"],)).fetchone()
            items = conn.execute(
                "SELECT i.*, e.data->>'program' AS program FROM digest_items i JOIN events e ON e.id = i.event_id "
                "WHERE i.subscriber_id = %s AND i.digest_key IS NULL ORDER BY i.id FOR UPDATE OF i",
                (p["subscriber_id"],)).fetchall()
            if not items:
                continue
            key = f"{items[0]['id']}-{items[-1]['id']}"
            if row is None or not row["active"] or not row["confirmed"]:
                conn.execute("UPDATE digest_items SET digest_key = %s WHERE id = ANY(%s)",
                             (f"bo-qua:{key}", [i["id"] for i in items]))   # đã hủy nhận: bỏ, không gửi
                continue
            faculty_row = conn.execute("SELECT faculty FROM program_faculties WHERE program = %s",
                                       (items[-1]["program"],)).fetchone()
            faculty = faculty_row["faculty"] if faculty_row else None
            subject, body, short = compose(cfg, row, items)
            unsubscribe = f"{cfg.public_url}/unsubscribe?token={row['token']}"
            for channel, address, text in (("email", row["email"], body), ("telegram", row["telegram_chat_id"], body),
                                           ("zalo", row["zalo_user_id"], short), ("messenger", row["messenger_psid"], short)):
                if channel not in row["channels"] or not address or accounts.get(faculty, channel) is None:
                    continue
                cur = conn.execute(
                    "INSERT INTO deliveries (event_id, idem_key, recipient, kind, channel, address, subject, body, "
                    "faculty, unsubscribe_url, priority) VALUES (NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, 3) "
                    "ON CONFLICT (idem_key) DO NOTHING",
                    (f"digest|{row['id']}|{key}|{channel}", row["id"], KIND, channel, str(address), subject, text,
                     faculty, unsubscribe if channel == "email" else None))
                created += cur.rowcount
            conn.execute("UPDATE digest_items SET digest_key = %s WHERE id = ANY(%s)", (key, [i["id"] for i in items]))
    return created


def slot(cfg, now):
    """Lần gom theo lịch gần nhất đã tới (<= now), dạng ngày ISO. Dùng làm khóa của digest_runs: máy tắt đúng giờ
    gom thì lần kiểm tra kế tiếp (bất kỳ ngày nào trước lịch tuần sau) vẫn chạy bù, và chỉ chạy một lần."""
    start = now.replace(hour=cfg.digest_hour, minute=0, second=0, microsecond=0) \
        - timedelta(days=(now.weekday() - cfg.digest_weekday) % 7)
    if start > now:
        start -= timedelta(days=7)
    return start.date().isoformat()


DAYS = ("thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật")


def main():
    cfg = Config()
    db.migrate(cfg.database_url)
    conn = db.connect(cfg.database_url)
    conn.autocommit = True
    tz = ZoneInfo(cfg.digest_tz)
    stopper = Stopper()
    print(f"digest: bắt đầu ({DAYS[cfg.digest_weekday]}, {cfg.digest_hour} giờ, {cfg.digest_tz})", flush=True)
    while not stopper.stop:
        week = slot(cfg, datetime.now(tz))
        # Khóa chính digest_runs.week: nhiều tiến trình digest cũng chỉ một tiến trình chạy mỗi lịch.
        claimed = conn.execute("INSERT INTO digest_runs (week) VALUES (%s) ON CONFLICT DO NOTHING RETURNING week",
                               (week,)).fetchone()
        if claimed:
            n = run_digest(conn, cfg)
            conn.execute("UPDATE digest_runs SET sent = %s WHERE week = %s", (n, week))
            print(f"digest: lịch {week}, tạo {n} tin", flush=True)
        for _ in range(300):
            if stopper.stop:
                break
            time.sleep(1)
    print("digest: dừng", flush=True)


if __name__ == "__main__":
    main()
