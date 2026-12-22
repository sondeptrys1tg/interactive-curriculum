#!/usr/bin/env python3
"""Thử tải Delivery Service: 10.000 người nhận, 4 ngành phát hành CÙNG LÚC, đo và (tùy chọn) tiêm lỗi.

    docker compose -f compose.yaml -f compose.test.yaml -f compose.load.yaml up -d --build --wait
    python tests/load/fanout.py --recipients 10000 --out experiments/x.json
    python tests/load/fanout.py --fault smtp-down --fault-seconds 300     # máy chủ email sập 5 phút
    python tests/load/fanout.py --fault kill-worker                      # giết một worker email lúc đã gửi 30%
    python tests/load/fanout.py --fault redis-restart                    # khởi động lại Redis lúc đã gửi 30%
    python tests/load/fanout.py --workers 3                              # 3 worker cho mỗi kênh cá nhân
    python tests/load/fanout.py --fault limit-drop                       # phần B: nền tảng hạ giới hạn còn 1/2
    python tests/load/fanout.py --fault smtp-flaky --fault-seconds 300   # phần B: email lỗi xen kẽ 50% trong 5 phút

Các bước: xóa dữ liệu cũ (CHỈ dùng trên stack thử, cần --yes nếu DB không phải localhost) → hai khoa kết nối kênh
(cntt: cs, ds; dtvt: ce, ne; mỗi khoa một token riêng) → máy chủ giả bật giới hạn tốc độ như nền tảng thật → nạp
người nhận → gửi 4 sự kiện song song → chờ mọi tin sent/dead → đo:
    - số tin theo kênh, so với số tin tính trước bằng messages.plan() trên TOÀN BỘ người nhận (kiểm tra chọn trước
      trong SQL không bỏ sót ai)
    - thời gian POST /events, thời gian tới tin cuối, độ trễ p50/p95 (sent_at - created_at) theo kênh và theo loại
      người nhận (trực tiếp đi trước theo dõi?)
    - số lần nền tảng trả quá tải (429), số tin dead, số lần thử bị phí (attempts - sent)
    - mất/trùng: email đếm theo Message-ID trong Mailpit, kênh chat đếm ở máy chủ giả
Lỗi tiêm: smtp-down = máy chủ email trả 451 cho mọi thư trong N giây (Mailpit chaos); kill-worker = docker kill một
worker email lúc đã gửi 30% rồi bật lại sau 5 giây; redis-restart = khởi động lại Redis lúc đã gửi 30%.
Ca cho phần B (gửi tự điều chỉnh, app/adaptive.py): limit-drop = lúc đã gửi 30%, máy chủ giả hạ giới hạn của mọi kênh
chat còn một nửa (RATE_PER_SEC cấu hình sẵn thành quá cao, như khi không biết đúng giới hạn); smtp-flaky = máy chủ
email trả 451 cho 50% số thư trong N giây (lỗi xen kẽ: breaker đếm lỗi liên tiếp khó mở).
Kết quả: JSON (--out) và bảng markdown (--summary, để ghi vào GitHub Step Summary).
Mã thoát: 0 ổn, 1 có tin mất/trùng/số tin sai, 3 hết giờ chưa gửi xong.
"""
import argparse
import hashlib
import hmac
import json
import os
import shlex
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
SERVICE = HERE.parents[1]
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(HERE))

import seed

