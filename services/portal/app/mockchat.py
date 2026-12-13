"""Đọc máy chủ chat giả của stack thử (services/delivery/tests/mock_chat.py) để cổng web hiện ngay tin đã gửi qua
Telegram, Teams, Discord, Zalo, Messenger và số liệu theo kênh, thay vì phải mở http://localhost:9000/admin/... và đọc
JSON. Chỉ bật khi đặt MOCK_CHAT_URL (thử, demo). Máy chủ giả không có xác thực nên cổng web chỉ đọc, không xóa."""
import httpx

from . import httpclient

CHANNELS = ("telegram", "zalo", "messenger", "discord", "teams")
LABELS = {"telegram": "Telegram", "zalo": "Zalo OA", "messenger": "Messenger", "discord": "Discord", "teams": "Teams"}
LIMIT = 200   # số tin mới nhất hiện cho mỗi kênh; sau thử tải 10.000 người có hàng chục nghìn tin


class MockError(Exception):
    pass


def client(cfg):
    return httpclient.make_client(cfg.mock_chat_url, 10)


def _get(http, path):
    try:
        r = httpclient.request(http, "GET", path)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        detail = httpclient.explain(e, http) if isinstance(e, httpx.HTTPError) else type(e).__name__
        raise MockError(f"Không đọc được máy chủ chat giả: {detail}. Stack thử ở services/delivery "
                        "đã chạy chưa? docker compose -f compose.yaml -f compose.test.yaml up -d") from e


def _first_text(obj):
    """Teams gửi cả một Adaptive Card: lấy đoạn chữ đầu tiên để hiện."""
    if isinstance(obj, dict):
        if isinstance(obj.get("text"), str):
            return obj["text"]
        obj = list(obj.values())
    if isinstance(obj, list):
        for v in obj:
            t = _first_text(v)
            if t:
                return t
    return ""


def row(channel, m):
    """Một tin của máy chủ giả → {account, to, text} để hiện trong bảng."""
    if channel == "telegram":
        return {"account": m.get("token", ""), "to": str(m.get("chat_id", "")), "text": m.get("text", "")}
    if channel == "discord":
        return {"account": m.get("token", ""), "to": "webhook", "text": m.get("content", "")}
    if channel == "zalo":
        return {"account": m.get("token", ""), "to": m.get("recipient", {}).get("user_id", ""),
                "text": m.get("message", {}).get("text", "")}
    if channel == "messenger":
        return {"account": m.get("token", ""), "to": m.get("recipient", {}).get("id", ""),
                "text": m.get("message", {}).get("text", "")}
    return {"account": "webhook", "to": "kênh Teams", "text": _first_text(m)}


def messages(http, channel=None):
    """{"counts": {kênh: tổng}, "rows": [tin mới nhất trước]} (tối đa LIMIT tin mỗi kênh)."""
    state = _get(http, "/admin/messages")
    counts = {ch: len(state.get(ch, [])) for ch in CHANNELS}
    rows = []
    for ch in CHANNELS if channel is None else (channel,):
        items = state.get(ch, [])
        for i in range(len(items) - 1, max(len(items) - LIMIT, 0) - 1, -1):
            r = row(ch, items[i])
            text = (r["text"] or "").strip()
            rows.append({**r, "channel": ch, "n": i + 1, "title": text.splitlines()[0] if text else "", "body": text})
    return {"counts": counts, "rows": rows}


def stats(http):
    """Số liệu theo kênh của máy chủ giả, thêm tổng và tỉ lệ để hiện thẻ và biểu đồ."""
    s = _get(http, "/admin/stats")
    chans = []
    for ch in CHANNELS:
        c = s.get("channels", {}).get(ch, {})
        chans.append({"channel": ch, "label": LABELS[ch], "received": c.get("received", 0), "unique": c.get("unique", 0),
                      "duplicates": c.get("duplicates", 0), "limited": s.get("limited", {}).get(ch, 0)})
    top = max((c["received"] for c in chans), default=0)
    for c in chans:
        c["pct"] = round(100 * c["received"] / top, 1) if top else 0
    return {"channels": chans, "requests": s.get("requests", 0), "oauth": s.get("oauth", 0),
            "received": sum(c["received"] for c in chans), "duplicates": sum(c["duplicates"] for c in chans),
            "limited": sum(c["limited"] for c in chans)}
