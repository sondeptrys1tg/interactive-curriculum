"""Giả lập Telegram, Teams, Discord, Zalo OA, Messenger cho test, có tiêm lỗi. Chỉ dùng thư viện chuẩn.

    POST /bot<token>/sendMessage   như Telegram; chat_id "bad" trả 400 (lỗi vĩnh viễn); token "revoked" trả 404
    POST /teams                    như webhook Teams
    POST /discord/<id>/<token>     như webhook Discord; token "revoked" trả 404
    POST /v3.0/oa/message/cs       như Zalo OA (header access_token); token "revoked" trả HTTP 200 kèm error -216
    POST /zalo/oauth               đổi refresh token "good-refresh" lấy access token mới
    POST /me/messages?access_token=...  như Messenger Send API; token "revoked" trả lỗi 190
    Mỗi tin lưu kèm "token" đã dùng, để test kiểm tra tin đi bằng tài khoản của khoa nào.

    Giới hạn tốc độ như nền tảng thật (cho thử tải, tests/load/): POST /admin/limits
    {"telegram": [30, 1], "discord": [5, 2]} = tối đa 30 yêu cầu mỗi 1 giây cho MỖI tài khoản (token bot, webhook,
    OA, trang). Vượt thì trả đúng kiểu lỗi quá tải của nền tảng đó và đếm vào "limited". GET /admin/stats: số tin
    nhận được, số tin trùng, số lần trả quá tải, theo kênh (nhẹ hơn /admin/messages khi có hàng chục nghìn tin).
    POST /admin/fail               {"count": 3, "status": 429}: N yêu cầu tiếp theo trả lỗi (429 kèm retry_after 1)
    GET  /admin/messages           tin đã nhận;  POST /admin/reset  xóa hết
"""
import json
import threading
import time
from collections import Counter, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

lock = threading.Lock()
EMPTY = {"telegram": [], "teams": [], "discord": [], "zalo": [], "messenger": [], "oauth": 0,
         "fail": 0, "status": 500, "requests": 0, "limits": {}, "limited": {}}
state = json.loads(json.dumps(EMPTY))
windows = {}   # (kênh, tài khoản) -> deque thời điểm các yêu cầu đã nhận trong cửa sổ


def over_limit(channel, account):
    """True nếu yêu cầu này vượt giới hạn của tài khoản (cửa sổ trượt). Gọi trong lock."""
    lim = state["limits"].get(channel)
    if not lim:
        return False
    n, window = lim
    now = time.monotonic()
    q = windows.setdefault((channel, account), deque())
    while q and now - q[0] >= window:
        q.popleft()
    if len(q) >= n:
        state["limited"][channel] = state["limited"].get(channel, 0) + 1
        return True
    q.append(now)
    return False


def key_of(channel, m):
    """Một tin = (người nhận, dòng đầu): cùng người nhận cùng tin hai lần là trùng."""
    text = {"telegram": lambda: m.get("text", ""), "discord": lambda: m.get("content", ""),
            "zalo": lambda: m["message"]["text"], "messenger": lambda: m["message"]["text"],
            "teams": lambda: json.dumps(m, sort_keys=True)}[channel]()
    to = {"telegram": lambda: m.get("chat_id"), "discord": lambda: m.get("token"),
          "zalo": lambda: m["recipient"]["user_id"], "messenger": lambda: m["recipient"]["id"],
          "teams": lambda: ""}[channel]()
    return f"{to}|{text.splitlines()[0] if text else ''}"


