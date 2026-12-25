"""Tài khoản kênh: của từng khoa (bảng channel_accounts, khoa tự kết nối qua cổng web) hoặc tài khoản chung.

Thứ tự ưu tiên khi gửi một tin của khoa X qua kênh K:
    1. tài khoản K mà khoa X đã kết nối;
    2. tài khoản K chung của hệ thống (biến môi trường, như trước đây);
    3. không có: kênh K "chưa kết nối" với khoa X: build() không tạo tin K cho khoa X, trang đăng ký không mời chọn K.
Giữ bước 2 để triển khai cũ (một khoa, secret trong .env) chạy y như trước, và để test dùng máy chủ giả.

Kiểm tra cấu hình khi lưu (validate): đủ trường bắt buộc, webhook phải là địa chỉ thật của Discord/Teams.
Lý do: webhook là URL do người ngoài nhập mà máy chủ sẽ gọi tới; không kiểm tra thì một khoa có thể bắt
Delivery Service gọi vào địa chỉ nội bộ (SSRF). ALLOW_ANY_WEBHOOK_HOST=1 chỉ để test với máy chủ giả.
"""
import os
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from . import hardening
from .crypto import Box, aad_for
from .security import mask

CHANNELS = ("email", "telegram", "teams", "discord", "zalo", "messenger")
BROADCAST = ("telegram", "teams", "discord")          # kênh chung (nhóm, kênh lớp)
PERSONAL = ("email", "telegram", "zalo", "messenger")  # tin riêng tới từng người

# Trường của từng kênh: (tên, bắt buộc, bí mật). Bí mật thì chỉ hiện dạng che.
FIELDS = {
    "email": [("host", True, False), ("port", False, False), ("user", False, False), ("password", False, True),
              ("starttls", False, False), ("mail_from", True, False)],
    "telegram": [("token", True, True), ("chat_id", False, False)],
    "teams": [("webhook", True, True)],
    "discord": [("webhooks", True, True)],
    "zalo": [("access_token", True, True), ("refresh_token", False, True), ("app_id", False, False),
             ("app_secret", False, True)],
    "messenger": [("page_token", True, True), ("tag", False, False)],
}
WEBHOOK_HOSTS = {
    "discord": ("discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"),
    "teams": (".webhook.office.com", ".logic.azure.com", ".environment.api.powerplatform.com"),
}
MESSENGER_TAGS = ("", "ACCOUNT_UPDATE", "CONFIRMED_EVENT_UPDATE", "POST_PURCHASE_UPDATE", "HUMAN_AGENT")


class Invalid(ValueError):
    pass


def _host_ok(channel, url):
    if os.environ.get("ALLOW_ANY_WEBHOOK_HOST") == "1":
        return url.startswith(("http://", "https://"))
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https":
        return False
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in WEBHOOK_HOSTS[channel])


def validate(channel, config):
    """Trả cấu hình đã chuẩn hóa, hoặc ném Invalid với câu báo lỗi tiếng Việt."""
    if channel not in FIELDS:
        raise Invalid(f"Kênh không hỗ trợ: {channel}")
    known = {name for name, _, _ in FIELDS[channel]}
    out = {k: v for k, v in config.items() if k in known and v not in (None, "", {})}
    missing = [name for name, required, _ in FIELDS[channel] if required and name not in out]
    if missing:
        raise Invalid(f"Thiếu: {', '.join(missing)}")
    if channel == "discord":
        hooks = out["webhooks"]
        if isinstance(hooks, str):
            hooks = {"*": hooks}
        if not isinstance(hooks, dict) or not hooks:
            raise Invalid("webhooks phải là một URL, hoặc {mã ngành: URL}")
        hooks = {str(k).lower(): str(v).strip() for k, v in hooks.items() if str(v).strip()}
        bad = [k for k, v in hooks.items() if not _host_ok("discord", v)]
        if bad:
            raise Invalid("Webhook Discord phải có dạng https://discord.com/api/webhooks/...")
        out["webhooks"] = hooks
    if channel == "teams" and not _host_ok("teams", out["webhook"]):
        raise Invalid("Webhook Teams phải là địa chỉ của Microsoft (webhook.office.com hoặc Power Automate)")
    if channel == "email":
        try:
            out["port"] = int(out.get("port") or 587)
        except (TypeError, ValueError) as e:
            raise Invalid("Cổng SMTP phải là số") from e
        if out["port"] not in (25, 465, 587, 1025, 2525):
            raise Invalid("Cổng SMTP chỉ nhận 25, 465, 587, 2525 (1025 cho máy thử)")
        out["starttls"] = str(out.get("starttls", True)).lower() not in ("0", "false", "off", "no")
        if "@" not in out["mail_from"]:
            raise Invalid("Địa chỉ gửi (mail_from) không hợp lệ")
    if channel == "messenger" and out.get("tag", "") not in MESSENGER_TAGS:
        raise Invalid(f"Message tag không hợp lệ, chọn một trong: {', '.join(t for t in MESSENGER_TAGS if t)}")
    return out


