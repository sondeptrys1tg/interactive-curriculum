"""Đặc tả phần S (app/hardening.py, SON viết). Hàm nào chưa có code (NotImplementedError) thì test của nó được bỏ qua,
nên CI vẫn xanh trong lúc SON viết dần. Test phần nối (chế độ v1, đọc bản Fernet cũ, check_config) chạy ngay.

Chạy:  pytest -q -rs tests/test_hardening.py
"""
import base64
import hashlib
import hmac
import os
from dataclasses import replace

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import hardening
from app.config import Config
from app.crypto import Box, KeyError_, aad_for
from app.security import SIGNATURE_HEADER, sign

BODY = b'{"id":"cs-2026.9","data":{"tag":"cs-2026.9"}}'
T = 1_767_000_000
KEY = os.urandom(32)


def spec(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except NotImplementedError as e:
        pytest.skip(str(e))


def expected_v2(secret, body, t):
    return f"t={t},v1=" + hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()


def cfg(**kw):
    base = {"secret": "k-moi", "secret_previous": "", "signature_mode": "v1", "signature_tolerance": 300,
            "channel_aead_key": ""}
    return replace(Config(), **{**base, **kw})


# ---------------------------------------------------------------- 1. chữ ký có thời điểm

def test_sign_v2_format():
    assert spec(hardening.sign_v2, "k", BODY, T) == expected_v2("k", BODY, T)
    assert hardening.sign_v2("k", BODY, T + 1) != hardening.sign_v2("k", BODY, T)   # t nằm trong phần được ký


@pytest.mark.parametrize(("skew", "ok"), [(0, True), (300, True), (-300, True), (301, False), (-301, False),
                                          (86_400, False)])
def test_verify_v2_window(skew, ok):
    header = expected_v2("k", BODY, T)
    assert spec(hardening.verify_v2, ["k"], BODY, header, T + skew, 300) is ok


def test_verify_v2_rejects_tamper_and_wrong_key():
    header = expected_v2("k", BODY, T)
    assert spec(hardening.verify_v2, ["k"], BODY + b" ", header, T, 300) is False
    assert hardening.verify_v2(["khac"], BODY, header, T, 300) is False
    # đổi t mà giữ chữ ký cũ (kéo dài hạn của một sự kiện bị bắt): phải hỏng
    forged = header.replace(f"t={T}", f"t={T + 1000}")
    assert hardening.verify_v2(["k"], BODY, forged, T + 1000, 300) is False


def test_verify_v2_key_rotation():
    header = expected_v2("k-cu", BODY, T)
    assert spec(hardening.verify_v2, ["k-moi", "k-cu"], BODY, header, T, 300) is True
    assert hardening.verify_v2(["k-moi", ""], BODY, header, T, 300) is False
    assert hardening.verify_v2(["", "k-cu"], BODY, header, T, 300) is True
    assert hardening.verify_v2([], BODY, header, T, 300) is False


@pytest.mark.parametrize("header", [None, "", "t=abc,v1=00", f"v1={'0' * 64}", f"t={T}", "garbage", f"t={T},v1=",
                                    f"t={T},v1=zz", f"t=,v1={'0' * 64}"])
def test_verify_v2_malformed_is_false_not_error(header):
    assert spec(hardening.verify_v2, ["k"], BODY, header, T, 300) is False


# ---------------------------------------------------------------- phần nối: check_signature theo SIGNATURE_MODE

def test_v1_mode_unchanged():
    c = cfg()
    assert hardening.check_signature(c, BODY, {SIGNATURE_HEADER: sign("k-moi", BODY)}, now=T)
    assert not hardening.check_signature(c, BODY, {SIGNATURE_HEADER: sign("sai", BODY)}, now=T)
    # v1 không đọc header mới, kể cả khi có
    assert not hardening.check_signature(c, BODY, {hardening.V2_HEADER: expected_v2("k-moi", BODY, T)}, now=T)


def test_v2_and_both_modes():
    spec(hardening.verify_v2, ["k"], BODY, expected_v2("k", BODY, T), T, 300)
    old = {SIGNATURE_HEADER: sign("k-moi", BODY)}
    new = {hardening.V2_HEADER: expected_v2("k-moi", BODY, T)}
    both, v2 = cfg(signature_mode="both"), cfg(signature_mode="v2")
    assert hardening.check_signature(both, BODY, old, now=T)                 # bên gửi chưa chuyển
    assert hardening.check_signature(both, BODY, new, now=T)
    assert not hardening.check_signature(both, BODY, new, now=T + 301)       # quá hạn
    bad_new = {**old, hardening.V2_HEADER: expected_v2("k-moi", BODY, T - 3600)}
    assert not hardening.check_signature(both, BODY, bad_new, now=T)         # có header mới mà sai: không lùi về cũ
    assert not hardening.check_signature(v2, BODY, old, now=T)               # v2 bỏ chữ ký cũ
    assert hardening.check_signature(v2, BODY, new, now=T)
    rotated = cfg(signature_mode="v2", secret="k-moi-hon", secret_previous="k-moi")
    assert hardening.check_signature(rotated, BODY, new, now=T)


# ---------------------------------------------------------------- 2. AEAD

def test_aead_roundtrip_and_format():
    blob = spec(hardening.aead_seal, KEY, b"token-bot", b"channel_accounts|cntt|telegram")
    assert len(blob) == hardening.NONCE_BYTES + len(b"token-bot") + 16                # nonce || bản mã || thẻ 128 bit
    assert AESGCM(KEY).decrypt(blob[:12], blob[12:], b"channel_accounts|cntt|telegram") == b"token-bot"
    assert hardening.aead_open(KEY, blob, b"channel_accounts|cntt|telegram") == b"token-bot"
    assert hardening.aead_seal(KEY, b"token-bot", b"a") != hardening.aead_seal(KEY, b"token-bot", b"a")  # nonce mới


def test_aead_rejects_wrong_context_key_and_tamper():
    blob = spec(hardening.aead_seal, KEY, b"token-bot", b"channel_accounts|cntt|telegram")
    with pytest.raises(hardening.AeadError):
        hardening.aead_open(KEY, blob, b"channel_accounts|dtvt|telegram")            # chép sang khoa khác
    with pytest.raises(hardening.AeadError):
        hardening.aead_open(os.urandom(32), blob, b"channel_accounts|cntt|telegram")
    for i in (0, 12, len(blob) - 1):                                                  # nonce, bản mã, thẻ
        bad = bytearray(blob)
        bad[i] ^= 1
        with pytest.raises(hardening.AeadError):
            hardening.aead_open(KEY, bytes(bad), b"channel_accounts|cntt|telegram")
    for short in (b"", blob[:11], blob[:27]):
        with pytest.raises(hardening.AeadError):
            hardening.aead_open(KEY, short, b"channel_accounts|cntt|telegram")


def test_aead_key_length():
    spec(hardening.aead_seal, KEY, b"x", b"a")
    with pytest.raises(ValueError):
        hardening.aead_seal(b"\0" * 16, b"x", b"a")


# ---------------------------------------------------------------- phần nối: Box (app/crypto.py)

FERNET = Fernet.generate_key().decode()
AEAD_KEY = base64.urlsafe_b64encode(KEY).decode()
CONF = {"bot_token": "123:abc", "chat_id": "-100"}


def test_box_without_aead_unchanged():
    box = Box(FERNET)
    token = box.seal(CONF, aad_for("cntt", "telegram"))
    assert not token.startswith("v2.") and box.open(token) == CONF   # Fernet bỏ qua aad
    assert box.open(token, aad_for("dtvt", "telegram")) == CONF      # điểm yếu hiện tại: chép sang khoa khác vẫn mở


def test_box_aead_reads_old_fernet_rows():
    old = Box(FERNET).seal(CONF)
    assert Box(FERNET, AEAD_KEY).open(old, aad_for("cntt", "telegram")) == CONF


def test_box_aead_binds_row():
    box = Box(FERNET, AEAD_KEY)
    token = spec(box.seal, CONF, aad_for("cntt", "telegram"))
    assert token.startswith("v2.") and box.open(token, aad_for("cntt", "telegram")) == CONF
    with pytest.raises(KeyError_):
        box.open(token, aad_for("dtvt", "telegram"))
    with pytest.raises(KeyError_):
        box.open(token, aad_for("cntt", "email"))
    with pytest.raises(KeyError_):
        Box(FERNET).open(token, aad_for("cntt", "telegram"))          # tắt AEAD mà DB đã có bản v2: báo rõ
    upgraded = box.rotate(Box(FERNET).seal(CONF), aad_for("cntt", "telegram"))
    assert upgraded.startswith("v2.") and box.open(upgraded, aad_for("cntt", "telegram")) == CONF


@pytest.mark.parametrize("key", ["khong-phai-base64!!", base64.urlsafe_b64encode(b"ngan").decode()])
def test_box_bad_aead_key(key):
    with pytest.raises(KeyError_):
        Box(FERNET, key)


# ---------------------------------------------------------------- check_config

def implemented(fn, *args):
    try:
        fn(*args)
        return True
    except NotImplementedError:
        return False


def test_check_config_defaults_ok():
    hardening.check_config(cfg())


def test_check_config_rejects_bad_values():
    with pytest.raises(SystemExit):
        hardening.check_config(cfg(signature_mode="v3"))
    with pytest.raises(SystemExit):
        hardening.check_config(cfg(signature_tolerance=0))


def test_check_config_switch_without_code_stops():
    if implemented(hardening.sign_v2, "k", b"", 1):
        hardening.check_config(cfg(signature_mode="v2"))
    else:
        with pytest.raises(SystemExit, match="SIGNATURE_MODE=v2"):
            hardening.check_config(cfg(signature_mode="v2"))
    if implemented(hardening.aead_seal, KEY, b"x", b"a"):
        hardening.check_config(cfg(channel_aead_key=AEAD_KEY))
    else:
        with pytest.raises(SystemExit, match="CHANNEL_SECRET_AEAD_KEY"):
            hardening.check_config(cfg(channel_aead_key=AEAD_KEY))


# ---------------------------------------------------------------- POST /events dùng check_signature

def test_events_endpoint_uses_mode(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    client = TestClient(main.app)          # không chạy lifespan: chỉ thử nhánh từ chối chữ ký, chưa chạm DB
    monkeypatch.setattr(main, "cfg", cfg())
    r = client.post("/events", content=BODY, headers={SIGNATURE_HEADER: sign("sai", BODY)})
    assert r.status_code == 401 and SIGNATURE_HEADER in r.json()["detail"]
    monkeypatch.setattr(main, "cfg", cfg(signature_mode="v2"))
    r = spec(client.post, "/events", content=BODY, headers={SIGNATURE_HEADER: sign("k-moi", BODY)})
    assert r.status_code == 401 and hardening.V2_HEADER in r.json()["detail"]   # v2 không nhận chữ ký cũ
