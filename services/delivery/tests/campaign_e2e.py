#!/usr/bin/env python3
"""Test end-to-end chiến dịch nội dung (ADR 0023) trên stack Docker Compose thật (compose.yaml + compose.test.yaml,
CAMPAIGN_INTERVAL_SECONDS=1).

    docker compose -f compose.yaml -f compose.test.yaml up -d --build --wait
    python tests/campaign_e2e.py

Các tình huống:
  1. Đầu vào sai bị từ chối (giờ đã qua, ngành lạ); bản nháp chưa duyệt thì tới giờ cũng không đăng, và quá giờ thì
     không duyệt được nữa.
  2. Người soạn không tự duyệt được; người duyệt khác thì được.
  3. Bài tới giờ được đăng đúng thứ tự: kênh chung của khoa (Telegram, Discord) và đúng người đăng ký "mọi tin của
     ngành, nhận ngay"; người chỉ muốn tin liên quan, người chọn bản tin tuần không nhận.
  4. Hủy giữa chừng: bài chưa tới giờ thành 'cancelled', không đăng nữa; chạy lại không gửi trùng.
  5. Người hủy nhận trước giờ đăng thì không nhận bài (người nhận chọn lúc tới giờ, không chọn lúc duyệt).
  6. /metrics có số bài theo trạng thái.
"""
import json
import sys
import time
from datetime import UTC, datetime, timedelta

import psycopg
from distribution_e2e import ADMIN_H, API, DB, MAILPIT, MOCK, MOCK_IN, check, failures, http, inbox, wait

FACULTY = "cntt"
results = {}


