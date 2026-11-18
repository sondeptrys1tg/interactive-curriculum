"""Worker của một kênh: đọc stream Redis (consumer group), gửi tin, ghi kết quả vào Postgres.

- Chống gửi trùng: khóa dòng (FOR UPDATE SKIP LOCKED) trong lúc gửi; tin đã 'sent' hoặc 'dead' thì bỏ qua.
- Thử lại: lỗi tạm thời thì hẹn lại sau backoff mũ có jitter (hoặc retry_after của Telegram);
  quá MAX_ATTEMPTS hoặc lỗi vĩnh viễn thì chuyển 'dead' và ghi vào stream deliveries:dead.
- Worker chết giữa chừng: tin chưa ACK nằm trong pending list; worker khác lấy lại bằng XAUTOCLAIM
  sau CLAIM_IDLE_MS. Đảm bảo "ít nhất một lần": nếu chết đúng lúc đã gửi xong mà chưa kịp ghi 'sent'
  thì tin đó có thể được gửi lần hai (email cùng Message-ID nên hộp thư thường gộp lại).

Chạy: python -m app.worker email   (hoặc telegram, teams)
"""
import os
import random
import socket
import sys
import time

import redis

from . import db
from .channels import SENDERS, PermanentError, RetryLater
from .config import Config
from .queue import DEAD_STREAM, GROUP, MAXLEN, Stopper, stream


def backoff(cfg, attempts):
    """Giây chờ trước lần thử tiếp theo: base·2^(n-1), tối đa backoff_max, cộng jitter để các worker không dồn cùng lúc."""
    return min(cfg.backoff_max, cfg.backoff_base * 2 ** max(attempts - 1, 0)) + random.uniform(0, cfg.backoff_base)


def process(conn, cfg, delivery_id, send, r=None):
    """Xử lý một tin. Trả về kết quả: sent, retry, dead, skip."""
    with conn.transaction():
        d = conn.execute("SELECT *, next_attempt_at <= now() + interval '1 second' AS due "
                         "FROM deliveries WHERE id = %s FOR UPDATE SKIP LOCKED", (delivery_id,)).fetchone()
        if d is None or d["status"] in ("sent", "dead") or not d["due"]:
            return "skip"   # worker khác đang gửi, đã xong, hoặc là bản đẩy trùng chưa tới hạn
        attempts = d["attempts"] + 1
        try:
            send(cfg, d)
        except PermanentError as e:
            error, delay = str(e), None
        except RetryLater as e:
            error, delay = str(e), max(backoff(cfg, attempts), e.after or 0)
        except Exception as e:  # noqa: BLE001  (lỗi không lường trước: coi là tạm thời)
            error, delay = f"{type(e).__name__}: {e}", backoff(cfg, attempts)
        else:
            conn.execute("UPDATE deliveries SET status = 'sent', attempts = %s, sent_at = now(), updated_at = now(), "
                         "last_error = NULL WHERE id = %s", (attempts, delivery_id))
            return "sent"

        if delay is None or attempts >= cfg.max_attempts:
            conn.execute("UPDATE deliveries SET status = 'dead', attempts = %s, last_error = %s, updated_at = now() "
                         "WHERE id = %s", (attempts, error[:1000], delivery_id))
            if r is not None:
                r.xadd(DEAD_STREAM, {"id": delivery_id, "channel": d["channel"], "error": error[:300]},
                       maxlen=MAXLEN, approximate=True)
            return "dead"
        conn.execute("UPDATE deliveries SET status = 'pending', attempts = %s, last_error = %s, updated_at = now(), "
                     "next_attempt_at = now() + make_interval(secs => %s) WHERE id = %s",
                     (attempts, error[:1000], delay, delivery_id))
        return "retry"


def ensure_group(r, name):
    try:
        r.xgroup_create(name, GROUP, id="0", mkstream=True)
    except redis.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise


def main():
    channel = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("CHANNEL", "")).strip()
    if channel not in SENDERS:
        sys.exit(f"Kênh phải là một trong: {', '.join(SENDERS)}")
    cfg = Config()
    if not cfg.channel_enabled(channel):
        print(f"worker {channel}: kênh chưa cấu hình, tin sẽ chờ tới khi có cấu hình", flush=True)
    db.migrate(cfg.database_url)
    conn = db.connect(cfg.database_url)
    conn.autocommit = True
    r = redis.Redis.from_url(cfg.redis_url, decode_responses=True)
    name, send = stream(channel), SENDERS[channel]
    ensure_group(r, name)
    consumer = f"{socket.gethostname()}-{os.getpid()}"
    interval = 1 / cfg.rate_per_sec if cfg.rate_per_sec > 0 else 0
    stopper = Stopper()
    print(f"worker {channel}: bắt đầu ({consumer})", flush=True)
    last = 0.0
    while not stopper.stop:
        try:
            # Lấy lại tin của worker đã chết (chưa ACK quá CLAIM_IDLE_MS), rồi mới đọc tin mới.
            _, msgs, _ = r.xautoclaim(name, GROUP, consumer, min_idle_time=cfg.claim_idle_ms, start_id="0-0", count=20)
            if not msgs:
                resp = r.xreadgroup(GROUP, consumer, {name: ">"}, count=20, block=2000)
                msgs = resp[0][1] if resp else []
        except (redis.RedisError, OSError) as e:
            print(f"worker {channel}: lỗi Redis {e}", flush=True)
            time.sleep(2)
            continue
        for msg_id, fields in msgs:
            if stopper.stop:
                break   # tin chưa ACK sẽ được worker khác lấy lại
            if fields and cfg.channel_enabled(channel):
                if interval:
                    time.sleep(max(0.0, last + interval - time.monotonic()))
                    last = time.monotonic()
                outcome = process(conn, cfg, int(fields["id"]), send, r)
                if outcome != "skip":
                    print(f"worker {channel}: tin {fields['id']} → {outcome}", flush=True)
            elif fields:
                continue   # chưa cấu hình kênh: để nguyên trong pending list
            r.xack(name, GROUP, msg_id)
    print(f"worker {channel}: dừng", flush=True)


if __name__ == "__main__":
    main()
