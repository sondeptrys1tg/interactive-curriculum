"""Worker của một kênh: đọc stream Redis (consumer group), gửi tin, ghi kết quả vào Postgres.

- Chống gửi trùng: khóa dòng (FOR UPDATE SKIP LOCKED) trong lúc gửi; tin đã 'sent' hoặc 'dead' thì bỏ qua.
- Thử lại: lỗi tạm thời thì hẹn lại sau backoff mũ có jitter (hoặc retry_after của Telegram);
  quá MAX_ATTEMPTS hoặc lỗi vĩnh viễn thì chuyển 'dead' và ghi vào stream deliveries:dead.
- Worker chết giữa chừng: tin chưa ACK nằm trong pending list; worker khác lấy lại bằng XAUTOCLAIM
  sau CLAIM_IDLE_MS. Đảm bảo "ít nhất một lần": nếu chết đúng lúc đã gửi xong mà chưa kịp ghi 'sent'
  thì tin đó có thể được gửi lần hai (email cùng Message-ID nên hộp thư thường gộp lại).

- Tài khoản kênh: lấy theo khoa của tin (app/accounts.py), không có thì tài khoản chung. Token của khoa hỏng
  (AuthError) thì đánh dấu tài khoản 'failing', báo trong nhật ký, và để tin CHỜ (không tăng số lần thử): lỗi là
  của khoa chứ không của người nhận, nên tin không được chết dần trong lúc chờ khoa dán token mới. Zalo có refresh
  token thì tự đổi token mới một lần rồi gửi lại.

Chạy: python -m app.worker email   (hoặc telegram, teams, discord, zalo, messenger)
"""
import os
import random
import socket
import sys
import time

import redis

from . import accounts as acc
from . import db
from .channels import SENDERS, AuthError, PermanentError, RetryLater, zalo_refresh
from .config import Config
from .crypto import KeyError_
from .queue import DEAD_STREAM, GROUP, MAXLEN, Stopper, stream


def backoff(cfg, attempts):
    """Giây chờ trước lần thử tiếp theo: base·2^(n-1), tối đa backoff_max, cộng jitter để các worker không dồn cùng lúc."""
    return min(cfg.backoff_max, cfg.backoff_base * 2 ** max(attempts - 1, 0)) + random.uniform(0, cfg.backoff_base)


WAIT_UNCONFIGURED = 60    # giây: kênh chưa có tài khoản nào
WAIT_ACCOUNT = 300        # giây: tài khoản của khoa đang hỏng, chờ khoa sửa


def _postpone(conn, delivery_id, seconds, reason):
    conn.execute("UPDATE deliveries SET status = 'pending', last_error = %s, updated_at = now(), "
                 "next_attempt_at = now() + make_interval(secs => %s) WHERE id = %s", (reason[:1000], seconds, delivery_id))


def mark_failing(conn, faculty, channel, error):
    cur = conn.execute("UPDATE channel_accounts SET status = 'failing', last_error = %s, last_checked_at = now() "
                       "WHERE faculty = %s AND channel = %s AND status <> 'failing'", (error[:500], faculty, channel))
    if cur.rowcount:
        conn.execute("INSERT INTO channel_audit (faculty, channel, action, actor, detail) VALUES (%s, %s, 'failing', "
                     "'worker', %s)", (faculty, channel, error[:300]))


def _send(conn, cfg, d, send, account, box):
    try:
        send(cfg, account.config, d)
    except AuthError:
        if d["channel"] != "zalo" or account.faculty is None or box is None:
            raise
        fresh = zalo_refresh(cfg, account.config)   # None: khoa không đưa refresh token
        if fresh is None:
            raise
        conn.execute("UPDATE channel_accounts SET config = %s, updated_at = now(), updated_by = 'worker:refresh' "
                     "WHERE faculty = %s AND channel = 'zalo'", (box.seal(fresh), account.faculty))
        account.config = fresh
        send(cfg, fresh, d)


def process(conn, cfg, delivery_id, send, r=None, accounts=None):
    """Xử lý một tin. Trả về kết quả: sent, retry, dead, wait, skip."""
    with conn.transaction():
        d = conn.execute("SELECT *, next_attempt_at <= now() + interval '1 second' AS due "
                         "FROM deliveries WHERE id = %s FOR UPDATE SKIP LOCKED", (delivery_id,)).fetchone()
        if d is None or d["status"] in ("sent", "dead") or not d["due"]:
            return "skip"   # worker khác đang gửi, đã xong, hoặc là bản đẩy trùng chưa tới hạn
        accounts = accounts or acc.Cache(conn, acc.make_box(cfg), cfg, ttl=0)
        try:
            account = accounts.get(d["faculty"], d["channel"])
            if account and account.faculty and account.status == "failing":
                accounts.forget(account.faculty, d["channel"])      # khoa có thể vừa dán token mới: đọc lại
                account = accounts.get(d["faculty"], d["channel"])
        except KeyError_ as e:                                       # sai CHANNEL_SECRET_KEY: chờ, không gửi bừa
            _postpone(conn, delivery_id, WAIT_ACCOUNT, str(e))
            return "wait"
        if account is None:
            _postpone(conn, delivery_id, WAIT_UNCONFIGURED, f"kênh {d['channel']} chưa có tài khoản")
            return "wait"
        if account.faculty and account.status == "failing":
            _postpone(conn, delivery_id, WAIT_ACCOUNT, f"tài khoản {d['channel']} của khoa {account.faculty} đang lỗi")
            return "wait"
        attempts = d["attempts"] + 1
        try:
            _send(conn, cfg, d, send, account, accounts.box)
        except AuthError as e:
            if account.faculty:
                mark_failing(conn, account.faculty, d["channel"], str(e))
                accounts.forget(account.faculty, d["channel"])
                _postpone(conn, delivery_id, WAIT_ACCOUNT, f"tài khoản của khoa lỗi: {e}")
                return "wait"
            error, delay = str(e), None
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
        print(f"worker {channel}: chưa có tài khoản chung, chỉ gửi cho khoa đã tự kết nối kênh", flush=True)
    db.migrate(cfg.database_url)
    conn = db.connect(cfg.database_url)
    conn.autocommit = True
    accounts = acc.Cache(conn, acc.make_box(cfg), cfg)   # sai CHANNEL_SECRET_KEY thì dừng ngay, báo rõ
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
            if fields:
                if interval:
                    time.sleep(max(0.0, last + interval - time.monotonic()))
                    last = time.monotonic()
                outcome = process(conn, cfg, int(fields["id"]), send, r, accounts)
                if outcome != "skip":
                    print(f"worker {channel}: tin {fields['id']} → {outcome}", flush=True)
            r.xack(name, GROUP, msg_id)
    print(f"worker {channel}: dừng", flush=True)


if __name__ == "__main__":
    main()
