"""Mã hóa cấu hình kênh của từng khoa (token bot, webhook, mật khẩu SMTP) trước khi ghi vào Postgres.

Dùng Fernet (AES-128-CBC + HMAC-SHA256, có dấu thời gian) của thư viện cryptography: đã được kiểm định, khó dùng
sai hơn tự ghép AES. Khóa nằm trong biến môi trường CHANNEL_SECRET_KEY, không nằm trong DB hay Git, nên lộ bản sao
lưu DB cũng không lộ token. Đổi khóa: đặt "khóa_mới,khóa_cũ" (MultiFernet giải mã được bằng mọi khóa trong danh
sách, mã hóa bằng khóa đầu), rồi gọi rotate() để mã hóa lại.

Tạo khóa: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class KeyError_(Exception):
    """Thiếu hoặc sai CHANNEL_SECRET_KEY."""


class Box:
    def __init__(self, keys: str):
        parts = [k.strip() for k in (keys or "").split(",") if k.strip()]
        try:
            self._f = MultiFernet([Fernet(k.encode()) for k in parts]) if parts else None
        except ValueError as e:
            raise KeyError_("CHANNEL_SECRET_KEY không phải khóa Fernet hợp lệ (32 byte, base64 urlsafe)") from e

    @property
    def enabled(self):
        return self._f is not None

    def seal(self, config: dict) -> str:
        if not self._f:
            raise KeyError_("Chưa đặt CHANNEL_SECRET_KEY: không lưu được tài khoản kênh của khoa")
        return self._f.encrypt(json.dumps(config, ensure_ascii=False).encode()).decode()

    def open(self, token: str) -> dict:
        if not self._f:
            raise KeyError_("Chưa đặt CHANNEL_SECRET_KEY: không đọc được tài khoản kênh của khoa")
        try:
            return json.loads(self._f.decrypt(token.encode()))
        except InvalidToken as e:
            raise KeyError_("Không giải mã được cấu hình kênh: CHANNEL_SECRET_KEY đã đổi mà thiếu khóa cũ?") from e

    def rotate(self, token: str) -> str:
        return self._f.rotate(token.encode()).decode()
