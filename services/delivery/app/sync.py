"""Đối soát (G4): đưa mỗi hệ thống đích về đúng phiên bản mới nhất của mỗi ngành, và giữ nó ở đó.

Khác với tin trong outbox (gửi một lần, quá số lần thử thì 'dead'), đồng bộ là trạng thái mong muốn:
    1. API nhận sự kiện phát hành → desire() ghi expected_version cho từng đích (cùng giao dịch với outbox).
       Sự kiện của phiên bản cũ hơn bản đang mong muốn thì bỏ qua, nên sự kiện tới sai thứ tự không kéo LMS lùi.
    2. Worker này lặp: lấy các dòng tới hạn, hỏi đích đang có phiên bản nào (observe).
         khớp                 → in_sync, hẹn kiểm tra lại sau SYNC_RECHECK_SECONDS (để bắt lệch do sửa tay)
         lệch, đích push      → đẩy (apply) rồi hỏi lại; đã khớp trước đó mà giờ lệch thì đếm drift
         lệch, đích observe   → waiting (không tự sửa được, chỉ báo)
         đích lỗi hoặc sập    → failing, thử lại theo backoff mũ, thưa nhất SYNC_BACKOFF_MAX_SECONDS; không bỏ cuộc
    Publish không chờ bước này và không rollback vì LMS sập: trang và thông báo vẫn đi, LMS tự bắt kịp khi sống lại.

Circuit breaker cho từng đích: nếu có app/breaker.py (lớp CircuitBreaker, SON tự viết, xem README) thì dùng,
không có thì dùng NoBreaker (luôn cho gọi). Breaker mở thì bỏ qua lần gọi, không tính là một lần lỗi.

Chạy: python -m app.sync
"""
import json
import random
import time

from . import db, targets
from .config import Config
from .queue import Stopper

# Hàm tự code số 3 của SON. Giao diện: CircuitBreaker(failure_threshold, reset_timeout), allow(),
# record_success(), record_failure(), state. Chưa có file thì chạy như không có breaker.
try:
    from .breaker import CircuitBreaker
except ImportError:
    CircuitBreaker = None

BATCH = 5
LEASE = 120   # giây; lớn hơn thời gian xử lý một lô (mỗi đích tối đa 2 lần gọi × SYNC_TIMEOUT_SECONDS)


class NoBreaker:
    state = "closed"

    def allow(self):
        return True

    def record_success(self):
        pass

    def record_failure(self):
        pass


def make_breaker(cfg):
    if CircuitBreaker is None:
        return NoBreaker()
    return CircuitBreaker(failure_threshold=cfg.breaker_threshold, reset_timeout=cfg.breaker_reset)


def payload_for(data):
    links = data.get("links") or {}
    return {"program": data["program"], "version": data["version"], "tag": data["tag"],
            "catalog_url": targets.catalog_url(links), "site_url": links.get("site") or "",
            "article_url": links.get("article") or ""}


def log(conn, target, program, tag, action, ok, detail=""):
    conn.execute("INSERT INTO sync_log (target, program, tag, action, ok, detail) VALUES (%s, %s, %s, %s, %s, %s)",
                 (target, program, tag, action, ok, detail[:1000]))


def desire(conn, data, cfg):
    """Ghi phiên bản mong muốn cho mọi đích của sự kiện. Gọi trong giao dịch nhận sự kiện. Trả về số đích đã cập nhật."""
    payload, n = payload_for(data), 0
    for t in targets.enabled(cfg, data):
        cur = conn.execute(
            "INSERT INTO sync_targets (target, program, tag, expected_version, payload, mode) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (target, program) DO UPDATE SET "
            "tag = EXCLUDED.tag, expected_version = EXCLUDED.expected_version, payload = EXCLUDED.payload, "
            "mode = EXCLUDED.mode, status = 'pending', attempts = 0, applies = 0, last_error = NULL, "
            "desired_at = now(), synced_at = NULL, next_check_at = now() "
            "WHERE string_to_array(sync_targets.expected_version, '.')::int[] "
            "    < string_to_array(EXCLUDED.expected_version, '.')::int[]",
            (t.name, data["program"], data["tag"], data["version"], json.dumps(payload), t.mode))
        if cur.rowcount:
            n += 1
            log(conn, t.name, data["program"], data["tag"], "desired", True, f"mong muốn {data['version']}")
        else:
            log(conn, t.name, data["program"], data["tag"], "ignored", True,
                f"bỏ qua {data['version']}: đã mong muốn phiên bản bằng hoặc mới hơn")
    return n


def backoff(cfg, attempts):
    return min(cfg.sync_backoff_max, cfg.sync_backoff_base * 2 ** max(attempts - 1, 0)) + random.uniform(0, cfg.sync_backoff_base / 2)


