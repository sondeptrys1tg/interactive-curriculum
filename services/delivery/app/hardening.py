"""Phần S: tăng cường bảo mật. KHUNG SƯỜN, các hàm đánh dấu `SON VIẾT` do SON tự cài đặt.

Chừng nào chưa có code (NotImplementedError), dịch vụ chạy y như trước vì mọi công tắc mặc định tắt:

    SIGNATURE_MODE=v1            chữ ký sự kiện như cũ: X-Signature-256 = HMAC(K, body), không có thời điểm.
                                 both: nhận chữ ký có thời điểm (X-Signature-Timestamped) nếu có, không thì chữ ký cũ,
                                       để chuyển dần mà CI cũ vẫn gửi được.
                                 v2:   chỉ nhận chữ ký có thời điểm. Sự kiện bị bắt lại chỉ dùng lại được trong
                                       SIGNATURE_TOLERANCE_SECONDS (mặc định 300) thay vì mãi mãi.
    DELIVERY_SECRET_PREVIOUS=    khóa HMAC cũ trong lúc đổi khóa (chỉ v2/both): nhận cả hai, ký bằng khóa mới.
    CHANNEL_SECRET_AEAD_KEY=     trống: bí mật kênh mã hóa bằng Fernet như cũ.
                                 đặt khóa 32 byte (base64 urlsafe): bí mật MỚI mã hóa bằng AES-256-GCM có
                                 AAD = "channel_accounts|<khoa>|<kênh>", nên chép bản mã của khoa A sang dòng của
                                 khoa B thì không mở được. Bản Fernet cũ vẫn đọc được, lưu lại lần sau thành bản mới.

Bật một công tắc mà hàm tương ứng chưa có code thì dịch vụ dừng ngay lúc khởi động và báo rõ (check_config), không
chạy nửa vời. Đặc tả bằng test: tests/test_hardening.py (test tự bỏ qua cho tới khi có code). Công thức và lý do:
tài liệu "Thuật toán của hệ thống: hiện trạng và hướng cải thiện", mục "Bảo mật". Đo trước/sau:
experiments/security/measure.py.

Phần Claude đã viết sẵn (không cần sửa): check_signature (chọn cách kiểm theo SIGNATURE_MODE), check_config, cách
Box trong app/crypto.py gọi aead_seal / aead_open, send_event.py gửi thêm header mới.
"""
import hmac
import os
import time
from hashlib import sha256

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .security import SIGNATURE_HEADER, verify

V1, BOTH, V2 = "v1", "both", "v2"
V2_HEADER = "X-Signature-Timestamped"
NONCE_BYTES = 12           # AES-GCM: nonce 96 bit, KHÔNG BAO GIỜ dùng lại với cùng khóa
KEY_BYTES = 32             # AES-256


class AeadError(Exception):
    """Không mở được bản mã: sai khóa, sai AAD (chép sang dòng khác), hoặc bản mã bị sửa."""


# ---------------------------------------------------------------- 1. Chữ ký có thời điểm (kiểu Stripe, Slack)
#
#   ký:   header = "t=<t>,v1=<hex>"   với   hex = HMAC-SHA256(K, "<t>." || body),  t = số giây Unix (số nguyên)
#   kiểm: nhận khi  |now − t| ≤ tolerance  VÀ  tồn tại K trong danh sách khóa sao cho compare_digest(hex, HMAC(K, ...))
#
#   Xác suất giả mạo sau q lần thử vẫn ≤ q / 2^256 như cũ; điểm mới là cửa sổ dùng lại một sự kiện bị bắt được
#   giảm từ ∞ xuống 2·tolerance giây.

def sign_v2(secret: str, body: bytes, t: int) -> str:
    """Tạo chữ ký HMAC-SHA256 có timestamp."""
    timestamp = str(t).encode("ascii")
    message = timestamp + b"." + body

    signature = hmac.new(
        secret.encode("utf-8"),
        message,
        sha256
    ).hexdigest()

    return f"t={t},v1={signature}"


def verify_v2(
    secrets: list[str],
    body: bytes,
    header: str | None,
    now: float,
    tolerance: float
) -> bool:
    """Xác minh chữ ký timestamped."""
    if not header or not secrets:
        return False

    try:
        parts = header.split(",")

        if len(parts) != 2:
            return False

        timestamp_part, signature_part = parts

        if not timestamp_part.startswith("t="):
            return False

        if not signature_part.startswith("v1="):
            return False

        timestamp_str = timestamp_part[2:]
        signature = signature_part[3:]

        # Timestamp phải là số nguyên hợp lệ.
        if not timestamp_str or not timestamp_str.isascii():
            return False

        if not timestamp_str.isdecimal():
            return False

        t = int(timestamp_str)

        # Kiểm tra khoảng thời gian.
        if abs(now - t) > tolerance:
            return False

        if not signature:
            return False

        message = timestamp_str.encode("ascii") + b"." + body

        # Bỏ qua khóa rỗng và kiểm tra tất cả khóa hợp lệ.
        valid = False

        for secret in secrets:
            if not secret:
                continue

            expected = hmac.new(
                secret.encode("utf-8"),
                message,
                sha256
            ).hexdigest()

            if hmac.compare_digest(signature, expected):
                valid = True

        return valid

    except (ValueError, TypeError, OverflowError):
        return False


