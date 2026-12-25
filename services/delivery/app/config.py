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
    # Phần S (app/hardening.py): v1 = chữ ký cũ; both = nhận chữ ký có thời điểm hoặc cũ; v2 = chỉ chữ ký có thời điểm.
    signature_mode: str = field(default_factory=lambda: env("SIGNATURE_MODE", "v1"))
    signature_tolerance: float = field(default_factory=lambda: float(env("SIGNATURE_TOLERANCE_SECONDS", "300")))
    secret_previous: str = field(default_factory=lambda: env("DELIVERY_SECRET_PREVIOUS"))   # khóa cũ khi đổi khóa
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

    # Kênh mới. Đây là tài khoản CHUNG của hệ thống (dự phòng, và để thử với máy chủ giả). Thường thì mỗi khoa tự
    # kết nối tài khoản của mình qua cổng web (bảng channel_accounts), tài khoản của khoa được ưu tiên.
    discord_webhook: str = field(default_factory=lambda: env("DISCORD_WEBHOOK_URL"))
    zalo_access_token: str = field(default_factory=lambda: env("ZALO_ACCESS_TOKEN"))
    zalo_api: str = field(default_factory=lambda: env("ZALO_API_BASE", "https://openapi.zalo.me").rstrip("/"))
    zalo_oauth: str = field(default_factory=lambda: env("ZALO_OAUTH_URL", "https://oauth.zaloapp.com/v4/oa/access_token"))
    messenger_token: str = field(default_factory=lambda: env("MESSENGER_PAGE_TOKEN"))
    messenger_api: str = field(default_factory=lambda: env("MESSENGER_API_BASE", "https://graph.facebook.com/v21.0").rstrip("/"))

    # Khoa tự kết nối kênh: khóa Fernet mã hóa cấu hình (có thể nhiều khóa, cách nhau dấu phẩy, khóa đầu là khóa hiện tại).
    channel_secret_key: str = field(default_factory=lambda: env("CHANNEL_SECRET_KEY"))
    # Phần S: đặt khóa 32 byte (base64 urlsafe) thì bí mật kênh mới mã hóa AES-256-GCM, AAD = khoa|kênh.
    channel_aead_key: str = field(default_factory=lambda: env("CHANNEL_SECRET_AEAD_KEY"))
    # Tự đăng ký: chỉ nhận email các miền này (trống = mọi miền); các ngành cho chọn khi chưa có bảng program_faculties.
    subscribe_domains: frozenset = field(default_factory=lambda: frozenset(
        d.strip().lower() for d in env("SUBSCRIBE_EMAIL_DOMAINS").split(",") if d.strip()))
    programs: tuple = field(default_factory=lambda: tuple(
        p.strip().lower() for p in env("PROGRAMS", "cs,ce,ne,ds").split(",") if p.strip()))
    confirm_cooldown: int = field(default_factory=lambda: int(env("CONFIRM_COOLDOWN_SECONDS", "600")))
    # Bản tin gộp: gửi vào thứ (0 = thứ Hai) và giờ này, theo múi giờ DIGEST_TZ.
    digest_weekday: int = field(default_factory=lambda: int(env("DIGEST_WEEKDAY", "0")))
    digest_hour: int = field(default_factory=lambda: int(env("DIGEST_HOUR", "8")))
    digest_tz: str = field(default_factory=lambda: env("DIGEST_TZ", "Asia/Ho_Chi_Minh"))
    # Chiến dịch nội dung (app/campaign.py): kiểm tra bài tới giờ mỗi chừng này giây. Giờ đăng không ghi múi giờ thì
    # hiểu theo DIGEST_TZ (giờ Việt Nam).
    campaign_interval: float = field(default_factory=lambda: float(env("CAMPAIGN_INTERVAL_SECONDS", "30")))

    max_attempts: int = field(default_factory=lambda: int(env("MAX_ATTEMPTS", "8")))
    backoff_base: float = field(default_factory=lambda: float(env("BACKOFF_BASE_SECONDS", "2")))
    backoff_max: float = field(default_factory=lambda: float(env("BACKOFF_MAX_SECONDS", "600")))
    claim_idle_ms: int = field(default_factory=lambda: int(env("CLAIM_IDLE_MS", "60000")))
    queued_timeout: int = field(default_factory=lambda: int(env("QUEUED_TIMEOUT_SECONDS", "600")))
    rate_per_sec: float = field(default_factory=lambda: float(env("RATE_PER_SEC", "0")))
    # Token bucket (app/ratelimit.py): RATE_PER_SEC là tốc độ của MỘT tài khoản (chung cho mọi worker của kênh),
    # RATE_BURST là số tin được gửi dồn một lúc (0 = bằng tốc độ, tối thiểu 1).
    rate_burst: float = field(default_factory=lambda: float(env("RATE_BURST", "0")))
    # Relay chỉ đẩy thêm tin vào stream của một kênh khi số tin đang chờ ở đó dưới mức này (giữ thứ tự ưu tiên).
    relay_max_backlog: int = field(default_factory=lambda: int(env("RELAY_MAX_BACKLOG", "500")))

    # Đồng bộ (app/sync.py). LMS_URL trống thì không có đích lms; SYNC_PAGES=0 thì không kiểm tra trang Pages.
    lms_url: str = field(default_factory=lambda: env("LMS_URL").rstrip("/"))
    lms_token: str = field(default_factory=lambda: env("LMS_TOKEN"))
    sync_pages: bool = field(default_factory=lambda: env("SYNC_PAGES", "1") != "0")
    sync_recheck: float = field(default_factory=lambda: float(env("SYNC_RECHECK_SECONDS", "300")))    # đã khớp: kiểm tra lại sau
    sync_backoff_base: float = field(default_factory=lambda: float(env("SYNC_BACKOFF_BASE_SECONDS", "5")))
    sync_backoff_max: float = field(default_factory=lambda: float(env("SYNC_BACKOFF_MAX_SECONDS", "60")))  # đích sập: thử lại thưa nhất
    sync_timeout: float = field(default_factory=lambda: float(env("SYNC_TIMEOUT_SECONDS", "5")))
    breaker_threshold: int = field(default_factory=lambda: int(env("BREAKER_FAILURE_THRESHOLD", "5")))
    breaker_reset: float = field(default_factory=lambda: float(env("BREAKER_RESET_SECONDS", "30")))

    # Phần B, gửi tự điều chỉnh (app/adaptive.py, SON viết). Mặc định tắt hết: chạy như trước.
    rate_mode: str = field(default_factory=lambda: env("RATE_MODE", "fixed"))                # fixed | aimd
    aimd_min: float = field(default_factory=lambda: float(env("AIMD_MIN_RATE", "1")))         # tin/giây
    aimd_max: float = field(default_factory=lambda: float(env("AIMD_MAX_RATE", "0")))         # 0 = 2 x RATE_PER_SEC
    aimd_alpha: float = field(default_factory=lambda: float(env("AIMD_ALPHA", "1")))          # tăng cộng mỗi khoảng
    aimd_beta: float = field(default_factory=lambda: float(env("AIMD_BETA", "0.5")))          # giảm nhân khi có 429
    aimd_interval: float = field(default_factory=lambda: float(env("AIMD_INTERVAL_SECONDS", "1")))
    breaker_mode: str = field(default_factory=lambda: env("BREAKER_MODE", "consecutive"))     # consecutive | window
    breaker_window: int = field(default_factory=lambda: int(env("BREAKER_WINDOW", "20")))
    breaker_min_calls: int = field(default_factory=lambda: int(env("BREAKER_MIN_CALLS", "10")))
    breaker_ratio: float = field(default_factory=lambda: float(env("BREAKER_FAILURE_RATIO", "0.5")))
    relay_aging: float = field(default_factory=lambda: float(env("RELAY_AGING_SECONDS", "0")))  # 0 = tắt aging
    backoff_jitter: str = field(default_factory=lambda: env("BACKOFF_JITTER", "equal"))       # equal | full

    def channel_enabled(self, channel):
        """Tài khoản CHUNG của kênh đã cấu hình chưa (tài khoản của khoa xem app/accounts.py)."""
        if channel == "email":
            return bool(self.smtp_host)
        if channel == "telegram":
            return bool(self.telegram_token)
        if channel == "teams":
            return bool(self.teams_webhook)
        if channel == "discord":
            return bool(self.discord_webhook)
        if channel == "zalo":
            return bool(self.zalo_access_token)
        if channel == "messenger":
            return bool(self.messenger_token)
        return False