API = os.environ.get("API_URL", "http://localhost:8080")
MAILPIT = os.environ.get("MAILPIT_URL", "http://localhost:8025")
MOCK = os.environ.get("MOCK_URL", "http://localhost:9000")
MOCK_IN = "http://mock-chat:9000"
DB = os.environ.get("E2E_DATABASE_URL", "postgresql://delivery:delivery@localhost:5432/delivery")
COMPOSE = os.environ.get("COMPOSE", "docker compose -f compose.yaml -f compose.test.yaml -f compose.load.yaml")
SECRET, ADMIN_H = "test-secret", {"Authorization": "Bearer test-admin"}
VERSION = "2099.1"
FACULTIES = {"cntt": ["cs", "ds"], "dtvt": ["ce", "ne"]}
# Giới hạn của máy chủ giả, cho MỖI tài khoản (token bot, OA, trang, webhook): [số yêu cầu, trong bao nhiêu giây].
# Telegram ~30 tin/giây mỗi bot; Discord 5 yêu cầu/2 giây mỗi webhook (cả hai theo tài liệu của nền tảng).
# Zalo OA và Messenger không công bố con số cố định (tùy hạn mức của OA/trang): chọn 20/giây và 40/giây cho thí nghiệm.
LIMITS = {"telegram": [30, 1], "discord": [5, 2], "zalo": [20, 1], "messenger": [40, 1]}
PERSONAL_WORKERS = ("worker-email", "worker-telegram", "worker-zalo", "worker-messenger")
KIND_GROUP = {"sinh viên": "trực tiếp (0)", "sinh viên (gián tiếp)": "gián tiếp (1)", "giảng viên": "giảng viên (1)",
              "theo dõi môn": "theo dõi môn (1)", "theo dõi": "theo dõi ngành (2)", "kênh chung": "kênh chung (1)"}


def http(method, url, body=None, headers=None, raw=None, timeout=120):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        text, status = e.read(), e.code
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text.decode(errors="replace")


def compose(*args, check=True):
    cmd = shlex.split(COMPOSE) + list(args)
    p = subprocess.run(cmd, cwd=SERVICE, capture_output=True, text=True, check=False)
    if check and p.returncode:
        raise RuntimeError(f"{' '.join(cmd)}: {p.stderr.strip()[-500:]}")
    return p.stdout