# ---------------------------------------------------------------- 2. Mã hóa có xác thực kèm ngữ cảnh (AEAD)
#
#   seal: nonce ← 12 byte ngẫu nhiên (os.urandom);  blob = nonce || AES-256-GCM_K(nonce, plaintext, aad)
#   open: tách nonce, giải mã với cùng aad; thẻ xác thực 128 bit sai thì từ chối.
#
#   AAD không được mã hóa nhưng được xác thực: đổi aad (khoa khác, kênh khác) thì thẻ sai, xác suất qua ≈ 2^-128.
#   Nonce ngẫu nhiên 96 bit: sau n lần mã hóa cùng khóa, xác suất trùng nonce ≈ n² / 2^97, nên đổi khóa trước khi n
#   tới khoảng 2^32 (NIST SP 800-38D). Ở đây n là số lần khoa lưu tài khoản kênh, rất nhỏ.

def aead_seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    """Mã hóa AES-256-GCM, trả về nonce || ciphertext || tag."""

    if len(key) != 32:
        raise ValueError("AES-256 key must be exactly 32 bytes")

    nonce = os.urandom(12)

    ciphertext = AESGCM(key).encrypt(
        nonce,
        plaintext,
        aad
    )

    return nonce + ciphertext


def aead_open(key: bytes, blob: bytes, aad: bytes) -> bytes:
    """Giải mã AES-256-GCM, không tiết lộ nguyên nhân lỗi."""

    try:
        if len(key) != 32:
            raise AeadError("AEAD operation failed")

        # Nonce 12 bytes + authentication tag 16 bytes tối thiểu.
        if len(blob) < 12 + 16:
            raise AeadError("AEAD operation failed")

        nonce = blob[:12]
        ciphertext = blob[12:]

        return AESGCM(key).decrypt(
            nonce,
            ciphertext,
            aad
        )

    except InvalidTag:
        raise AeadError("AEAD operation failed") from None


# ---------------------------------------------------------------- phần nối, Claude đã viết

def signature_keys(cfg):
    return [k for k in (cfg.secret, cfg.secret_previous) if k]


def check_signature(cfg, body: bytes, headers, now=None) -> bool:
    """Kiểm chữ ký sự kiện theo SIGNATURE_MODE. `headers` là dict-like (request.headers)."""
    now = time.time() if now is None else now
    v2 = headers.get(V2_HEADER)
    if cfg.signature_mode == V1:
        return verify(cfg.secret, body, headers.get(SIGNATURE_HEADER))
    if v2 or cfg.signature_mode == V2:
        # có header mới thì chỉ xét header mới: đã gửi chữ ký có thời điểm mà sai thì không cho lùi về chữ ký cũ
        return verify_v2(signature_keys(cfg), body, v2, now, cfg.signature_tolerance)
    return verify(cfg.secret, body, headers.get(SIGNATURE_HEADER))       # both, bên gửi còn cũ


def check_config(cfg):
    """Gọi lúc dịch vụ khởi động. Công tắc bật mà hàm tương ứng chưa có code thì dừng ngay, báo rõ."""
    if cfg.signature_mode not in (V1, BOTH, V2):
        raise SystemExit(f"SIGNATURE_MODE phải là {V1}, {BOTH} hoặc {V2}")
    if cfg.signature_tolerance <= 0:
        raise SystemExit("SIGNATURE_TOLERANCE_SECONDS phải > 0")
    probes = []
    if cfg.signature_mode != V1:
        probes.append((f"SIGNATURE_MODE={cfg.signature_mode}",
                       lambda: verify_v2(["k"], b"", sign_v2("k", b"", 1), 1, 1)))
    if cfg.channel_aead_key:
        probes.append(("CHANNEL_SECRET_AEAD_KEY", lambda: aead_open(b"\0" * KEY_BYTES,
                                                                   aead_seal(b"\0" * KEY_BYTES, b"x", b"a"), b"a")))
    for name, probe in probes:
        try:
            probe()
        except NotImplementedError as e:
            raise SystemExit(f"{name} đã bật nhưng app/hardening.py chưa có code: {e}") from e
