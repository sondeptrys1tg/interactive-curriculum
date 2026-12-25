"""Mã hóa cấu hình kênh của từng khoa (token bot, webhook, mật khẩu SMTP) trước khi ghi vào Postgres.

Dùng Fernet (AES-128-CBC + HMAC-SHA256, có dấu thời gian) của thư viện cryptography: đã được kiểm định, khó dùng
sai hơn tự ghép AES. Khóa nằm trong biến môi trường CHANNEL_SECRET_KEY, không nằm trong DB hay Git, nên lộ bản sao
lưu DB cũng không lộ token. Đổi khóa: đặt "khóa_mới,khóa_cũ" (MultiFernet giải mã được bằng mọi khóa trong danh
sách, mã hóa bằng khóa đầu), rồi gọi rotate() để mã hóa lại.

Tạo khóa: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Phần S (app/hardening.py, SON viết): đặt thêm CHANNEL_SECRET_AEAD_KEY thì bản mã MỚI là "v2." + AES-256-GCM có
AAD = aad_for(khoa, kênh). Fernet không gắn ngữ cảnh: ai sửa được DB có thể chép bản mã của khoa A sang dòng của
khoa B mà vẫn giải mã được. Bản Fernet cũ vẫn đọc được; lần lưu sau thành bản mới.
Tạo khóa AEAD: python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
"""
import base64
import binascii
import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class KeyError_(Exception):
    """Thiếu hoặc sai CHANNEL_SECRET_KEY."""


V2_PREFIX = "v2."


def aad_for(faculty: str, channel: str) -> bytes:
    """Ngữ cảnh gắn vào bản mã: bản mã chỉ mở được ở đúng dòng (khoa, kênh) đã tạo ra nó."""
    return f"channel_accounts|{faculty}|{channel}".encode()


class Box:
    def __init__(self, keys: str, aead_key: str = ""):
        parts = [k.strip() for k in (keys or "").split(",") if k.strip()]
        try:
            self._f = MultiFernet([Fernet(k.encode()) for k in parts]) if parts else None
        except ValueError as e:
            raise KeyError_("CHANNEL_SECRET_KEY không phải khóa Fernet hợp lệ (32 byte, base64 urlsafe)") from e
        self._aead = None
        if aead_key:
            try:
                self._aead = base64.urlsafe_b64decode(aead_key.encode())
            except (binascii.Error, ValueError) as e:
                raise KeyError_("CHANNEL_SECRET_AEAD_KEY không đọc được (base64 urlsafe của 32 byte)") from e
            if len(self._aead) != 32:
                raise KeyError_("CHANNEL_SECRET_AEAD_KEY phải là 32 byte (AES-256)")
            if not self._f:
                raise KeyError_("Đặt CHANNEL_SECRET_AEAD_KEY thì cũng phải đặt CHANNEL_SECRET_KEY")

    @property
    def aead(self):
        return self._aead is not None

    @property
    def enabled(self):
        return self._f is not None

    def seal(self, config: dict, aad: bytes | None = None) -> str:
        if not self._f:
            raise KeyError_("Chưa đặt CHANNEL_SECRET_KEY: không lưu được tài khoản kênh của khoa")
        plain = json.dumps(config, ensure_ascii=False).encode()
        if self._aead:
            if aad is None:
                raise KeyError_("Mã hóa AEAD cần aad = aad_for(khoa, kênh)")
            from .hardening import aead_seal
            return V2_PREFIX + base64.urlsafe_b64encode(aead_seal(self._aead, plain, aad)).decode()
        return self._f.encrypt(plain).decode()

    def open(self, token: str, aad: bytes | None = None) -> dict:
        if not self._f:
            raise KeyError_("Chưa đặt CHANNEL_SECRET_KEY: không đọc được tài khoản kênh của khoa")
        if token.startswith(V2_PREFIX):
            if not self._aead:
                raise KeyError_("Cấu hình kênh mã hóa AEAD nhưng chưa đặt CHANNEL_SECRET_AEAD_KEY")
            if aad is None:
                raise KeyError_("Mở bản mã AEAD cần aad = aad_for(khoa, kênh)")
            from .hardening import AeadError, aead_open
            try:
                return json.loads(aead_open(self._aead, base64.urlsafe_b64decode(token[len(V2_PREFIX):]), aad))
            except (AeadError, binascii.Error, ValueError) as e:
                raise KeyError_("Không mở được cấu hình kênh: sai CHANNEL_SECRET_AEAD_KEY, hoặc bản mã không thuộc "
                                "dòng (khoa, kênh) này") from e
        try:
            return json.loads(self._f.decrypt(token.encode()))
        except InvalidToken as e:
            raise KeyError_("Không giải mã được cấu hình kênh: CHANNEL_SECRET_KEY đã đổi mà thiếu khóa cũ?") from e

    def rotate(self, token: str, aad: bytes | None = None) -> str:
        """Mã hóa lại bằng khóa hiện tại. Bật AEAD thì bản Fernet cũ thành bản v2 gắn (khoa, kênh)."""
        if self._aead:
            return self.seal(self.open(token, aad), aad)
        return self._f.rotate(token.encode()).decode()
