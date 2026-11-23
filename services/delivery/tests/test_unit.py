"""Test đơn vị, không cần Postgres/Redis: chữ ký, phân loại lỗi, backoff, chọn người nhận, kiểm tra sự kiện."""
import json
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import HTTPException

from app import messages
from app.channels import PermanentError, RetryLater, _classify_http
from app.config import Config
from app.main import EVENT_TYPE, parse_event
from app.security import mask, same_token, sign, verify
from app.worker import backoff

FIX = Path(__file__).parent / "fixtures"
CHANGES = json.loads((FIX / "changes-cs-2026.2.json").read_text(encoding="utf-8"))
REPORT = json.loads((FIX / "report-cs-2026.2.json").read_text(encoding="utf-8"))
CFG = replace(Config(), telegram_chat_id="-100", teams_webhook="http://teams", public_url="http://svc")


def row(id_, kind, courses, program="CS", channels=("email",), active=True, chat=None):
    return {"id": id_, "kind": kind, "name": id_, "email": f"{id_.lower()}@example.com", "program": program,
            "courses": list(courses), "telegram_chat_id": chat, "channels": list(channels), "active": active,
            "token": f"tok-{id_}"}


ROWS = [
    row("SV001", "student", ["IT013IU", "IT079IU"]),                          # trực tiếp
    row("SV002", "student", ["IT017IU"], channels=("email", "telegram"), chat="42"),   # gián tiếp, có Telegram
    row("SV003", "student", ["IT079IU"]),                                     # không liên quan
    row("SV004", "student", ["IT013IU"], program="CE"),                       # khác ngành
    row("SV005", "student", ["IT089IU"], active=False),                       # đã hủy nhận
    row("SV006", "student", ["IT089IU"], channels=()),                        # không chọn kênh nào
    row("GV001", "teacher", ["IT013IU"], program=None),
    row("GV002", "teacher", ["MA001IU"], program=None),
]
DATA = {"program": "cs", "version": "2026.2", "tag": "cs-2026.2", "changes": CHANGES, "report": REPORT,
        "links": {"site": "https://site/cs.html", "article": "https://site/tin-tuc/cs-2026.2.html"}}


def test_signature_roundtrip():
    body = b'{"a":1}'
    assert verify("k", body, sign("k", body))
    assert not verify("k", body, sign("other", body))
    assert not verify("k", body + b" ", sign("k", body))
    assert not verify("k", body, None)
    assert not verify("", body, sign("", body))   # chưa đặt secret thì từ chối hết


def test_tokens_and_mask():
    assert same_token("Bearer a", "Bearer a") and not same_token("Bearer a", "Bearer b") and not same_token("Bearer a", None)
    assert mask("sinhvien@gmail.com") == "s***@gmail.com"
    assert "12345" not in mask("123456789")


@pytest.mark.parametrize("status,body,exc,after", [
    (200, b"{}", None, None),
    (202, b"", None, None),
    (429, b'{"parameters": {"retry_after": 7}}', RetryLater, 7),
    (429, b"not json", RetryLater, None),
    (500, b"boom", RetryLater, None),
    (503, b"", RetryLater, None),
    (408, b"", RetryLater, None),
    (400, b"chat not found", PermanentError, None),
    (403, b"blocked", PermanentError, None),
    (404, b"", PermanentError, None),
])
def test_classify_http(status, body, exc, after):
    if exc is None:
        _classify_http(status, body, "X")
        return
    with pytest.raises(exc) as e:
        _classify_http(status, body, "X")
    if exc is RetryLater:
        assert e.value.after == after


def test_backoff_grows_and_caps():
    cfg = replace(Config(), backoff_base=2, backoff_max=60)
    assert 2 <= backoff(cfg, 1) < 4
    assert 8 <= backoff(cfg, 3) < 10
    assert 60 <= backoff(cfg, 20) < 62


def test_build_targets_only_affected_and_respects_preferences():
    msgs = messages.build(DATA, ROWS, CFG)
    personal = {(m["recipient"], m["channel"]): m for m in msgs if m["recipient"] != "broadcast"}
    assert set(personal) == {("SV001", "email"), ("SV002", "email"), ("SV002", "telegram"), ("GV001", "email")}
    assert personal[("SV001", "email")]["kind"] == "sinh viên"
    assert personal[("SV002", "email")]["kind"] == "sinh viên (gián tiếp)"
    assert personal[("GV001", "email")]["kind"] == "giảng viên"
    assert "IT013IU" in personal[("SV001", "email")]["body"]
    assert "unsubscribe?token=tok-SV001" in personal[("SV001", "email")]["body"]
    assert [m["channel"] for m in msgs if m["recipient"] == "broadcast"] == ["telegram", "teams"]
    teams = json.loads(next(m for m in msgs if m["channel"] == "teams")["body"])
    assert teams["type"] == "message"


def test_idempotency_keys_unique_and_stable():
    a, b = messages.build(DATA, ROWS, CFG), messages.build(DATA, ROWS, CFG)
    keys = [m["idem_key"] for m in a]
    assert len(keys) == len(set(keys)) and keys == [m["idem_key"] for m in b]
    assert "cs-2026.2|email|SV001" in keys


def test_first_release_goes_to_all_students_of_program():
    data = {**DATA, "changes": None, "report": None}
    students = {m["recipient"] for m in messages.build(data, ROWS, CFG) if m["kind"].startswith("sinh viên")}
    assert students == {"SV001", "SV002", "SV003"}   # SV004 khác ngành, SV005 hủy, SV006 không có kênh


def event(**over):
    ev = {"specversion": "1.0", "id": "cs-2026.2", "source": "test", "type": EVENT_TYPE,
          "data": {"program": "cs", "version": "2026.2", "tag": "cs-2026.2"}}
    ev.update(over)
    return json.dumps(ev).encode()


def test_parse_event_accepts_valid():
    assert parse_event(event())["data"]["tag"] == "cs-2026.2"


@pytest.mark.parametrize("raw", [
    b"not json",
    b"[1]",
    event(type="other"),
    event(specversion="0.3"),
    event(data={"program": "cs", "version": "2026.2", "tag": "ce-2026.2"}),
    event(data={"program": "cs", "version": "x", "tag": "cs-x"}),
    event(data="text"),
    json.dumps({"specversion": "1.0"}).encode(),
])
def test_parse_event_rejects(raw):
    with pytest.raises(HTTPException) as e:
        parse_event(raw)
    assert e.value.status_code == 400
