"""Gộp trạng thái phân phối theo bản phát hành (app/releases.py), không cần Postgres. Câu SQL thật: tests/sync_e2e.py."""
from datetime import UTC, datetime

from app.releases import merge

T = datetime(2027, 1, 2, 3, 0, tzinfo=UTC)


def rel(tag):
    program, version = tag.split("-")
    return {"tag": tag, "program": program, "version": version, "received_at": T}


def chan(tag, channel, **n):
    return {"tag": tag, "channel": channel, "total": 3, "sent": 3, "dead": 0, "waiting": 0, "first_sent_at": T,
            "last_sent_at": T, **n}


def now(tag, target, status, error=None):
    return {"tag": tag, "target": target, "status": status, "observed_version": None, "last_error": error}


def test_channels_and_digest_go_to_their_release():
    out = merge([rel("cs-2026.9"), rel("ce-2026.9")],
                [chan("cs-2026.9", "email"), chan("ce-2026.9", "zalo", sent=0, waiting=3, first_sent_at=None, last_sent_at=None)],
                [{"tag": "ce-2026.9", "n": 4}], [], [])
    cs, ce = out
    assert [c["channel"] for c in cs["channels"]] == ["email"] and cs["digest"] == 0
    assert cs["channels"][0]["last_sent_at"] == T.isoformat() and cs["received_at"] == T.isoformat()
    assert ce["channels"][0]["waiting"] == 3 and ce["channels"][0]["last_sent_at"] is None and ce["digest"] == 4


def test_target_status_for_current_replaced_and_skipped_versions():
    tags = ["cs-2026.10", "cs-2026.9", "cs-2026.8"]
    log = [{"tag": "cs-2026.10", "target": "lms", "synced_at": None}, {"tag": "cs-2026.9", "target": "lms", "synced_at": None},
           {"tag": "cs-2026.8", "target": "lms", "synced_at": T}]
    out = merge([rel(t) for t in tags], [], [], log, [now("cs-2026.10", "lms", "failing", "LMS trả HTTP 503")])
    got = {r["tag"]: r["targets"][0] for r in out}
    assert got["cs-2026.10"]["status"] == "failing" and got["cs-2026.10"]["last_error"] == "LMS trả HTTP 503"
    assert got["cs-2026.9"]["status"] == "skipped" and got["cs-2026.9"]["synced_at"] is None
    assert got["cs-2026.8"]["status"] == "replaced" and got["cs-2026.8"]["synced_at"] == T.isoformat()
