"""Trạng thái phân phối theo bản phát hành (GET /releases): mỗi tag đã tới kênh nào, hệ thống đích nào, lúc mấy giờ.

Chỉ đọc và gộp từ các bảng có sẵn (events, deliveries, digest_items, sync_targets, sync_log), không lưu thêm gì
(ADR 0022, mục 5). Chỉ trả số đếm và thời điểm, không trả người nhận hay địa chỉ.
"""

RELEASES = """
SELECT tag, data->>'program' AS program, data->>'version' AS version, min(received_at) AS received_at
FROM events WHERE (%(programs)s::text[] IS NULL OR data->>'program' = ANY(%(programs)s))
GROUP BY 1, 2, 3 ORDER BY min(received_at) DESC LIMIT %(limit)s
"""
CHANNELS = """
SELECT e.tag, d.channel, count(*) AS total, count(*) FILTER (WHERE d.status = 'sent') AS sent,
       count(*) FILTER (WHERE d.status = 'dead') AS dead,
       count(*) FILTER (WHERE d.status IN ('pending', 'queued')) AS waiting,
       min(d.sent_at) AS first_sent_at, max(d.sent_at) AS last_sent_at
FROM deliveries d JOIN events e ON e.id = d.event_id WHERE e.tag = ANY(%s) GROUP BY 1, 2 ORDER BY 1, 2
"""
DIGEST = "SELECT tag, count(*) AS n FROM digest_items WHERE tag = ANY(%s) GROUP BY 1"
# Dòng sync_targets chỉ giữ bản đang mong muốn; các bản trước đó đọc lại từ nhật ký. Lần khớp ĐẦU TIÊN mới là lúc bản
# phát hành tới đích: synced_at đổi mỗi lần sửa lệch nên không dùng để đo.
SYNC_LOG = """
SELECT tag, target, min(at) FILTER (WHERE action = 'converged') AS synced_at
FROM sync_log WHERE tag = ANY(%s) GROUP BY 1, 2 ORDER BY 1, 2
"""
SYNC_NOW = "SELECT tag, target, status, observed_version, last_error FROM sync_targets WHERE tag = ANY(%s)"


def iso(t):
    return t.isoformat() if t else None


def merge(releases, channels, digest, sync_log, sync_now):
    """Gộp các dòng đọc từ DB thành danh sách bản phát hành. Không đụng DB để test được.

    Trạng thái ở hệ thống đích: pending/in_sync/failing/waiting như sync_targets với bản đang mong muốn; với bản cũ,
    replaced = đã từng khớp rồi bị bản mới thay, skipped = chưa kịp khớp thì đã có bản mới hơn."""
    now = {(r["tag"], r["target"]): r for r in sync_now}
    digested = {r["tag"]: r["n"] for r in digest}
    out = {r["tag"]: {"tag": r["tag"], "program": r["program"], "version": r["version"],
                      "received_at": iso(r["received_at"]), "channels": [], "digest": digested.get(r["tag"], 0),
                      "targets": []} for r in releases}
    for r in channels:
        out[r["tag"]]["channels"].append({
            **{k: r[k] for k in ("channel", "total", "sent", "dead", "waiting")},
            "first_sent_at": iso(r["first_sent_at"]), "last_sent_at": iso(r["last_sent_at"])})
    for r in sync_log:
        cur = now.get((r["tag"], r["target"]))
        status = cur["status"] if cur else ("replaced" if r["synced_at"] else "skipped")
        out[r["tag"]]["targets"].append({
            "target": r["target"], "status": status, "synced_at": iso(r["synced_at"]),
            "observed_version": cur["observed_version"] if cur else None,
            "last_error": cur["last_error"] if cur else None})
    return list(out.values())


def load(conn, programs, limit):
    rows = conn.execute(RELEASES, {"programs": programs, "limit": limit}).fetchall()
    tags = [r["tag"] for r in rows]
    return merge(rows, *(conn.execute(q, (tags,)).fetchall() for q in (CHANNELS, DIGEST, SYNC_LOG, SYNC_NOW)))
