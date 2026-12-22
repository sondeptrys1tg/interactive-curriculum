"""Relay của outbox: lấy các tin tới hạn trong Postgres và đẩy id vào stream Redis của từng kênh.

Thứ tự: đánh dấu 'queued' và commit → XADD. Phải commit trước, nếu không worker có thể đọc id từ stream
khi dòng còn bị khóa bởi giao dịch của relay, bỏ qua nó, và tin nằm chờ tới lúc hết hạn 'queued'.
XADD lỗi thì trả các tin đó về 'pending'. Relay chết giữa hai bước, hoặc Redis mất dữ liệu, thì tin nằm
ở 'queued' quá QUEUED_TIMEOUT_SECONDS sẽ được trả về 'pending' để đẩy lại. Tin vào stream hai lần cũng
không sao: worker kiểm tra trạng thái trong Postgres nên không gửi trùng.

Ưu tiên (phần 2): lấy theo (priority, id), mỗi kênh chỉ đẩy khi stream của kênh còn dưới RELAY_MAX_BACKLOG tin chưa
xong. Stream Redis là hàng đợi vào trước ra trước, nên thứ tự ưu tiên chỉ có tác dụng với phần tin còn nằm ở Postgres.

Chạy: python -m app.relay
"""
import time

import redis

from . import adaptive, db
from .accounts import CHANNELS
from .config import Config
from .queue import GROUP, MAXLEN, Stopper, stream

BATCH = 500


def backlog(r, channel):
    """Số tin trong stream của kênh mà worker chưa xong: chưa phát cho worker nào (lag) + đã phát chưa ACK (pending).
    None nếu Redis không báo được lag (khi đó coi như còn chỗ, giống trước đây)."""
    try:
        groups = r.xinfo_groups(stream(channel))
    except redis.ResponseError:   # stream chưa có (worker kênh này chưa chạy lần nào)
        return 0
    for g in groups:
        if g.get("name") == GROUP:
            lag = g.get("lag")
            return None if lag is None else int(lag) + int(g.get("pending") or 0)
    return 0


PICK = ("WITH due AS (SELECT id FROM deliveries WHERE status = 'pending' AND channel = %s "
        "             AND next_attempt_at <= now() ORDER BY priority, id LIMIT %s FOR UPDATE SKIP LOCKED) "
        "UPDATE deliveries d SET status = 'queued', updated_at = now() FROM due WHERE d.id = due.id "
        "RETURNING d.id, d.priority, extract(epoch FROM now() - d.created_at)::float AS waited")
# RELAY_AGING_SECONDS = tau > 0 (phần B): xếp theo ưu tiên hiệu lực max(0, priority - floor(giây đã chờ / tau)), cùng
# công thức với adaptive.effective_priority (SON viết); tests/test_adaptive.py kiểm hai bên cho cùng thứ tự.
PICK_AGED = ("WITH due AS (SELECT id FROM deliveries WHERE status = 'pending' AND channel = %s "
             "             AND next_attempt_at <= now() "
             "             ORDER BY GREATEST(0, priority - floor(extract(epoch FROM now() - created_at) / %s)), id "
             "             LIMIT %s FOR UPDATE SKIP LOCKED) "
             "UPDATE deliveries d SET status = 'queued', updated_at = now() FROM due WHERE d.id = due.id "
             "RETURNING d.id, d.priority, extract(epoch FROM now() - d.created_at)::float AS waited")


def aging(cfg):
    return float(getattr(cfg, "relay_aging", 0) or 0)


def rank(cfg, row):
    tau = aging(cfg)
    return adaptive.effective_priority(row["priority"], row["waited"], tau) if tau > 0 else row["priority"]


def run_once(conn, r, cfg, channels=CHANNELS):
    """Đẩy tin tới hạn vào stream, theo thứ tự (priority, id), và chỉ khi hàng đợi của kênh còn chỗ
    (RELAY_MAX_BACKLOG). Nếu đẩy hết một lúc, 10.000 tin theo dõi đã nằm trong stream (vào trước ra trước) thì tin
    trực tiếp tới sau phải xếp sau tất cả; giữ phần lớn tin ở Postgres thì tin ưu tiên cao vẫn chen lên được."""
    with conn.transaction():
        conn.execute("UPDATE deliveries SET status = 'pending', updated_at = now() "
                     "WHERE status = 'queued' AND updated_at < now() - make_interval(secs => %s)", (cfg.queued_timeout,))
    total = 0
    for channel in channels:
        room = BATCH
        if cfg.relay_max_backlog > 0:
            used = backlog(r, channel)
            if used is not None:
                room = min(BATCH, cfg.relay_max_backlog - used)
        if room <= 0:
            continue
        tau = aging(cfg)
        with conn.transaction():
            rows = conn.execute(PICK_AGED if tau else PICK, (channel, tau, room) if tau else (channel, room)).fetchall()
        if not rows:
            continue
        rows.sort(key=lambda row: (rank(cfg, row), row["id"]))   # RETURNING không giữ thứ tự của ORDER BY
        try:
            pipe = r.pipeline(transaction=False)
            for row in rows:
                pipe.xadd(stream(channel), {"id": row["id"]}, maxlen=MAXLEN, approximate=True)
            pipe.execute()
        except (redis.RedisError, OSError):
            conn.execute("UPDATE deliveries SET status = 'pending', updated_at = now() "
                         "WHERE id = ANY(%s) AND status = 'queued'", ([row["id"] for row in rows],))
            raise
        total += len(rows)
    return total


def main():
    cfg = Config()
    adaptive.check_config(cfg)
    db.migrate(cfg.database_url)
    conn = db.connect(cfg.database_url)
    conn.autocommit = True
    r = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    stopper = Stopper()
    print("relay: bắt đầu", flush=True)
    while not stopper.stop:
        try:
            n = run_once(conn, r, cfg)
        except (redis.RedisError, OSError) as e:
            print(f"relay: lỗi tạm thời {type(e).__name__}: {e}", flush=True)
            n = 0
            time.sleep(2)
        if n:
            print(f"relay: đẩy {n} tin vào hàng đợi", flush=True)
        time.sleep(0.2 if n else 1)
    print("relay: dừng", flush=True)


if __name__ == "__main__":
    main()
