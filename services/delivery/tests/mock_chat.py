"""Giả lập Telegram, Teams, Discord, Zalo OA, Messenger cho test, có tiêm lỗi. Chỉ dùng thư viện chuẩn.

    POST /bot<token>/sendMessage   như Telegram; chat_id "bad" trả 400 (lỗi vĩnh viễn); token "revoked" trả 404
    POST /teams                    như webhook Teams
    POST /discord/<id>/<token>     như webhook Discord; token "revoked" trả 404
    POST /v3.0/oa/message/cs       như Zalo OA (header access_token); token "revoked" trả HTTP 200 kèm error -216
    POST /zalo/oauth               đổi refresh token "good-refresh" lấy access token mới
    POST /me/messages?access_token=...  như Messenger Send API; token "revoked" trả lỗi 190
    Mỗi tin lưu kèm "token" đã dùng, để test kiểm tra tin đi bằng tài khoản của khoa nào.
    POST /admin/fail               {"count": 3, "status": 429}: N yêu cầu tiếp theo trả lỗi (429 kèm retry_after 1)
    GET  /admin/messages           tin đã nhận;  POST /admin/reset  xóa hết
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

lock = threading.Lock()
EMPTY = {"telegram": [], "teams": [], "discord": [], "zalo": [], "messenger": [], "oauth": 0,
         "fail": 0, "status": 500, "requests": 0}
state = json.loads(json.dumps(EMPTY))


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
                return self._send(200, {"ok": True})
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
                state["telegram"].append({**body, "token": token})
                return self._send(200, {"ok": True, "result": {"message_id": len(state["telegram"])}})
            if self.path == "/teams":
                state["teams"].append(body)
                return self._send(202, {})
            if url.path.startswith("/discord/"):
                token = url.path.rstrip("/").rsplit("/", 1)[1]
                if token == "revoked":
                    return self._send(404, {"message": "Unknown Webhook", "code": 10015})
                state["discord"].append({**body, "token": token})
                return self._send(200, {"id": str(len(state["discord"]))})
            if url.path == "/v3.0/oa/message/cs":
                token = self.headers.get("access_token", "")
                if token == "revoked":
                    return self._send(200, {"error": -216, "message": "Access token is invalid"})
                if body.get("recipient", {}).get("user_id") == "bad":
                    return self._send(200, {"error": -213, "message": "User has not followed OA"})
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
                state["messenger"].append({**body, "token": token})
                return self._send(200, {"recipient_id": body["recipient"]["id"], "message_id": "m"})
        self._send(404, {"ok": False})

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
