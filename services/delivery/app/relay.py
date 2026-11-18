"""Relay của outbox: lấy các tin tới hạn trong Postgres và đẩy id vào stream Redis của từng kênh.

Thứ tự: đánh dấu 'queued' và commit → XADD. Phải commit trước, nếu không worker có thể đọc id từ stream
khi dòng còn bị khóa bởi giao dịch của relay, bỏ qua nó, và tin nằm chờ tới lúc hết hạn 'queued'.
XADD lỗi thì trả các tin đó về 'pending'. Relay chết giữa hai bước, hoặc Redis mất dữ liệu, thì tin nằm
ở 'queued' quá QUEUED_TIMEOUT_SECONDS sẽ được trả về 'pending' để đẩy lại. Tin vào stream hai lần cũng
không sao: worker kiểm tra trạng thái trong Postgres nên không gửi trùng.

Chạy: python -m app.relay
"""
import time

import redis

from . import db
from .config import Config
from .queue import MAXLEN, Stopper, stream

BATCH = 500


def run_once(conn, r, cfg):
    with conn.transaction():
        conn.execute("UPDATE deliveries SET status = 'pending', updated_at = now() "
                     "WHERE status = 'queued' AND updated_at < now() - make_interval(secs => %s)", (cfg.queued_timeout,))
        rows = conn.execute(
            "WITH due AS (SELECT id FROM deliveries WHERE status = 'pending' AND next_attempt_at <= now() "
            "             ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED) "
            "UPDATE deliveries d SET status = 'queued', updated_at = now() FROM due WHERE d.id = due.id "
            "RETURNING d.id, d.channel", (BATCH,)).fetchall()
    if rows:
        try:
            pipe = r.pipeline(transaction=False)
            for row in rows:
                pipe.xadd(stream(row["channel"]), {"id": row["id"]}, maxlen=MAXLEN, approximate=True)
            pipe.execute()
        except (redis.RedisError, OSError):
            conn.execute("UPDATE deliveries SET status = 'pending', updated_at = now() "
                         "WHERE id = ANY(%s) AND status = 'queued'", ([row["id"] for row in rows],))
            raise
    return len(rows)


def main():
    cfg = Config()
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