def summary(channel, config):
    """Bản che để hiện lại trên trang: không bao giờ trả token, chỉ vài ký tự cuối."""
    out = {}
    for name, _, secret in FIELDS[channel]:
        if name not in config:
            continue
        v = config[name]
        if name == "webhooks":
            out[name] = {k: "…" + u.rstrip("/")[-4:] for k, u in v.items()}
        elif secret:
            out[name] = "…" + str(v)[-4:] if len(str(v)) > 8 else "***"
        elif name == "mail_from" or name == "user":
            out[name] = mask(str(v))
        else:
            out[name] = v
    return out


def global_account(cfg, channel):
    """Tài khoản chung từ biến môi trường (cách cấu hình trước đây), hoặc None."""
    if not cfg.channel_enabled(channel):
        return None
    return {
        "email": lambda: {"host": cfg.smtp_host, "port": cfg.smtp_port, "user": cfg.smtp_user,
                          "password": cfg.smtp_password, "starttls": cfg.smtp_starttls, "mail_from": cfg.mail_from},
        "telegram": lambda: {"token": cfg.telegram_token, "chat_id": cfg.telegram_chat_id},
        "teams": lambda: {"webhook": cfg.teams_webhook},
        "discord": lambda: {"webhooks": {"*": cfg.discord_webhook}},
        "zalo": lambda: {"access_token": cfg.zalo_access_token},
        "messenger": lambda: {"page_token": cfg.messenger_token},
    }[channel]()


@dataclass
class Account:
    channel: str
    config: dict
    faculty: str | None      # None = tài khoản chung
    status: str = "connected"


def faculty_of(conn, program):
    row = conn.execute("SELECT faculty FROM program_faculties WHERE program = %s", (program.lower(),)).fetchone()
    return row["faculty"] if row else None


def resolve(conn, box, cfg, faculty, channel):
    if faculty and box.enabled:
        row = conn.execute("SELECT config, status FROM channel_accounts WHERE faculty = %s AND channel = %s",
                           (faculty, channel)).fetchone()
        if row:
            return Account(channel, box.open(row["config"], aad_for(faculty, channel)), faculty, row["status"])
    g = global_account(cfg, channel)
    return Account(channel, g, None) if g else None


def available(conn, box, cfg, faculty):
    """Các kênh có tài khoản cho khoa này (của khoa hoặc chung). Kênh đang 'failing' vẫn tính: tin được tạo và chờ
    khoa sửa token, thay vì mất hẳn."""
    out = {ch for ch in CHANNELS if cfg.channel_enabled(ch)}
    if faculty:
        out |= {r["channel"] for r in conn.execute("SELECT channel FROM channel_accounts WHERE faculty = %s",
                                                   (faculty,)).fetchall()}
    return out


class Cache:
    """Worker giữ cấu hình đã giải mã vài chục giây, khỏi đọc và giải mã lại cho mỗi tin."""

    def __init__(self, conn, box, cfg, ttl=30.0):
        self.conn, self.box, self.cfg, self.ttl, self._d = conn, box, cfg, ttl, {}

    def get(self, faculty, channel):
        key = (faculty, channel)
        hit = self._d.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        acct = resolve(self.conn, self.box, self.cfg, faculty, channel)
        self._d[key] = (time.monotonic(), acct)
        return acct

    def forget(self, faculty, channel):
        self._d.pop((faculty, channel), None)


def make_box(cfg):
    hardening.check_config(cfg)     # phần S: CHANNEL_SECRET_AEAD_KEY đặt mà app/hardening.py chưa có code thì dừng ngay
    return Box(cfg.channel_secret_key, cfg.channel_aead_key)
