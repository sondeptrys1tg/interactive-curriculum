"""Giả lập Telegram Bot API và webhook Teams cho test, có tiêm lỗi. Chỉ dùng thư viện chuẩn.

    POST /bot<token>/sendMessage   như Telegram; chat_id "bad" trả 400 (lỗi vĩnh viễn)
    POST /teams                    như webhook Teams
    POST /admin/fail               {"count": 3, "status": 429}: N yêu cầu tiếp theo trả lỗi (429 kèm retry_after 1)
    GET  /admin/messages           tin đã nhận;  POST /admin/reset  xóa hết
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

lock = threading.Lock()
state = {"telegram": [], "teams": [], "fail": 0, "status": 500, "requests": 0}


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
        return json.loads(self.rfile.read(n) or b"{}")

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
                state.update(telegram=[], teams=[], fail=0, status=500, requests=0)
                return self._send(200, {"ok": True})
            state["requests"] += 1
            if state["fail"] > 0:
                state["fail"] -= 1
                if state["status"] == 429:
                    return self._send(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 1}})
                return self._send(state["status"], {"ok": False})
            if self.path.endswith("/sendMessage"):
                if str(body.get("chat_id")) == "bad":
                    return self._send(400, {"ok": False, "description": "Bad Request: chat not found"})
                state["telegram"].append(body)
                return self._send(200, {"ok": True, "result": {"message_id": len(state["telegram"])}})
            if self.path == "/teams":
                state["teams"].append(body)
                return self._send(202, {})
        self._send(404, {"ok": False})

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
