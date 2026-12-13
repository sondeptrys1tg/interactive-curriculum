"""Test đơn vị cho đối soát (app/sync.py, app/targets.py), không cần Postgres: một vòng step() với đích giả."""
from dataclasses import replace

from app import sync, targets
from app.config import Config

CFG = replace(Config(), sync_recheck=300, sync_backoff_base=5, sync_backoff_max=60, lms_url="http://lms", sync_pages=True)


class FakeTarget:
    def __init__(self, mode="push", have=None, down=False, sticky=False):
        self.name, self.mode = "lms" if mode == "push" else "pages", mode
        self.have, self.down, self.sticky = have, down, sticky
        self.calls = []

    def observe(self, program, payload):
        self.calls.append("observe")
        if self.down:
            raise targets.TargetError("LMS trả HTTP 503")
        return self.have

    def apply(self, program, payload):
        self.calls.append("apply")
        if self.down:
            raise targets.TargetError("LMS trả HTTP 503")
        if not self.sticky:   # sticky: nhận PUT nhưng không đổi gì (đích hỏng kiểu khác)
            self.have = payload["version"]


class OpenBreaker(sync.NoBreaker):
    state = "open"

    def allow(self):
        return False


class CountingBreaker(sync.NoBreaker):
    def __init__(self):
        self.ok = self.fail = 0

    def record_success(self):
        self.ok += 1

    def record_failure(self):
        self.fail += 1


def row(status="pending", expected="2026.31", attempts=0, applies=0, drift=0, target="lms"):
    return {"target": target, "program": "ds", "tag": f"ds-{expected}", "expected_version": expected,
            "status": status, "attempts": attempts, "applies": applies, "drift_count": drift,
            "payload": {"program": "ds", "version": expected, "tag": f"ds-{expected}",
                        "catalog_url": "http://site/ds.json"}}


def actions(logs):
    return [a for a, _, _ in logs]


def test_push_when_missing_then_in_sync():
    t, b = FakeTarget(have=None), CountingBreaker()
    upd, nxt, logs = sync.step(row(), t, b, CFG)
    assert t.calls == ["observe", "apply", "observe"]
    assert upd["status"] == "in_sync" and upd["applies"] == 1 and upd["synced_at"] and upd["last_error"] is None
    assert nxt == CFG.sync_recheck and actions(logs) == ["applied", "converged"] and b.ok == 1


def test_already_in_sync_only_observes():
    t = FakeTarget(have="2026.31")
    upd, nxt, logs = sync.step(row(status="in_sync"), t, sync.NoBreaker(), CFG)
    assert t.calls == ["observe"] and upd["status"] == "in_sync" and "synced_at" not in upd and logs == []
    assert nxt == CFG.sync_recheck


def test_target_down_backs_off_and_never_gives_up():
    t, b = FakeTarget(down=True), CountingBreaker()
    delays = []
    r = row()
    for _ in range(12):
        upd, nxt, logs = sync.step(r, t, b, CFG)
        assert upd["status"] == "failing" and "503" in upd["last_error"] and actions(logs) == ["error"]
        delays.append(nxt)
        r = {**r, **upd}
    assert r["attempts"] == 12 and b.fail == 12
    assert delays[0] < delays[3] < delays[6]                       # backoff mũ
    assert max(delays) <= CFG.sync_backoff_max + CFG.sync_backoff_base   # nhưng thưa nhất là backoff_max
    t.down = False                                                  # LMS sống lại
    upd, _, logs = sync.step(r, t, b, CFG)
    assert upd["status"] == "in_sync" and upd["attempts"] == 0 and actions(logs) == ["applied", "converged"]


def test_drift_after_in_sync_is_counted_and_fixed():
    t = FakeTarget(have="2026.1")   # có người sửa tay trên LMS
    upd, _, logs = sync.step(row(status="in_sync", applies=1, drift=2), t, sync.NoBreaker(), CFG)
    assert upd["drift_count"] == 3 and upd["status"] == "in_sync" and t.have == "2026.31"
    assert actions(logs) == ["drift", "applied", "converged"]


def test_apply_accepted_but_not_changed_is_failure():
    t = FakeTarget(have="2026.1", sticky=True)
    upd, _, _ = sync.step(row(), t, sync.NoBreaker(), CFG)
    assert upd["status"] == "failing" and "vẫn báo 2026.1" in upd["last_error"] and upd["observed_version"] == "2026.1"


def test_observe_only_target_waits_and_never_applies():
    t = FakeTarget(mode="observe", have="2026.30")   # Pages vẫn bản cũ (ví dụ publish đã tự rollback)
    upd, _, logs = sync.step(row(target="pages"), t, sync.NoBreaker(), CFG)
    assert t.calls == ["observe"] and upd["status"] == "waiting" and "2026.30" in upd["last_error"]
    assert actions(logs) == ["waiting"]
    upd2, _, logs2 = sync.step({**row(target="pages"), **upd}, t, sync.NoBreaker(), CFG)
    assert logs2 == []   # không ghi nhật ký lặp lại mỗi vòng
    t.have = "2026.31"
    upd3, _, logs3 = sync.step({**row(target="pages"), **upd2}, t, sync.NoBreaker(), CFG)
    assert upd3["status"] == "in_sync" and actions(logs3) == ["converged"]


def test_open_breaker_skips_call():
    t = FakeTarget(down=True)
    upd, _, logs = sync.step(row(status="failing", attempts=4), t, OpenBreaker(), CFG)
    assert t.calls == [] and "mạch ngắt" in upd["last_error"] and "attempts" not in upd and logs == []


def test_unexpected_exception_is_a_failure_not_a_crash():
    class Boom(FakeTarget):
        def observe(self, program, payload):
            raise KeyError("x")
    upd, _, _ = sync.step(row(), Boom(), sync.NoBreaker(), CFG)
    assert upd["status"] == "failing" and "KeyError" in upd["last_error"]


def test_enabled_targets_and_catalog_url():
    data = {"program": "ds", "version": "2026.31", "tag": "ds-2026.31",
            "links": {"site": "https://u.github.io/r/ds.html"}}
    assert targets.catalog_url(data["links"]) == "https://u.github.io/r/ds.json"
    assert [t.name for t in targets.enabled(CFG, data)] == ["lms", "pages"]
    assert [t.name for t in targets.enabled(replace(CFG, lms_url=""), data)] == ["pages"]
    assert targets.enabled(replace(CFG, lms_url="", sync_pages=False), data) == []
    assert [t.name for t in targets.enabled(CFG, {**data, "links": {}})] == ["lms"]
    assert sync.payload_for(data)["catalog_url"] == "https://u.github.io/r/ds.json"



def test_breaker_key_is_per_host():
    """Breaker theo (đích, máy chủ): trang của web A sập không chặn việc kiểm tra trang của web B."""
    pages = targets.Pages(timeout=1)
    assert pages.endpoint({"catalog_url": "https://a.example.test/x/cs.json"}) == "a.example.test"
    assert pages.endpoint({"catalog_url": "http://mock-lms:9100/site/ds.json"}) == "mock-lms:9100"
    assert pages.endpoint({}) == ""
    assert targets.Lms("http://mock-lms:9100", "", 1).endpoint({"catalog_url": "https://a.example.test/cs.json"}) \
        == "mock-lms:9100"
