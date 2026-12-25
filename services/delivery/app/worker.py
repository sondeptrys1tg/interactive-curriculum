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

- Chịu tải (phần 2): trước khi gửi, lấy một token trong xô của tài khoản (app/ratelimit.py, dùng chung
  qua Redis cho mọi worker của kênh); hết token thì KHÔNG ACK, chờ rồi xử lý lại chính tin đó. Circuit breaker
  (app/breaker.py) cho mỗi (khoa, kênh): mở thì hoãn tin BREAKER_RESET_SECONDS mà không tăng số lần thử,
  nên máy chủ SMTP sập 5 phút không làm tin chết dần. Chỉ lỗi tạm thời (RetryLater, lỗi lạ) mới tính là một lần
  lỗi của breaker, trừ 429 (nền tảng vẫn sống, chỉ bảo chậm lại); lỗi vĩnh viễn là lỗi của người nhận, không phải của kênh. Chưa có hai file đó thì chạy như cũ
  (app/guards.py).

Chạy: python -m app.worker email   (hoặc telegram, teams, discord, zalo, messenger)
"""
import os
import random
import socket
import sys
import time

import redis

from . import accounts as acc
from . import adaptive, db
from .channels import SENDERS, AuthError, PermanentError, RetryLater, zalo_refresh
from .config import Config
from .crypto import KeyError_, aad_for
from .guards import Guards, NoBreaker
from .queue import DEAD_STREAM, GROUP, MAXLEN, Stopper, stream


def backoff(cfg, attempts):
    """Giây chờ trước lần thử tiếp theo: base·2^(n-1), tối đa backoff_max, cộng jitter để các worker không dồn cùng lúc.
    BACKOFF_JITTER=full: "full jitter" (phần B, adaptive.full_jitter do SON viết)."""
    if getattr(cfg, "backoff_jitter", adaptive.EQUAL) == adaptive.FULL:
        return adaptive.full_jitter(cfg.backoff_base, cfg.backoff_max, attempts, random.uniform)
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
                     "WHERE faculty = %s AND channel = 'zalo'", (box.seal(fresh, aad_for(account.faculty, "zalo")), account.faculty))
        account.config = fresh
        send(cfg, fresh, d)


class Throttled(Exception):
    """Hết token: chưa được gửi, chờ self.wait giây rồi xử lý lại chính tin này (không ACK)."""

    def __init__(self, wait):
        super().__init__(f"chờ {wait:.2f}s")
        self.wait = wait


def process(conn, cfg, delivery_id, send, r=None, accounts=None, guards=None):
    """Xử lý một tin. Trả về kết quả: sent, retry, dead, wait, skip, open (breaker đang mở).
    Ném Throttled khi tài khoản hết token (chưa đụng tới tin)."""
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
        guards = guards or Guards(cfg)
        wait = guards.wait(d["channel"], account.faculty, d["address"])
        if wait > 0:
            raise Throttled(wait)
        breaker = guards.breaker(account.faculty, d["channel"])
        if not breaker.allow():
            # Kênh của tài khoản này đang sập: không gọi, không tăng số lần thử, hẹn lại sau (có jitter để các tin
            # không cùng quay lại một lúc).
            _postpone(conn, delivery_id, cfg.breaker_reset + random.uniform(0, cfg.breaker_reset / 2),
                      f"mạch {d['channel']} ({account.faculty or 'chung'}) đang mở: tạm ngừng gửi")
            return "open"
        attempts = d["attempts"] + 1
        try:
            _send(conn, cfg, d, send, account, accounts.box)
        except AuthError as e:
            breaker.release()           # lỗi của tài khoản hoặc người nhận: không kết luận gì về kênh, trả lượt thử
            if account.faculty:
                mark_failing(conn, account.faculty, d["channel"], str(e))
                accounts.forget(account.faculty, d["channel"])
                _postpone(conn, delivery_id, WAIT_ACCOUNT, f"tài khoản của khoa lỗi: {e}")
                return "wait"
            error, delay = str(e), None
        except PermanentError as e:
            breaker.release()
            error, delay = str(e), None
        except RetryLater as e:
            if not e.throttled:     # 429: nền tảng vẫn sống, chỉ bảo chậm lại; không làm mở mạch
                breaker.record_failure()
            else:
                breaker.release()
                guards.report(d["channel"], account.faculty, d["address"], throttled=True)   # phần B: AIMD giảm tốc
            error, delay = str(e), max(backoff(cfg, attempts), e.after or 0)
        except Exception as e:  # noqa: BLE001  (lỗi không lường trước: coi là tạm thời)
            breaker.record_failure()
            error, delay = f"{type(e).__name__}: {e}", backoff(cfg, attempts)
        else:
            breaker.record_success()
            guards.report(d["channel"], account.faculty, d["address"], throttled=False)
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


def handle(conn, cfg, delivery_id, send, r, accounts, guards, stopper):
    """process() cho tới khi không còn bị giới hạn tốc độ (hoặc worker được yêu cầu dừng)."""
    while True:
        try:
            return process(conn, cfg, delivery_id, send, r, accounts, guards)
        except Throttled as t:
            if stopper.stop:
                return None   # chưa xử lý: không ACK, worker khác lấy lại
            time.sleep(min(t.wait, 1.0))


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
    adaptive.check_config(cfg)     # phần B: công tắc bật mà app/adaptive.py chưa có code thì dừng ngay, báo rõ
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
    guards = Guards(cfg, r)
    # Không có token bucket: giãn cách cục bộ như cũ (mỗi worker RATE_PER_SEC tin/giây).
    interval = 1 / cfg.rate_per_sec if cfg.rate_per_sec > 0 and not guards.bucket_enabled else 0
    stopper = Stopper()
    mode = ("token bucket chung qua Redis" if guards.bucket_enabled else
            f"giãn cách cục bộ {cfg.rate_per_sec}/s" if interval else "không giới hạn tốc độ")
    breaker = "không có breaker" if isinstance(guards.breaker(None, channel), NoBreaker) else "có circuit breaker"
    print(f"worker {channel}: bắt đầu ({consumer}; {mode}; {breaker})", flush=True)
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
                outcome = handle(conn, cfg, int(fields["id"]), send, r, accounts, guards, stopper)
                if outcome is None:
                    break
                if outcome != "skip":
                    print(f"worker {channel}: tin {fields['id']} → {outcome}", flush=True)
            r.xack(name, GROUP, msg_id)
    print(f"worker {channel}: dừng", flush=True)


if __name__ == "__main__":
    main()
