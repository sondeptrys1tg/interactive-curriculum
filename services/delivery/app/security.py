"""Chữ ký HMAC cho sự kiện từ CI, so sánh token, che địa chỉ khi trả qua API."""
import hashlib
import hmac

SIGNATURE_HEADER = "X-Signature-256"


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify(secret: str, body: bytes, signature: str | None) -> bool:
    if not secret or not signature:
        return False
    return hmac.compare_digest(sign(secret, body), signature.strip())


def same_token(expected: str, given: str | None) -> bool:
    return bool(expected) and bool(given) and hmac.compare_digest(expected, given)


def mask(address: str) -> str:
    """s***@gmail.com, 12***89: đủ để đối chiếu, không lộ địa chỉ đầy đủ qua API."""
    if not address:
        return ""
    if "@" in address:
        user, domain = address.split("@", 1)
        return f"{user[:1]}***@{domain}"
    return f"{address[:2]}***{address[-2:]}" if len(address) > 4 else "***"
