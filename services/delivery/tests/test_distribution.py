"""Test đơn vị phần phân phối (12/2026), không cần Postgres/Redis: chọn người theo chủ đề, kênh mới, mã hóa
tài khoản kênh, kiểm tra cấu hình khoa, form đăng ký, bản tin tuần."""
import json
from dataclasses import replace
from unittest import mock

import pytest
from cryptography.fernet import Fernet
from test_unit import CFG, DATA, row

from app import accounts, channels, digest, messages, pages
from app.channels import AuthError, PermanentError, RetryLater
from app.crypto import Box, KeyError_


def person(id_, kind="follower", **over):
    r = {**row(id_, kind, over.pop("courses", []), program=over.pop("program", None)), "programs": [], "mode": "affected",
         "frequency": "now", "confirmed": True, "zalo_user_id": None, "messenger_psid": None}
    r.update(over)
    return r


ACCTS = {"email": {"host": "smtp"}, "telegram": {"token": "t", "chat_id": "-1"}, "zalo": {"access_token": "z"},
         "messenger": {"page_token": "m"}, "discord": {"webhooks": {"cs": "https://discord.com/api/webhooks/1/x"}}}


# ---------------------------------------------------------------- chọn người nhận theo chủ đề

@pytest.mark.parametrize("r,expected", [
    (person("F1", programs=["cs"], mode="all"), "follow"),                     # theo dõi cả ngành
    (person("F2", programs=["ce"], mode="all"), None),                         # ngành khác
    (person("F3", courses=["IT013IU"]), "direct"),                             # theo dõi môn bị đổi
    (person("F4", courses=["IT017IU"]), "direct"),                             # môn bị kéo theo: notify.py coi là liên quan
    (person("F5", courses=["MA001IU"]), None),                                 # môn không đổi
    (person("F6", programs=["cs"], mode="all", confirmed=False), None),        # chưa xác nhận
    (person("F7", programs=["cs"], mode="all", active=False), None),           # đã hủy
    (person("S1", "student", program="CS", courses=["IT079IU"], mode="all"), "follow"),   # SV muốn mọi lần
    (person("S2", "student", program="CS", courses=["IT079IU"]), None),        # SV không liên quan, chỉ khi liên quan
    (person("S3", "student", program="CS", courses=["IT017IU"]), "indirect"),  # SV bị ảnh hưởng gián tiếp
])
def test_pick_by_topic(r, expected):
    out = messages.plan(DATA, [r], CFG, ACCTS)
    relations = {m["kind"] for m in out["messages"] if m["recipient"] == r["id"]}
    if expected is None:
        assert not relations
    else:
        assert relations, f"{r['id']} phải nhận tin ({expected})"
        if expected == "follow":
            assert relations == {"theo dõi"}
        if expected == "indirect":
            assert relations == {"sinh viên (gián tiếp)"}


def test_weekly_goes_to_digest_not_messages():
    r = person("W1", programs=["cs"], mode="all", frequency="weekly")
    out = messages.plan(DATA, [r], CFG, ACCTS)
    assert not [m for m in out["messages"] if m["recipient"] == "W1"]
    assert out["digest"] == [{"subscriber_id": "W1", "relation": "follow", "subject": out["digest"][0]["subject"],
                              "lines": out["digest"][0]["lines"]}]
    assert out["digest"][0]["lines"]


def test_new_channels_and_unavailable_are_counted():
    r = person("Z1", programs=["cs"], mode="all", zalo_user_id="z-1", messenger_psid="m-1",
               channels=["email", "zalo", "messenger"])
    only_email = {"email": {"host": "smtp"}}
    out = messages.plan(DATA, [r], CFG, only_email)
    assert [m["channel"] for m in out["messages"]] == ["email"]
    assert out["skipped"] == {"zalo": 1, "messenger": 1}
    out = messages.plan(DATA, [r], CFG, ACCTS)
    by = {m["channel"]: m for m in out["messages"]}
    assert set(by) == {"telegram", "discord", "email", "zalo", "messenger"}   # telegram, discord: kênh chung
    assert len(by["zalo"]["body"]) <= messages.SHORT_LIMIT and "preferences?token=" in by["zalo"]["body"]
    assert by["email"]["unsubscribe_url"].endswith("/unsubscribe?token=tok-Z1")
    assert by["zalo"]["unsubscribe_url"] is None
    assert by["discord"]["address"] == "cs"