def at(seconds):
    return (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def post(seconds, title, body="Nội dung bài.", link=""):
    return {"send_at": at(seconds), "title": title, "body": body, "link": link}


def create(posts, audience=("group", "followers"), actor="soan@khoa", **over):
    return http("POST", f"{API}/campaigns", {"program": "cs", "title": "Giới thiệu CS", "audience": list(audience),
                                             "posts": posts, "actor": actor, "faculty": FACULTY, **over}, ADMIN_H)


def statuses(cid):
    _, c = http("GET", f"{API}/campaigns/{cid}", headers=ADMIN_H)
    return c["status"], [p["status"] for p in c["posts"]]


def main():
    end = time.time() + 90
    while time.time() < end:
        try:
            if http("GET", f"{API}/healthz")[0] == 200:
                break
        except OSError:
            time.sleep(1)
    conn = psycopg.connect(DB, autocommit=True)
    conn.execute("TRUNCATE deliveries, campaign_posts, campaigns, channel_accounts, program_faculties, channel_audit")
    conn.execute("DELETE FROM subscribers WHERE id LIKE 'CAMP-%'")
    http("POST", f"{MOCK}/admin/reset", {})
    http("DELETE", f"{MAILPIT}/api/v1/messages")

    http("PUT", f"{API}/faculties/{FACULTY}/programs", {"programs": ["cs"]}, ADMIN_H)
    for ch, config in {"telegram": {"token": "khoa-telegram-token", "chat_id": "-300"},
                       "discord": {"webhooks": {"cs": f"{MOCK_IN}/discord/1/khoa-discord-token"}}}.items():
        status, _ = http("PUT", f"{API}/faculties/{FACULTY}/channels/{ch}", {"config": config, "actor": "duyet@khoa"},
                         ADMIN_H)
        check(status == 200, f"khoa kết nối {ch}")
    people = {"followers": [
        {"id": "CAMP-ALL", "name": "Theo dõi CS", "email": "camp-all@example.test", "programs": ["cs"], "mode": "all"},
        {"id": "CAMP-AFF", "name": "Chỉ liên quan", "email": "camp-aff@example.test", "programs": ["cs"],
         "mode": "affected"},
        {"id": "CAMP-WEEK", "name": "Bản tin tuần", "email": "camp-week@example.test", "programs": ["cs"], "mode": "all",
         "frequency": "weekly"},
        {"id": "CAMP-LEAVE", "name": "Sẽ hủy nhận", "email": "camp-leave@example.test", "programs": ["cs"], "mode": "all"}]}
    status, body = http("POST", f"{API}/subscribers/import", people, ADMIN_H)
    check(status == 200, f"nạp 4 người theo dõi ({body})")

    print("1. Đầu vào sai, bản nháp không tự đăng")
    status, body = create([post(-60, "Đã qua")])
    check(status == 400 and "đã qua" in body["detail"], f"giờ đăng đã qua → 400 ({body})")
    status, body = create([post(60, "a")], program="xx")
    check(status == 400 and "Ngành" in body["detail"], "ngành lạ → 400")
    status, draft = create([post(2, "Nháp")])
    check(status == 201 and draft["status"] == "draft" and draft["faculty"] == FACULTY, "tạo bản nháp, thuộc khoa cntt")
    time.sleep(4)
    n = conn.execute("SELECT count(*) FROM deliveries WHERE campaign_post_id IS NOT NULL").fetchone()[0]
    check(n == 0, f"bản nháp quá giờ vẫn không đăng ({n} tin)")
    status, body = http("POST", f"{API}/campaigns/{draft['id']}/approve", {"actor": "duyet@khoa"}, ADMIN_H)
    check(status == 409 and "đã qua" in body["detail"], f"bản nháp quá giờ không duyệt được ({body})")
    http("POST", f"{API}/campaigns/{draft['id']}/cancel", {"actor": "soan@khoa"}, ADMIN_H)

    print("2. Duyệt")
    status, c = create([post(4, "Bài 1: Điểm nổi bật", link="https://example.test/cs.html"),
                        post(8, "Bài 2: Môn hot nhất ngành"),
                        post(3600, "Bài 3: Các môn nền tảng")])
    check(status == 201 and len(c["posts"]) == 3, "tạo chiến dịch 3 bài")
    cid = c["id"]
    status, body = http("POST", f"{API}/campaigns/{cid}/approve", {"actor": "SOAN@khoa"}, ADMIN_H)
    check(status == 409 and "khác người soạn" in body["detail"], "người soạn không tự duyệt được")
    status, body = http("POST", f"{API}/campaigns/{cid}/approve", {"actor": "duyet@khoa"}, ADMIN_H)
    check(status == 200 and body["status"] == "scheduled" and body["approved_by"] == "duyet@khoa", "người duyệt khác: scheduled")

    print("3. Đăng đúng giờ, đúng người")
    t0 = time.time()
    first = wait(lambda: statuses(cid)[1][0] == "released", "bài 1 được đăng", 20)
    check(bool(first) and statuses(cid)[1][1] == "waiting", "bài 1 đăng trước, bài 2 còn chờ")
    wait(lambda: statuses(cid)[1][1] == "released", "bài 2 được đăng", 20)
    results["post2_released_after_seconds"] = round(time.time() - t0, 1)

    def sent():
        rows = conn.execute("SELECT p.seq, d.channel, d.recipient, d.status FROM deliveries d JOIN campaign_posts p "
                            "ON p.id = d.campaign_post_id WHERE p.campaign_id = %s", (cid,)).fetchall()
        return rows if rows and all(r[3] == "sent" for r in rows) and {r[0] for r in rows} == {1, 2} else None
    rows = wait(sent, "tin của bài 1, 2 gửi xong", 30) or []
    got = sorted({(r[1], r[2]) for r in rows})
    check(got == [("discord", "broadcast"), ("email", "CAMP-ALL"), ("email", "CAMP-LEAVE"), ("teams", "broadcast"),
                  ("telegram", "broadcast")],
          f"mỗi bài: Telegram, Discord của khoa, Teams chung, email cho 2 người theo dõi mọi tin ({got})")
    check(len(rows) == 10, f"2 bài x 5 tin = 10 tin ({len(rows)})")
    check(not inbox("camp-aff@example.test") and not inbox("camp-week@example.test"),
          "người chỉ muốn tin liên quan và người chọn bản tin tuần không nhận")
    _, mock = http("GET", f"{MOCK}/admin/messages")
    tg = [m["text"] for m in mock["telegram"] if m["chat_id"] == "-300"]
    check(len(tg) == 2 and tg[0].startswith("[CS] Bài 1") and "https://example.test/cs.html" in tg[0],
          "nhóm Telegram của khoa nhận bài 1 rồi bài 2, có link")
    check(len(mock["discord"]) == 2 and all(m["token"] == "khoa-discord-token" for m in mock["discord"]),
          "Discord đi bằng webhook của khoa")
    mails = inbox("camp-all@example.test", "[CS] Bài")
    check(len(mails) == 2, f"người theo dõi nhận 2 email ({len(mails)})")

    print("4. Hủy giữa chừng, chạy lại không trùng")
    status, body = http("POST", f"{API}/campaigns/{cid}/cancel", {"actor": "duyet@khoa"}, ADMIN_H)
    check(status == 200 and body["cancelled_posts"] == 1 and body["status"] == "cancelled", f"hủy: 1 bài chưa đăng ({body.get('cancelled_posts')})")
    check(statuses(cid)[1] == ["released", "released", "cancelled"], "bài 3 thành cancelled")
    conn.execute("UPDATE campaign_posts SET send_at = now() - interval '1 second' WHERE campaign_id = %s AND seq = 3", (cid,))
    _, body = http("POST", f"{API}/campaigns/run", {}, ADMIN_H)
    check(body["released"] == 0, "bài đã hủy không đăng dù tới giờ")
    conn.execute("UPDATE campaign_posts SET status = 'waiting' WHERE campaign_id = %s AND seq = 1", (cid,))
    conn.execute("UPDATE campaigns SET status = 'scheduled' WHERE id = %s", (cid,))
    _, body = http("POST", f"{API}/campaigns/run", {}, ADMIN_H)
    n = conn.execute("SELECT count(*) FROM deliveries d JOIN campaign_posts p ON p.id = d.campaign_post_id "
                     "WHERE p.campaign_id = %s AND p.seq = 1", (cid,)).fetchone()[0]
    check(body["released"] == 1 and body["messages"] == 0 and n == 5,
          f"đăng lại bài 1 (giả lập chạy lặp): 0 tin mới, vẫn 5 tin (idem_key) ({body}, {n})")
    conn.execute("UPDATE campaigns SET status = 'cancelled' WHERE id = %s", (cid,))

    print("5. Hủy nhận trước giờ đăng")
    status, c2 = create([post(4, "Bài sau khi hủy nhận")], audience=["followers"])
    http("POST", f"{API}/campaigns/{c2['id']}/approve", {"actor": "duyet@khoa"}, ADMIN_H)
    token = conn.execute("SELECT token FROM subscribers WHERE id = 'CAMP-LEAVE'").fetchone()[0]
    http("POST", f"{API}/unsubscribe?token={token}", {})
    wait(lambda: statuses(c2["id"])[0] == "done", "chiến dịch 2 đăng xong", 20)
    who = sorted(r[0] for r in conn.execute("SELECT recipient FROM deliveries d JOIN campaign_posts p ON "
                                            "p.id = d.campaign_post_id WHERE p.campaign_id = %s", (c2["id"],)).fetchall())
    check(who == ["CAMP-ALL"], f"chỉ người còn đăng ký nhận bài, người vừa hủy không nhận ({who})")

    print("6. Danh sách và số liệu")
    _, body = http("GET", f"{API}/campaigns?faculty={FACULTY}", headers=ADMIN_H)
    check(len(body["campaigns"]) == 3 and body["campaigns"][0]["id"] == c2["id"], "danh sách 3 chiến dịch, mới nhất trước")
    _, text = http("GET", f"{API}/metrics")
    check('delivery_campaign_posts{status="released"} 3' in text and 'delivery_campaign_posts{status="cancelled"} 2' in text,
          "/metrics có số bài theo trạng thái")

    conn.execute("TRUNCATE channel_accounts, program_faculties")
    conn.execute("DELETE FROM subscribers WHERE id LIKE 'CAMP-%'")
    print(json.dumps(results, ensure_ascii=False))
    if failures:
        sys.exit(f"{len(failures)} kiểm tra thất bại")
    print("Tất cả kiểm tra đạt")


if __name__ == "__main__":
    main()