def step(row, target, breaker, cfg):
    """Một vòng đối soát cho một dòng sync_targets. Không đụng DB để test được:
    trả về (các cột cần cập nhật, next_in giây, danh sách (action, ok, detail) cho nhật ký)."""
    expected, program, payload = row["expected_version"], row["program"], row["payload"]
    if not breaker.allow():
        return ({"last_error": f"mạch ngắt: tạm không gọi {row['target']}"}, cfg.sync_backoff_base, [])

    def failed(e):
        breaker.record_failure()
        attempts = row["attempts"] + 1
        return ({"status": "failing", "attempts": attempts, "last_error": str(e)},
                backoff(cfg, attempts), [("error", False, str(e))])

    try:
        observed = target.observe(program, payload)
    except targets.TargetError as e:
        return failed(e)
    except Exception as e:  # noqa: BLE001  (lỗi không lường trước của một đích không được làm dừng worker)
        return failed(f"{type(e).__name__}: {e}")

    if observed == expected:
        breaker.record_success()
        upd = {"status": "in_sync", "observed_version": observed, "attempts": 0, "last_error": None}
        logs = []
        if row["status"] != "in_sync":
            upd["synced_at"] = True
            logs.append(("converged", True, f"đã khớp {expected}"))
        return upd, cfg.sync_recheck, logs

    logs, upd = [], {"observed_version": observed}
    if row["status"] == "in_sync":
        upd["drift_count"] = row["drift_count"] + 1
        logs.append(("drift", False, f"đích tự đổi thành {observed}, mong muốn {expected}"))

    if target.mode == "observe":
        breaker.record_success()   # đích vẫn trả lời, chỉ là chưa có bản mới
        attempts = row["attempts"] + 1
        msg = f"đích đang có {observed}, chờ {expected}" if observed else f"đích chưa có bản nào, chờ {expected}"
        if row["status"] != "waiting":
            logs.append(("waiting", False, msg))
        return {**upd, "status": "waiting", "attempts": attempts, "last_error": msg}, backoff(cfg, attempts), logs

    try:
        target.apply(program, payload)
        now = target.observe(program, payload)
    except targets.TargetError as e:
        u, nxt, l2 = failed(e)
        return {**upd, **u, "applies": row["applies"] + 1}, nxt, logs + l2
    except Exception as e:  # noqa: BLE001
        u, nxt, l2 = failed(f"{type(e).__name__}: {e}")
        return {**upd, **u, "applies": row["applies"] + 1}, nxt, logs + l2
    applies = row["applies"] + 1
    if now != expected:
        u, nxt, l2 = failed(f"đã đẩy {expected} nhưng đích vẫn báo {now}")
        return {**upd, **u, "applies": applies, "observed_version": now}, nxt, logs + l2
    breaker.record_success()
    return ({**upd, "status": "in_sync", "observed_version": now, "attempts": 0, "applies": applies, "last_error": None,
             "synced_at": True}, cfg.sync_recheck,
            logs + [("applied", True, f"đã đẩy {expected} (lần {applies})"), ("converged", True, f"đã khớp {expected}")])


COLUMNS = ("status", "observed_version", "attempts", "applies", "drift_count", "last_error")


def save(conn, row, upd, next_in):
    """Ghi kết quả, chỉ khi phiên bản mong muốn chưa đổi trong lúc đang gọi đích (nếu đã đổi thì desire() đã đặt lại
    dòng về pending, kết quả cũ bỏ đi). Trả về True nếu đã ghi."""
    sets = [f"{c} = %s" for c in COLUMNS if c in upd]
    args = [upd[c] for c in COLUMNS if c in upd]
    if upd.get("synced_at"):
        sets.append("synced_at = now()")
    sets += ["last_checked_at = now()", "next_check_at = now() + make_interval(secs => %s)"]
    cur = conn.execute(f"UPDATE sync_targets SET {', '.join(sets)} "
                       "WHERE target = %s AND program = %s AND expected_version = %s",
                       (*args, next_in, row["target"], row["program"], row["expected_version"]))
    return cur.rowcount == 1


def claim(conn):
    """Nhận các dòng tới hạn bằng cách dời next_check_at thêm LEASE giây rồi commit ngay, nên không giữ khóa dòng
    trong lúc gọi đích (API ghi phiên bản mới không phải chờ). Worker chết giữa chừng thì hết LEASE dòng tự tới hạn lại.
    SKIP LOCKED: nhiều worker chạy cùng lúc không nhận trùng."""
    with conn.transaction():
        return conn.execute(
            "WITH due AS (SELECT target, program FROM sync_targets WHERE next_check_at <= now() "
            "             ORDER BY next_check_at LIMIT %s FOR UPDATE SKIP LOCKED) "
            "UPDATE sync_targets s SET next_check_at = now() + make_interval(secs => %s) FROM due "
            "WHERE s.target = due.target AND s.program = due.program RETURNING s.*", (BATCH, LEASE)).fetchall()


def run_once(conn, cfg, breakers):
    rows = claim(conn)
    for row in rows:
        target = targets.by_name(cfg, row["target"])
        if target is None:
            save(conn, row, {"last_error": "đích này chưa được cấu hình"}, cfg.sync_recheck)
            continue
        breaker = breakers.setdefault(row["target"], make_breaker(cfg))
        upd, next_in, logs = step(row, target, breaker, cfg)
        if not save(conn, row, upd, next_in):
            continue   # vừa có phiên bản mới hơn: vòng sau xử lý
        for action, ok, detail in logs:
            log(conn, row["target"], row["program"], row["tag"], action, ok, detail)
            print(f"sync: {row['target']}/{row['program']} {action}: {detail}", flush=True)
    return len(rows)


def main():
    cfg = Config()
    db.migrate(cfg.database_url)
    conn = db.connect(cfg.database_url)
    conn.autocommit = True
    stopper, breakers = Stopper(), {}
    kind = "CircuitBreaker từ app/breaker.py" if CircuitBreaker else "không có circuit breaker"
    print(f"sync: bắt đầu ({kind}; LMS {'có' if cfg.lms_url else 'chưa cấu hình'}; "
          f"Pages {'có' if cfg.sync_pages else 'tắt'})", flush=True)
    while not stopper.stop:
        n = run_once(conn, cfg, breakers)
        time.sleep(0.1 if n else 1)
    print("sync: dừng", flush=True)


if __name__ == "__main__":
    main()