def test_discord_only_for_programs_with_webhook():
    accts = {**ACCTS, "discord": {"webhooks": {"ce": "https://discord.com/api/webhooks/1/x"}}}
    assert "discord" not in {m["channel"] for m in messages.plan(DATA, [], CFG, accts)["messages"]}


def test_short_message_fits_limit():
    lines = [f"Môn IT{i:03d}IU chuyển từ kỳ 3 sang kỳ 4 vì lý do rất dài " * 3 for i in range(30)]
    text = messages._short("Tiêu đề", lines, "https://site/x", "https://svc/preferences?token=abc")
    assert len(text) <= messages.SHORT_LIMIT
    assert text.endswith("https://svc/preferences?token=abc") and "thay đổi khác" in text


# ---------------------------------------------------------------- mã hóa tài khoản kênh

def test_box_roundtrip_and_rotation():
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    sealed = Box(old).seal({"token": "bí mật"})
    assert "bí mật" not in sealed
    both = Box(f"{new},{old}")
    assert both.open(sealed) == {"token": "bí mật"}            # khóa cũ vẫn đọc được
    rotated = both.rotate(sealed)
    assert Box(new).open(rotated) == {"token": "bí mật"}       # sau khi mã hóa lại chỉ cần khóa mới
    with pytest.raises(KeyError_):
        Box(new).open(sealed)                                  # bỏ khóa cũ quá sớm: báo rõ, không trả rác


def test_box_disabled_and_invalid_key():
    assert not Box("").enabled
    with pytest.raises(KeyError_):
        Box("").seal({})
    with pytest.raises(KeyError_):
        Box("khong-phai-khoa")


# ---------------------------------------------------------------- kiểm tra cấu hình khoa nhập

@pytest.mark.parametrize("channel,config,ok", [
    ("discord", {"webhooks": "https://discord.com/api/webhooks/1/abc"}, True),
    ("discord", {"webhooks": {"CS": "https://discord.com/api/webhooks/1/abc"}}, True),
    ("discord", {"webhooks": "http://discord.com/api/webhooks/1/abc"}, False),       # không phải https
    ("discord", {"webhooks": "https://169.254.169.254/latest/meta-data"}, False),    # SSRF tới địa chỉ nội bộ
    ("discord", {"webhooks": "https://discord.com.evil.test/x"}, False),
    ("teams", {"webhook": "https://khoa.webhook.office.com/webhookb2/x"}, True),
    ("teams", {"webhook": "https://localhost/x"}, False),
    ("email", {"host": "smtp.gmail.com", "mail_from": "khoa@x.edu.vn", "port": "587"}, True),
    ("email", {"host": "smtp.gmail.com", "mail_from": "khoa@x.edu.vn", "port": 6379}, False),   # cổng Redis
    ("email", {"host": "smtp.gmail.com", "mail_from": "khong-co-a-cong"}, False),
    ("telegram", {"chat_id": "-1"}, False),
    ("zalo", {"access_token": "x", "refresh_token": "y", "app_id": "1", "app_secret": "s"}, True),
    ("messenger", {"page_token": "x", "tag": "ACCOUNT_UPDATE"}, True),
    ("messenger", {"page_token": "x", "tag": "QUANG_CAO"}, False),
    ("sms", {}, False),
])
def test_validate_account(channel, config, ok, monkeypatch):
    monkeypatch.delenv("ALLOW_ANY_WEBHOOK_HOST", raising=False)
    if ok:
        out = accounts.validate(channel, config)
        if channel == "discord":
            assert all(k == k.lower() for k in out["webhooks"])
        if channel == "email":
            assert isinstance(out["port"], int) and out["starttls"] is True
    else:
        with pytest.raises(accounts.Invalid):
            accounts.validate(channel, config)


