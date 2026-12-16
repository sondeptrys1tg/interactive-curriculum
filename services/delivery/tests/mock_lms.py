"""LMS giả cho test đồng bộ (G4), có công tắc sập và sửa tay. Chỉ dùng thư viện chuẩn.

    GET  /api/programs/<ngành>     phiên bản LMS đang có ({"version": ...}), 404 nếu chưa có
    PUT  /api/programs/<ngành>     cập nhật (cần Authorization: Bearer <LMS_TOKEN>, mặc định test-lms)
    POST /admin/outage             {"down": true}: mọi /api/* trả 503 cho tới khi {"down": false}
    POST /admin/set                {"program": "ds", "version": "2026.1"}: giả có người sửa tay trên LMS (lệch)
    POST /admin/site               {"program": "ds", "version": "2026.31"}: phiên bản trang Pages giả đang có
    GET  /site/<ngành>.json        trang Pages giả (cho đích pages)
    GET  /admin/state              toàn bộ trạng thái và số lần gọi (refused = số lần trả 503 lúc sập);  POST /admin/reset  xóa hết
"""
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("LMS_TOKEN", "test-lms")
lock = threading.Lock()
state = {"programs": {}, "site": {}, "down": False, "gets": 0, "puts": 0, "rejected": 0, "refused": 0}
PROGRAM = re.compile(r"^/api/programs/([a-z]+)$")
SITE = re.compile(r"^/site/([a-z]+)\.json$")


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
        with lock:
            if self.path == "/health":
                return self._send(200, {"ok": True})
            if self.path == "/admin/state":
                return self._send(200, state)
            if m := SITE.match(self.path):
                v = state["site"].get(m[1])
                return self._send(200, {"program": m[1], "version": v}) if v else self._send(404, {})
            if m := PROGRAM.match(self.path):
                if state["down"]:
                    state["refused"] += 1
                    return self._send(503, {"error": "LMS bảo trì"})
                state["gets"] += 1
                p = state["programs"].get(m[1])
                return self._send(200, p) if p else self._send(404, {"error": "chưa có ngành này"})
        self._send(404, {})

    def do_PUT(self):
        body = self._json()
        with lock:
            if m := PROGRAM.match(self.path):
                if state["down"]:
                    state["refused"] += 1
                    return self._send(503, {"error": "LMS bảo trì"})
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    state["rejected"] += 1
                    return self._send(401, {"error": "sai token"})
                if not isinstance(body.get("version"), str):
                    return self._send(400, {"error": "thiếu version"})
                state["puts"] += 1
                state["programs"][m[1]] = {"program": m[1], "version": body["version"], "tag": body.get("tag"),
                                           "catalog_url": body.get("catalog_url")}
                return self._send(200, state["programs"][m[1]])
        self._send(404, {})

    def do_POST(self):
        body = self._json()
        with lock:
            if self.path == "/admin/outage":
                state["down"] = bool(body.get("down"))
            elif self.path == "/admin/set":
                state["programs"][body["program"]] = {"program": body["program"], "version": body["version"],
                                                      "tag": "sửa tay"}
            elif self.path == "/admin/site":
                state["site"][body["program"]] = body["version"]
            elif self.path == "/admin/reset":
                state.update(programs={}, site={}, down=False, gets=0, puts=0, rejected=0, refused=0)
            else:
                return self._send(404, {})
        self._send(200, {"ok": True})

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9100), Handler).serve_forever()