def stats():
    out = {"limited": dict(state["limited"]), "requests": state["requests"], "oauth": state["oauth"], "channels": {}}
    for ch in ("telegram", "teams", "discord", "zalo", "messenger"):
        c = Counter(key_of(ch, m) for m in state[ch])
        out["channels"][ch] = {"received": len(state[ch]), "unique": len(c), "duplicates": len(state[ch]) - len(c)}
    return out


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) or b"{}"
        if self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded"):
            return {k: v[0] for k, v in parse_qs(raw.decode()).items()}
        return json.loads(raw)

    def do_GET(self):
        if self.path == "/admin/messages":
            with lock:
                return self._send(200, state)
        if self.path == "/admin/stats":
            with lock:
                return self._send(200, stats())
        if self.path == "/health":
            return self._send(200, {"ok": True})
        self._send(404, {"ok": False})

    def do_POST(self):
        body = self._json()
        with lock:
            if self.path == "/admin/fail":
                state["fail"], state["status"] = int(body.get("count", 0)), int(body.get("status", 500))
                return self._send(200, {"ok": True})
            if self.path == "/admin/reset":
                state.clear()
                state.update(json.loads(json.dumps(EMPTY)))
                windows.clear()
                return self._send(200, {"ok": True})
            if self.path == "/admin/limits":
                keep = body.pop("_keep_counts", False)      # đổi giới hạn giữa chừng (fanout --fault limit-drop)
                state["limits"] = {k: [int(v[0]), float(v[1])] for k, v in body.items()}
                if not keep:
                    state["limited"] = {}
                    windows.clear()
                return self._send(200, {"ok": True, "limits": state["limits"]})
            state["requests"] += 1
            if state["fail"] > 0:
                state["fail"] -= 1
                if state["status"] == 429:
                    return self._send(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 1}})
                return self._send(state["status"], {"ok": False})
            url = urlparse(self.path)
            if self.path.endswith("/sendMessage"):
                token = self.path.split("/bot", 1)[1].split("/", 1)[0]
                if token == "revoked":
                    return self._send(404, {"ok": False, "description": "Not Found"})
                if str(body.get("chat_id")) == "bad":
                    return self._send(400, {"ok": False, "description": "Bad Request: chat not found"})
                if over_limit("telegram", token):
                    return self._send(429, {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 1",
                                            "parameters": {"retry_after": 1}})
                state["telegram"].append({**body, "token": token})
                return self._send(200, {"ok": True, "result": {"message_id": len(state["telegram"])}})
            if self.path == "/teams":
                state["teams"].append(body)
                return self._send(202, {})
            if url.path.startswith("/discord/"):
                token = url.path.rstrip("/").rsplit("/", 1)[1]
                if token == "revoked":
                    return self._send(404, {"message": "Unknown Webhook", "code": 10015})
                if over_limit("discord", token):
                    return self._send(429, {"message": "You are being rate limited.", "retry_after": 0.5, "global": False})
                state["discord"].append({**body, "token": token})
                return self._send(200, {"id": str(len(state["discord"]))})
            if url.path == "/v3.0/oa/message/cs":
                token = self.headers.get("access_token", "")
                if token == "revoked":
                    return self._send(200, {"error": -216, "message": "Access token is invalid"})
                if body.get("recipient", {}).get("user_id") == "bad":
                    return self._send(200, {"error": -213, "message": "User has not followed OA"})
                if over_limit("zalo", token):
                    return self._send(429, {"error": -32, "message": "Request rate limit exceeded"})
                state["zalo"].append({**body, "token": token})
                return self._send(200, {"error": 0, "message": "Success", "data": {"message_id": "m"}})
            if url.path == "/zalo/oauth":
                if body.get("refresh_token") != "good-refresh":
                    return self._send(200, {"error": -14014, "error_name": "Invalid refresh token"})
                state["oauth"] += 1
                return self._send(200, {"access_token": f"fresh-{state['oauth']}", "refresh_token": "good-refresh",
                                        "expires_in": "90000"})
            if url.path == "/me/messages":
                token = (parse_qs(url.query).get("access_token") or [""])[0]
                if token == "revoked":
                    return self._send(400, {"error": {"message": "Error validating access token", "code": 190}})
                if over_limit("messenger", token):
                    return self._send(400, {"error": {"message": "Calls to this api have exceeded the rate limit.",
                                                      "code": 613}})
                state["messenger"].append({**body, "token": token})
                return self._send(200, {"recipient_id": body["recipient"]["id"], "message_id": "m"})
        self._send(404, {"ok": False})

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