def test_summary_never_shows_secrets():
    s = accounts.summary("zalo", {"access_token": "abcdefghijkl1234", "app_id": "99", "app_secret": "supersecret"})
    assert "abcdefghijkl" not in json.dumps(s) and "supersecret" not in json.dumps(s) and s["app_id"] == "99"
    d = accounts.summary("discord", {"webhooks": {"cs": "https://discord.com/api/webhooks/1/TOKENxyz9"}})
    assert "TOKEN" not in json.dumps(d)


# ---------------------------------------------------------------- kênh mới: phân loại lỗi

def fake_post(status, body):
    return mock.patch.object(channels, "_post_json", return_value=(status, json.dumps(body).encode()
                                                                    if not isinstance(body, bytes) else body))


D = {"address": "x", "body": "nội dung", "subject": "s", "idem_key": "k"}


@pytest.mark.parametrize("sender,acct,status,body,exc", [
    ("discord", {"webhooks": {"*": "https://discord.com/api/webhooks/1/x"}}, 204, b"", None),
    ("discord", {"webhooks": {"*": "https://discord.com/api/webhooks/1/x"}}, 429, {"retry_after": 1.5}, RetryLater),
    ("discord", {"webhooks": {"*": "https://discord.com/api/webhooks/1/x"}}, 404, {"code": 10015}, AuthError),
    ("discord", {"webhooks": {}}, 204, b"", AuthError),
    ("zalo", {"access_token": "z"}, 200, {"error": 0}, None),
    ("zalo", {"access_token": "z"}, 200, {"error": -216, "message": "Access token is invalid"}, AuthError),
    ("zalo", {"access_token": "z"}, 200, {"error": -213, "message": "User has not followed OA"}, PermanentError),
    ("zalo", {"access_token": "z"}, 502, b"", RetryLater),
    ("messenger", {"page_token": "m"}, 200, {"message_id": "1"}, None),
    ("messenger", {"page_token": "m"}, 400, {"error": {"code": 190, "message": "expired"}}, AuthError),
    ("messenger", {"page_token": "m"}, 400, {"error": {"code": 613, "message": "rate"}}, RetryLater),
    ("messenger", {"page_token": "m"}, 400, {"error": {"code": 100, "message": "no user"}}, PermanentError),
    ("telegram", {"token": "t"}, 404, {"ok": False}, AuthError),
    ("teams", {"webhook": "https://x"}, 410, b"", AuthError),
])
def test_new_channel_errors(sender, acct, status, body, exc):
    d = {**D, "body": json.dumps({"type": "message"})} if sender == "teams" else D
    with fake_post(status, body):
        if exc is None:
            channels.SENDERS[sender](CFG, acct, d)
        else:
            with pytest.raises(exc) as e:
                channels.SENDERS[sender](CFG, acct, d)
            if sender == "discord" and status == 429:
                assert e.value.after == 1.5


def test_discord_payload_blocks_mass_mentions_and_truncates():
    with fake_post(204, b"") as p:
        channels.send_discord(CFG, {"webhooks": {"cs": "https://discord.com/api/webhooks/1/x"}},
                              {**D, "address": "cs", "body": "@everyone " + "a" * 3000})
    url, payload = p.call_args.args
    assert url.endswith("?wait=true") and payload["allowed_mentions"] == {"parse": []}
    assert len(payload["content"]) == channels.DISCORD_LIMIT


def test_messenger_uses_tag_outside_window():
    with fake_post(200, {}) as p:
        channels.send_messenger(CFG, {"page_token": "m", "tag": "ACCOUNT_UPDATE"}, D)
    payload = p.call_args.args[1]
    assert payload["messaging_type"] == "MESSAGE_TAG" and payload["tag"] == "ACCOUNT_UPDATE"