def log(msg):
    print(f"[{datetime.now(UTC).astimezone().strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------- chuẩn bị

def reset(conn):
    conn.execute("TRUNCATE deliveries, digest_items, digest_runs, events, subscribers CASCADE")
    http("DELETE", f"{MAILPIT}/api/v1/messages")
    http("POST", f"{MOCK}/admin/reset", {})
    status, body = http("POST", f"{MOCK}/admin/limits", LIMITS)
    assert status == 200, body


def connect_faculties():
    for fac, progs in FACULTIES.items():
        status, body = http("PUT", f"{API}/faculties/{fac}/programs", {"programs": progs}, ADMIN_H)
        assert status == 200, body
        configs = {
            "telegram": {"token": f"tg-{fac}", "chat_id": f"-{fac}"},
            "zalo": {"access_token": f"zalo-{fac}"},
            "messenger": {"page_token": f"page-{fac}"},
            "discord": {"webhooks": {p: f"{MOCK_IN}/discord/{i}/hook-{fac}-{p}" for i, p in enumerate(progs, 1)}},
        }
        for ch, config in configs.items():
            status, body = http("PUT", f"{API}/faculties/{fac}/channels/{ch}", {"config": config, "actor": "load"},
                                ADMIN_H)
            assert status == 200, f"{fac}/{ch}: {body}"
    return configs


def expected_counts(population, events):
    """Số tin mỗi kênh tính bằng messages.plan() trên toàn bộ người nhận (không chọn trước), như API cũ."""
    from app import messages
    from app.config import Config
    cfg = replace(Config(), public_url="http://localhost:8080")
    rows = []
    for kind, key in (("student", "students"), ("teacher", "teachers"), ("follower", "followers")):
        for p in population[key]:
            rows.append({"id": p["id"], "kind": kind, "name": p["name"], "email": p["email"],
                         "program": p.get("program") if kind == "student" else None,
                         "courses": p.get("plan", []) if kind == "student" else p.get("courses", []),
                         "telegram_chat_id": p.get("telegram_chat_id"), "zalo_user_id": p.get("zalo_user_id"),
                         "messenger_psid": p.get("messenger_psid"), "channels": p["channels"],
                         "programs": [x.lower() for x in p.get("programs", [])], "mode": p.get("mode", "affected"),
                         "frequency": p.get("frequency", "now"), "active": True, "confirmed": True, "token": "t"})
    out = {}
    for data in events:
        fac = next(f for f, ps in FACULTIES.items() if data["program"] in ps)
        accounts = {"email": {"host": "mailpit"}, "teams": {"webhook": "x"}, "telegram": {"chat_id": f"-{fac}"},
                    "zalo": {}, "messenger": {}, "discord": {"webhooks": {data["program"]: "x"}}}
        planned = messages.plan(data, rows, cfg, accounts)
        counts = {}
        for m in planned["messages"]:
            counts[m["channel"]] = counts.get(m["channel"], 0) + 1
        out[data["tag"]] = {"messages": counts, "digest": len(planned["digest"])}
    return out


def post_event(data):
    event = {"specversion": "1.0", "id": data["tag"], "source": "load-test", "type": "org.interactive-curriculum.release.published",
             "subject": data["tag"], "time": datetime.now(UTC).isoformat(), "datacontenttype": "application/json",
             "data": data}
    body = json.dumps(event, ensure_ascii=False).encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    t = time.monotonic()
    status, resp = http("POST", f"{API}/events", raw=body, headers={"X-Signature-256": sig})
    return {"tag": data["tag"], "status": status, "seconds": round(time.monotonic() - t, 3), "response": resp}


# ---------------------------------------------------------------- tiêm lỗi

def progress(conn, tags):
    rows = conn.execute("SELECT status, count(*) AS n FROM deliveries WHERE event_id = ANY(%s) GROUP BY status",
                        (tags,)).fetchall()
    return {r[0]: r[1] for r in rows}


def wait_progress(conn, tags, fraction, channel="email", timeout=600):
    end = time.time() + timeout
    while time.time() < end:
        row = conn.execute("SELECT count(*) FILTER (WHERE status = 'sent'), count(*) FROM deliveries "
                           "WHERE event_id = ANY(%s) AND channel = %s", (tags, channel)).fetchone()
        if row[1] and row[0] >= fraction * row[1]:
            return
        time.sleep(0.2)


def fault_thread(kind, seconds, tags, timeline):
    conn = psycopg.connect(DB, autocommit=True)

    def mark(what):
        timeline.append({"at": time.time(), "what": what})
        log(what)

    if kind == "smtp-down":
        # Mailpit "chaos": mọi thư bị trả 451 (lỗi tạm thời, như máy chủ quá tải hoặc đang bảo trì). Không dừng hẳn
        # container: khi đó tên mailpit không còn trong DNS của Docker và mỗi lần thử phải chờ tra DNS, khác với máy
        # chủ thật bị sập (từ chối kết nối ngay); dừng hẳn cũng xóa hộp thư nên không đếm được mất/trùng.
        time.sleep(2)
        status, body = http("PUT", f"{MAILPIT}/api/v1/chaos", {"Sender": {"ErrorCode": 451, "Probability": 100}})
        assert status == 200, f"cần MP_ENABLE_CHAOS=true (compose.load.yaml): {body}"
        mark(f"máy chủ email trả 451 cho mọi thư ({seconds}s)")
        time.sleep(seconds)
        http("PUT", f"{MAILPIT}/api/v1/chaos", {})
        mark("máy chủ email nhận thư lại")
    elif kind == "smtp-flaky":
        time.sleep(2)
        status, body = http("PUT", f"{MAILPIT}/api/v1/chaos", {"Sender": {"ErrorCode": 451, "Probability": 50}})
        assert status == 200, f"cần MP_ENABLE_CHAOS=true (compose.load.yaml): {body}"
        mark(f"máy chủ email trả 451 cho 50% số thư ({seconds}s)")
        time.sleep(seconds)
        http("PUT", f"{MAILPIT}/api/v1/chaos", {})
        mark("máy chủ email nhận thư bình thường")
    elif kind == "limit-drop":
        wait_progress(conn, tags, 0.3, channel="zalo")
        half = {ch: [max(1, n // 2), w] for ch, (n, w) in LIMITS.items()}
        status, body = http("POST", f"{MOCK}/admin/limits", {**half, "_keep_counts": True})
        assert status == 200, body
        mark(f"nền tảng hạ giới hạn còn một nửa: {json.dumps(half)}")
    elif kind == "kill-worker":
        wait_progress(conn, tags, 0.3)
        ids = compose("ps", "-q", "worker-email").split()
        subprocess.run(["docker", "kill", ids[0]], check=True, capture_output=True)
        mark(f"kill worker-email {ids[0][:12]} lúc đã gửi 30% email")
        time.sleep(seconds or 5)
        subprocess.run(["docker", "start", ids[0]], check=True, capture_output=True)
        mark("worker-email chạy lại")
    elif kind == "redis-restart":
        wait_progress(conn, tags, 0.3)
        mark("khởi động lại Redis lúc đã gửi 30% email")
        compose("restart", "redis")
        mark("Redis chạy lại")


# ---------------------------------------------------------------- đo

def q(conn, sql, params):
    cur = conn.execute(sql, params)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


LAT = ("round(percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM sent_at - created_at)) "
       "FILTER (WHERE status = 'sent')::numeric, 2) AS p50, "
       "round(percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM sent_at - created_at)) "
       "FILTER (WHERE status = 'sent')::numeric, 2) AS p95")


def mailpit_ids():
    ids, start = [], 0
    while True:
        status, body = http("GET", f"{MAILPIT}/api/v1/messages?start={start}&limit=1000")
        if status != 200:
            return None
        msgs = body.get("messages") or []
        ids += [m.get("MessageID", "").strip("<>") for m in msgs]
        start += len(msgs)
        if not msgs or start >= body.get("total", 0):
            return ids


def measure(conn, tags, t0):
    out = {}
    out["by_channel"] = q(conn, f"""
        SELECT channel, count(*) AS messages, count(*) FILTER (WHERE status = 'sent') AS sent,
               count(*) FILTER (WHERE status = 'dead') AS dead, sum(attempts) AS attempts, {LAT},
               round(extract(epoch FROM max(sent_at) - %s)::numeric, 1) AS last_after_s
        FROM deliveries WHERE event_id = ANY(%s) GROUP BY channel ORDER BY channel""", (t0, tags))
    out["by_kind"] = q(conn, f"""
        SELECT kind, count(*) AS messages, {LAT} FROM deliveries
        WHERE event_id = ANY(%s) AND channel = 'email' GROUP BY kind ORDER BY p95""", (tags,))
    for r in out["by_kind"]:
        r["group"] = KIND_GROUP.get(r["kind"], r["kind"])
    total = q(conn, f"""
        SELECT count(*) AS messages, count(*) FILTER (WHERE status = 'sent') AS sent,
               count(*) FILTER (WHERE status = 'dead') AS dead, sum(attempts) AS attempts, {LAT},
               round(extract(epoch FROM max(sent_at) - %s)::numeric, 1) AS last_after_s
        FROM deliveries WHERE event_id = ANY(%s)""", (t0, tags))[0]
    total["wasted_attempts"] = int(total["attempts"] or 0) - int(total["sent"] or 0)
    out["total"] = total

    _, mock = http("GET", f"{MOCK}/admin/stats")
    out["rate_limited_429"] = mock.get("limited", {})
    chat = {}
    for ch, st in mock.get("channels", {}).items():
        sent = next((r["sent"] for r in out["by_channel"] if r["channel"] == ch), 0)
        chat[ch] = {"sent_db": sent, "received": st["received"], "unique": st["unique"],
                    "duplicates": st["duplicates"], "lost": max(0, sent - st["unique"])}
    out["chat"] = chat
    want = {r[0].replace("|", ".") + "@curriculum" for r in conn.execute(
        "SELECT idem_key FROM deliveries WHERE event_id = ANY(%s) AND channel = 'email' AND status = 'sent'",
        (tags,)).fetchall()}
    got = mailpit_ids() or []
    mine = [i for i in got if i in want]
    out["email"] = {"sent_db": len(want), "received": len(mine), "unique": len(set(mine)),
                    "duplicates": len(mine) - len(set(mine)), "lost": len(want - set(mine))}
    return out


def worker_info():
    info = {}
    for svc in (*PERSONAL_WORKERS, "worker-discord"):
        ids = compose("ps", "-q", svc, check=False).split()
        lines = [x for x in compose("logs", "--no-log-prefix", svc, check=False).splitlines() if "bắt đầu" in x]
        info[svc] = {"replicas": len(ids), "start_line": lines[-1] if lines else ""}
    return info


def table(res):
    t, rows = res["metrics"]["total"], []
    rows.append("| Chỉ số | Giá trị |\n|---|---|")
    rows.append(f"| Người nhận | {res['recipients']:,} |")
    rows.append(f"| Tin tạo ra (4 sự kiện) | {t['messages']:,} (bản tin tuần: {res['digest_items']:,} mục) |")
    rows.append(f"| POST /events (chậm nhất, 4 cùng lúc) | {max(e['seconds'] for e in res['events']):.2f} s |")
    rows.append(f"| Tới tin cuối cùng | {t['last_after_s']} s |")
    rows.append(f"| Độ trễ p50 / p95 | {t['p50']} s / {t['p95']} s |")
    direct = next((k for k in res["metrics"]["by_kind"] if k["kind"] == "sinh viên"), None)
    follow = next((k for k in res["metrics"]["by_kind"] if k["kind"] == "theo dõi"), None)
    if direct and follow:
        rows.append(f"| p95 email trực tiếp / theo dõi ngành | {direct['p95']} s / {follow['p95']} s |")
    rows.append(f"| Quá tải 429 từ nền tảng | {sum(res['metrics']['rate_limited_429'].values())} "
                f"({json.dumps(res['metrics']['rate_limited_429'])}) |")
    rows.append(f"| Tin dead / lần thử phí | {t['dead']} / {t['wasted_attempts']} |")
    lost = sum(c["lost"] for c in res["metrics"]["chat"].values()) + res["metrics"]["email"].get("lost", 0)
    dup = sum(c["duplicates"] for c in res["metrics"]["chat"].values()) + res["metrics"]["email"].get("duplicates", 0)
    rows.append(f"| Mất / trùng | {lost} / {dup} |")
    rows.append(f"| Số tin đúng như tính trước | {'có' if res['counts_match'] else 'KHÔNG'} |")
    workers = ", ".join(f"{k.removeprefix('worker-')}×{v['replicas']}" for k, v in res["workers"].items())
    head = f"**{res['label'] or 'thử tải'}**: {res['recipients']:,} người, lỗi tiêm: {res['fault']}, worker: {workers}"
    chan = ["| Kênh | Tin | Sent | Dead | Lần thử | p50 | p95 | Tin cuối sau |", "|---|---|---|---|---|---|---|---|"]
    for r in res["metrics"]["by_channel"]:
        chan.append(f"| {r['channel']} | {r['messages']} | {r['sent']} | {r['dead']} | {r['attempts']} | {r['p50']} | "
                    f"{r['p95']} | {r['last_after_s']} s |")
    return "\n".join([head, "", *rows, "", *chan])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recipients", type=int, default=10_000)
    ap.add_argument("--fault", choices=("none", "smtp-down", "kill-worker", "redis-restart", "limit-drop", "smtp-flaky"),
                    default="none")
    ap.add_argument("--fault-seconds", type=int, default=0, help="smtp-down, smtp-flaky: số giây lỗi (mặc định 300)")
    ap.add_argument("--workers", type=int, default=0, help="số worker mỗi kênh cá nhân (0 = giữ nguyên)")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--label", default="")
    ap.add_argument("--out")
    ap.add_argument("--summary", help="ghi bảng markdown vào file này (vd. $GITHUB_STEP_SUMMARY)")
    ap.add_argument("--tokens", default=str(HERE / "out" / "tokens.json"), help="token trang tự quản lý cho k6")
    ap.add_argument("--yes", action="store_true", help="cho xóa dữ liệu kể cả khi DB không phải localhost")
    args = ap.parse_args()
    if "localhost" not in DB and "127.0.0.1" not in DB and not args.yes:
        sys.exit("Script này XÓA người nhận và tin trong DB. Chỉ chạy trên stack thử; thêm --yes nếu chắc chắn.")
    if args.fault in ("smtp-down", "smtp-flaky") and not args.fault_seconds:
        args.fault_seconds = 300

    if args.workers:
        compose("up", "-d", "--no-recreate", *[f"--scale={w}={args.workers}" for w in PERSONAL_WORKERS])
        log(f"{args.workers} worker cho mỗi kênh cá nhân")
    conn = psycopg.connect(DB, autocommit=True)
    reset(conn)
    connect_faculties()
    programs = seed.load_programs()
    population = seed.people(args.recipients, programs=programs)
    t = time.monotonic()
    status, body = http("POST", f"{API}/subscribers/import", population, ADMIN_H, timeout=600)
    import_s = round(time.monotonic() - t, 2)
    assert status == 200, body
    log(f"nạp {body['upserted']} người nhận trong {import_s}s")
    tokens = [r[0] for r in conn.execute("SELECT token FROM subscribers ORDER BY id").fetchall()]
    Path(args.tokens).parent.mkdir(parents=True, exist_ok=True)
    Path(args.tokens).write_text(json.dumps(tokens), encoding="utf-8")

    events = [seed.event_data(p, VERSION, programs) for p in seed.PROGRAMS]
    tags = [e["tag"] for e in events]
    expected = expected_counts(population, events)
    timeline = []
    t0 = conn.execute("SELECT clock_timestamp()").fetchone()[0]
    start = time.time()
    with ThreadPoolExecutor(len(events)) as pool:
        posted = list(pool.map(post_event, events))
    for p in posted:
        log(f"POST /events {p['tag']}: HTTP {p['status']} trong {p['seconds']}s → {p['response']}")
    if args.fault != "none":
        th = threading.Thread(target=fault_thread, args=(args.fault, args.fault_seconds, tags, timeline), daemon=True)
        th.start()

    samples, done = [], False
    while time.time() - start < args.timeout:
        st = progress(conn, tags)
        samples.append({"t": round(time.time() - start, 1), **st})
        if not st.get("pending") and not st.get("queued") and (args.fault == "none" or not th.is_alive()):
            done = True
            break
        if len(samples) % 10 == 0:
            log(f"tiến độ: {st}")
        time.sleep(1)

    created = {}
    for r in conn.execute("SELECT event_id, channel, count(*) FROM deliveries WHERE event_id = ANY(%s) "
                          "GROUP BY 1, 2", (tags,)).fetchall():
        created.setdefault(r[0], {})[r[1]] = r[2]
    digest = conn.execute("SELECT count(*) FROM digest_items WHERE event_id = ANY(%s)", (tags,)).fetchone()[0]
    counts_match = all(created.get(tag, {}) == expected[tag]["messages"] for tag in tags) and \
        digest == sum(e["digest"] for e in expected.values())
    res = {"label": args.label, "recipients": args.recipients, "fault": args.fault, "fault_seconds": args.fault_seconds,
           "finished": done, "import_seconds": import_s, "events": posted, "expected": expected, "created": created,
           "digest_items": digest, "counts_match": counts_match, "workers": worker_info(),
           "metrics": measure(conn, tags, t0),
           "faults": [{"t": round(x["at"] - start, 1), "what": x["what"]} for x in timeline],
           "samples": samples[::max(1, len(samples) // 300)],
           "commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                    cwd=SERVICE, check=False).stdout.strip(),
           "date": datetime.now(UTC).isoformat(timespec="seconds")}
    md = table(res)
    print(md)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(md + "\n\n")
    m = res["metrics"]
    bad = not counts_match or any(c["lost"] or c["duplicates"] for c in m["chat"].values()) or \
        m["email"].get("lost") or m["email"].get("duplicates")
    if not done:
        log("HẾT GIỜ: còn tin chưa gửi xong")
        sys.exit(3)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
