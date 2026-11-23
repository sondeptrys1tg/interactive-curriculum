"""Cấu hình đọc từ biến môi trường. Bỏ khoảng trắng thừa khi dán secret."""
import os
from dataclasses import dataclass, field


def env(name, default=""):
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Config:
    database_url: str = field(default_factory=lambda: env("DATABASE_URL", "postgresql://delivery:delivery@localhost:5432/delivery"))
    redis_url: str = field(default_factory=lambda: env("REDIS_URL", "redis://localhost:6379/0"))
    secret: str = field(default_factory=lambda: env("DELIVERY_SECRET"))       # khóa HMAC ký sự kiện từ CI
    admin_token: str = field(default_factory=lambda: env("ADMIN_TOKEN"))      # Bearer token cho API quản trị
    public_url: str = field(default_factory=lambda: env("PUBLIC_URL", "http://localhost:8080").rstrip("/"))

    smtp_host: str = field(default_factory=lambda: env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(env("SMTP_PORT", "587") or 587))
    smtp_user: str = field(default_factory=lambda: env("SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: env("SMTP_PASSWORD"))
    smtp_starttls: bool = field(default_factory=lambda: env("SMTP_STARTTLS", "1") != "0")
    mail_from: str = field(default_factory=lambda: env("MAIL_FROM", "curriculum@localhost"))

    telegram_token: str = field(default_factory=lambda: env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: env("TELEGRAM_CHAT_ID"))
    telegram_api: str = field(default_factory=lambda: env("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/"))
    teams_webhook: str = field(default_factory=lambda: env("TEAMS_WEBHOOK_URL"))

    max_attempts: int = field(default_factory=lambda: int(env("MAX_ATTEMPTS", "8")))
    backoff_base: float = field(default_factory=lambda: float(env("BACKOFF_BASE_SECONDS", "2")))
    backoff_max: float = field(default_factory=lambda: float(env("BACKOFF_MAX_SECONDS", "600")))
    claim_idle_ms: int = field(default_factory=lambda: int(env("CLAIM_IDLE_MS", "60000")))
    queued_timeout: int = field(default_factory=lambda: int(env("QUEUED_TIMEOUT_SECONDS", "600")))
    rate_per_sec: float = field(default_factory=lambda: float(env("RATE_PER_SEC", "0")))

    def channel_enabled(self, channel):
        if channel == "email":
            return bool(self.smtp_host)
        if channel == "telegram":
            return bool(self.telegram_token)
        if channel == "teams":
            return bool(self.teams_webhook)
        return False