def test_email_has_one_click_unsubscribe_headers():
    sent = {}

    class FakeSMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            sent["msg"] = msg

    with mock.patch.object(channels, "_SMTPv4", FakeSMTP):
        channels.send_email(CFG, {"host": "h", "mail_from": "a@b"}, {**D, "unsubscribe_url": "https://svc/unsubscribe?token=t"})
    assert sent["msg"]["List-Unsubscribe"] == "<https://svc/unsubscribe?token=t>"
    assert sent["msg"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


# ---------------------------------------------------------------- form đăng ký

def form(**kw):
    return {k: (v if isinstance(v, list) else [v]) for k, v in kw.items()}


PROGS = ["cs", "ce", "ne", "ds"]


@pytest.mark.parametrize("f,error", [
    (form(email="a@x.edu.vn", kind="follower", programs="cs", mode="all"), None),
    (form(email="A@X.EDU.VN", kind="student", program="CS", courses="it013iu, IT079IU", mode="affected"), None),
    (form(email="khong-hop-le", kind="follower", programs="cs", mode="all"), "Email"),
    (form(email="a@gmail.com", kind="follower", programs="cs", mode="all"), "Chỉ nhận"),     # sai miền
    (form(email="a@x.edu.vn", kind="student", mode="all"), "ngành"),                          # SV thiếu ngành
    (form(email="a@x.edu.vn", kind="follower", mode="affected"), "mã môn"),                   # chỉ khi liên quan, không có môn
    (form(email="a@x.edu.vn", kind="follower", mode="all"), "ít nhất một ngành"),
    (form(email="a@x.edu.vn", kind="admin", programs="cs", mode="all"), "sinh viên"),
    (form(email="a@x.edu.vn", kind="follower", programs="cs", mode="all", frequency="hourly"), "không hợp lệ"),
])
def test_parse_signup(f, error):
    if error is None:
        v = pages.parse_signup(f, PROGS, {"x.edu.vn"})
        assert v["email"] == v["email"].lower()
        assert all(c == c.upper() for c in v["courses"])
    else:
        with pytest.raises(pages.Invalid) as e:
            pages.parse_signup(f, PROGS, {"x.edu.vn"})
        assert error in str(e.value)


def test_pages_escape_user_input():
    html = pages.subscribe_form(PROGS, {"email": '"><script>alert(1)</script>', "name": "<b>x</b>"}, "lỗi <i>")
    assert "<script>" not in html and "<b>x</b>" not in html and "<i>" not in html


def test_confirm_page_get_does_not_confirm_by_itself():
    html = pages.confirm_page({"token": "t", "name": "A", "email": "a@x", "confirmed": False})
    assert "<form method=post" in html and "token" in html


# ---------------------------------------------------------------- bản tin tuần

def test_digest_compose_lists_every_release_once():
    items = [{"tag": "cs-2026.2", "subject": "[CS 2026.2] a", "lines": ["x"]},
             {"tag": "ce-2026.3", "subject": "[CE 2026.3] b", "lines": json.dumps([f"d{i}" for i in range(12)])}]
    subject, body, short = digest.compose(CFG, {"name": "A", "token": "t"}, items)
    assert "2 phiên bản" in subject and "cs-2026.2" in subject and "ce-2026.3" in subject
    assert "(và 2 thay đổi khác)" in body and "unsubscribe?token=t" in body
    assert len(short) <= 900


def test_digest_slot_once_per_week_and_catches_up():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    cfg = replace(CFG, digest_weekday=0, digest_hour=8)
    tz = ZoneInfo("Asia/Ho_Chi_Minh")
    sunday = datetime(2026, 12, 6, 23, 0, tzinfo=tz)
    monday_7 = datetime(2026, 12, 7, 7, 59, tzinfo=tz)
    monday_8 = datetime(2026, 12, 7, 8, 0, tzinfo=tz)
    tuesday = datetime(2026, 12, 8, 9, 0, tzinfo=tz)
    assert digest.slot(cfg, sunday) == digest.slot(cfg, monday_7) == "2026-11-30"   # chưa tới lịch tuần này
    assert digest.slot(cfg, monday_8) == digest.slot(cfg, tuesday) == "2026-12-07"  # tới lịch; máy tắt thì thứ Ba chạy bù
    thursday = replace(cfg, digest_weekday=3)
    assert digest.slot(thursday, monday_8) == "2026-12-03"     # lịch thứ Năm: thứ Hai vẫn thuộc lịch thứ Năm tuần trước
