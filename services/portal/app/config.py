"""Cấu hình cổng web, đọc từ biến môi trường."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from .httpclient import normalize_url


def env(name, default=""):
    return os.environ.get(name, default).strip()


def _list(name):
    return {x.strip().lower() for x in env(name).split(",") if x.strip()}


def _origins(name):
    """Danh sách origin (scheme://host[:port], cho phép "https://*.hcmiu.edu.vn") hợp lệ; bỏ qua mục sai để không
    mở nhầm cho mọi web (ví dụ "*" hay "https:" một mình)."""
    out = []
    for x in env(name).split(","):
        x = x.strip().rstrip("/").lower()
        scheme, _, host = x.partition("://")
        bare = host.removeprefix("*.")
        ok_host = bare and ("." in bare or bare.startswith("localhost")) and not any(ch in bare for ch in "/*; '\"")
        if scheme in ("https", "http") and ok_host:
            out.append(x)
    return tuple(dict.fromkeys(out))


def _repo_tools():
    """curriculum/tools khi chạy từ repo. Trong image (/app/app/config.py) không có đủ 4 cấp thư mục cha nên không
    được tính parents[3] sẵn (IndexError ngay khi tạo Config); image đặt CURRICULUM_TOOLS."""
    parents = Path(__file__).resolve().parents
    return str(parents[3] / "curriculum" / "tools") if len(parents) > 3 else "/app/curriculum/tools"


@dataclass(frozen=True)
class Config:
    database_url: str = field(default_factory=lambda: env("DATABASE_URL", "sqlite:///portal.db"))
    secret_key: str = field(default_factory=lambda: env("PORTAL_SECRET", "dev-only-secret-change-me"))
    public_url: str = field(default_factory=lambda: env("PUBLIC_URL", "http://localhost:8090").rstrip("/"))
    # Email của quản trị nền tảng (SON): tạo khoa, cấp quyền, xem mọi khoa.
    admins: frozenset = field(default_factory=lambda: frozenset(_list("PORTAL_ADMINS")))
    # Chỉ cho môi trường thử: hiện link đăng nhập ngay trên trang thay vì gửi email.
    dev_login: bool = field(default_factory=lambda: env("PORTAL_DEV_LOGIN", "0") == "1")
    # Cho phép người soạn tự duyệt yêu cầu của mình (chỉ nên bật khi demo một mình).
    allow_self_approve: bool = field(default_factory=lambda: env("PORTAL_ALLOW_SELF_APPROVE", "0") == "1")
    # Chỉ nhận email thuộc các tên miền này (để trống = mọi tên miền).
    email_domains: frozenset = field(default_factory=lambda: frozenset(_list("PORTAL_EMAIL_DOMAINS")))

    # Kho dữ liệu: "local" = repo git trên máy (thử, CI); "github" = mở PR thật trên GitHub.
    repo_mode: str = field(default_factory=lambda: env("PORTAL_REPO_MODE", "local"))
    repo_path: Path = field(default_factory=lambda: Path(env("PORTAL_REPO", "/data/repo")))
    github_repo: str = field(default_factory=lambda: env("PORTAL_GITHUB_REPO"))          # owner/name
    github_token: str = field(default_factory=lambda: env("PORTAL_GITHUB_TOKEN"))
    github_api: str = field(default_factory=lambda: env("GITHUB_API", "https://api.github.com").rstrip("/"))
    required_check: str = field(default_factory=lambda: env("PORTAL_REQUIRED_CHECK", "ci-ok"))
    tools_dir: Path = field(default_factory=lambda: Path(env("CURRICULUM_TOOLS") or _repo_tools()))

    # Release API /v1 cho web của nhóm (giao diện kéo thả do web làm): bí mật chung giữa máy chủ web và cổng.
    # Để trống = tắt /v1. Web gửi kèm X-User-Email của người đang thao tác; quyền tính theo vai trò ở khoa (ADR 0019).
    release_api_token: str = field(default_factory=lambda: env("RELEASE_API_TOKEN"))

    # Dịch vụ AI (services/ai). Trống thì dùng câu thông báo mẫu không cần AI.
    ai_url: str = field(default_factory=lambda: normalize_url(env("AI_URL")))
    # Delivery Service (services/delivery). Có thì người duyệt của khoa tự kết nối tài khoản kênh trên trang khoa.
    delivery_url: str = field(default_factory=lambda: normalize_url(env("DELIVERY_URL")))
    delivery_admin_token: str = field(default_factory=lambda: env("DELIVERY_ADMIN_TOKEN"))
    # Địa chỉ Delivery Service mà TRÌNH DUYỆT mở được (trang tự đăng ký /subscribe). Mặc định = DELIVERY_URL; đặt riêng
    # khi cổng web gọi dịch vụ bằng tên nội bộ (ví dụ http://api:8080 trong Docker).
    delivery_public_url: str = field(default_factory=lambda: normalize_url(env("DELIVERY_PUBLIC_URL") or env("DELIVERY_URL")))
    # Máy chủ chat giả của stack thử (services/delivery/tests/mock_chat.py, cổng 9000). Chỉ đặt khi thử hoặc demo:
    # cổng web hiện tin đã gửi và số liệu theo kênh. Để trống khi chạy thật.
    mock_chat_url: str = field(default_factory=lambda: normalize_url(env("MOCK_CHAT_URL")))

    # Web được phép nhúng các trang /nhung/... (iframe), cách nhau bằng dấu phẩy, ví dụ
    # "https://scse.hcmiu.edu.vn,https://curriculum.example.edu". Để trống = chỉ chính cổng web nhúng được.
    # Mọi trang khác của cổng (duyệt, phát hành...) không bao giờ cho nhúng, để chống clickjacking.
    embed_origins: tuple = field(default_factory=lambda: _origins("PORTAL_EMBED_ORIGINS"))
    # Hỏi đáp công khai /nhung/hoi-dap (không cần đăng nhập, mỗi câu tốn tiền AI): số câu mỗi phút cho một IP (IPv6 tính
    # theo dải /64) và trần chung cho cả cổng. 0 = không giới hạn. Đứng sau proxy thì địa chỉ thật lấy từ
    # X-Forwarded-For, chỉ khi proxy nằm trong FORWARDED_ALLOW_IPS của uvicorn (mặc định 127.0.0.1).
    ask_per_ip_per_min: int = field(default_factory=lambda: int(env("PORTAL_ASK_PER_IP_PER_MIN", "5") or 0))
    ask_total_per_min: int = field(default_factory=lambda: int(env("PORTAL_ASK_TOTAL_PER_MIN", "60") or 0))
    # Xin link đăng nhập (POST /dang-nhap, mỗi lần gửi một email): số lần mỗi phút cho một IP, và số lần trong 15 phút
    # cho một địa chỉ email, để không ai dùng cổng spam hộp thư người khác hay đốt hạn mức SMTP. 0 = không giới hạn.
    login_per_ip_per_min: int = field(default_factory=lambda: int(env("PORTAL_LOGIN_PER_IP_PER_MIN", "20") or 0))
    login_per_email_per_15min: int = field(default_factory=lambda: int(env("PORTAL_LOGIN_PER_EMAIL", "5") or 0))
    # Phần S (app/ratelimit.py): log = giữ mọi mốc thời gian (như cũ); counter = bộ đếm cửa sổ trượt, 3 số mỗi khóa.
    ratelimit_mode: str = field(default_factory=lambda: env("PORTAL_RATELIMIT_MODE", "log"))

    smtp_host: str = field(default_factory=lambda: env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(env("SMTP_PORT", "587") or 587))
    smtp_user: str = field(default_factory=lambda: env("SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: env("SMTP_PASSWORD"))
    smtp_starttls: bool = field(default_factory=lambda: env("SMTP_STARTTLS", "1") != "0")
    mail_from: str = field(default_factory=lambda: env("MAIL_FROM", "curriculum@localhost"))
