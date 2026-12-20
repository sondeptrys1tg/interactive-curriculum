"""Test đơn vị chiến dịch nội dung (ADR 0023), không cần Postgres/Redis: kiểm tra đầu vào, ai nhận bài, nội dung tin."""
import json
from datetime import UTC, datetime, timedelta

import pytest
from test_distribution import ACCTS, person
from test_unit import CFG

from app import campaign

NOW = datetime(2026, 12, 21, 1, 0, tzinfo=UTC)     # 8 giờ sáng 21/12 giờ Việt Nam
TZ = "Asia/Ho_Chi_Minh"


def payload(**over):
    p = {"program": "cs", "title": "Giới thiệu CS 2026.8", "audience": ["group", "followers"], "actor": "soan@khoa",
         "posts": [{"send_at": "2027-01-12T08:00", "title": "Môn hot nhất ngành", "body": "Học máy...", "link": ""},
                   {"send_at": "2027-01-05T08:00", "title": "Điểm nổi bật", "body": "Phiên bản mới có...",
                    "link": "https://site/cs.html"}]}
    p.update(over)
    return p


def test_validate_sorts_posts_and_reads_local_time():
    d = campaign.validate(payload(), TZ, NOW, {"cs", "ce"})
    assert [p["title"] for p in d["posts"]] == ["Điểm nổi bật", "Môn hot nhất ngành"]
    assert d["posts"][0]["send_at"] == datetime(2027, 1, 5, 1, 0, tzinfo=UTC)   # 8:00 +07 = 1:00 UTC
    assert d["audience"] == ["followers", "group"] and d["actor"] == "soan@khoa"


@pytest.mark.parametrize("over,error", [
    ({"program": "xx"}, "Ngành"),
    ({"title": ""}, "Tên chiến dịch"),
    ({"audience": ["everyone"]}, "Người nhận"),
    ({"posts": []}, "ít nhất một bài"),
    ({"posts": [{"send_at": "2026-12-20T08:00", "title": "a", "body": "b"}]}, "đã qua"),
    ({"posts": [{"send_at": "2028-06-01T08:00", "title": "a", "body": "b"}]}, "quá xa"),
    ({"posts": [{"send_at": "mai", "title": "a", "body": "b"}]}, "không đúng dạng"),
    ({"posts": [{"send_at": "2027-01-05T08:00", "title": "", "body": "b"}]}, "tiêu đề"),
    ({"posts": [{"send_at": "2027-01-05T08:00", "title": "a", "body": "x" * 4001}]}, "nội dung"),
    ({"posts": [{"send_at": "2027-01-05T08:00", "title": "a", "body": "b", "link": "javascript:alert(1)"}]}, "link"),
    ({"posts": [{"send_at": "2027-01-05T08:00", "title": "a", "body": "b"}] * 21}, "Tối đa"),
])
def test_validate_rejects(over, error):
    with pytest.raises(campaign.Invalid, match=error):
        campaign.validate(payload(**over), TZ, NOW, {"cs"})


POST = {"id": 7, "title": "Môn hot nhất ngành", "body": "Học máy là môn được chọn nhiều nhất.\nCó đồ án thật.",
        "link": "https://site/cs.html"}


def camp(audience):
    return {"program": "cs", "audience": audience}


def test_group_goes_to_faculty_group_channels_only():
    out = campaign.plan_post(POST, camp(["group"]), [person("F1", programs=["cs"], mode="all")], CFG,
                             {**ACCTS, "teams": {"webhook": "x"}})
    assert sorted(m["channel"] for m in out) == ["discord", "teams", "telegram"]
    assert all(m["recipient"] == "broadcast" and m["kind"] == "chiến dịch" for m in out)
    teams = json.loads(next(m["body"] for m in out if m["channel"] == "teams"))
    assert teams["attachments"][0]["content"]["actions"][0]["url"] == "https://site/cs.html"


def test_followers_only_people_who_asked_for_everything_now():
    rows = [
        person("F1", programs=["cs"], mode="all", channels=["email", "zalo"], zalo_user_id="z1"),   # nhận
        person("F2", programs=["cs"], mode="affected"),                                            # chỉ khi liên quan
        person("F3", programs=["cs"], mode="all", frequency="weekly"),                             # bản tin tuần
        person("F4", programs=["ce"], mode="all"),                                                 # ngành khác
        person("F5", programs=["cs"], mode="all", confirmed=False),                                # chưa xác nhận
        person("F6", programs=["cs"], mode="all", active=False),                                   # đã hủy
        person("S1", "student", program="CS", mode="all"),                                         # SV của ngành
    ]
    out = campaign.plan_post(POST, camp(["followers"]), rows, CFG, ACCTS)
    assert sorted((m["recipient"], m["channel"]) for m in out) == [("F1", "email"), ("F1", "zalo"), ("S1", "email")]
    email = next(m for m in out if m["recipient"] == "F1" and m["channel"] == "email")
    assert "Học máy" in email["body"] and "unsubscribe?token=tok-F1" in email["body"]
    assert email["unsubscribe_url"].endswith("tok-F1") and email["subject"] == "[CS] Môn hot nhất ngành"
    zalo = next(m for m in out if m["channel"] == "zalo")
    assert len(zalo["body"]) <= 900 and "https://site/cs.html" in zalo["body"]


def test_channel_without_account_is_skipped():
    rows = [person("F1", programs=["cs"], mode="all", channels=["email", "messenger"], messenger_psid="m1")]
    out = campaign.plan_post(POST, camp(["group", "followers"]), rows, CFG, {"email": {"host": "smtp"}})
    assert [(m["recipient"], m["channel"]) for m in out] == [("F1", "email")]


def test_idem_key_per_post_channel_recipient_and_lowest_priority():
    out = campaign.plan_post(POST, camp(["group", "followers"]), [person("F1", programs=["cs"], mode="all")], CFG, ACCTS)
    keys = [m["idem_key"] for m in out]
    assert len(keys) == len(set(keys)) and all(k.startswith("campaign|7|") for k in keys)
    assert {m["priority"] for m in out} == {campaign.PRIORITY} and campaign.PRIORITY == 3


def test_short_message_keeps_link_and_limit():
    text = campaign.short("[CS] Tiêu đề", "x" * 2000, "https://site/a", "https://svc/preferences?token=t")
    assert len(text) <= 900 and text.endswith("https://svc/preferences?token=t") and "https://site/a" in text


def test_parse_time_keeps_explicit_zone():
    t = campaign.parse_time("2027-01-05T08:00:00Z", TZ)
    assert t == datetime(2027, 1, 5, 8, 0, tzinfo=UTC)
    assert campaign.parse_time("2027-01-05T08:00", TZ).utcoffset() == timedelta(hours=7)
