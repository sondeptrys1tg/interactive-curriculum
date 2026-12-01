"""Thông báo theo người nhận và hỏi đáp: chạy không cần mạng, Claude được thay bằng bản giả."""
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import curriculum, messages, qa
from app.llm import Claude, Unavailable
from app.main import app

ROOT = Path(__file__).resolve().parents[3]


class FakeClaude:
    """Trả lần lượt các bản nháp đã định, hoặc ném Unavailable."""

    enabled, version = True, "fake:claude"

    def __init__(self, *outputs):
        self.outputs, self.prompts = list(outputs), []

    def structured(self, system, user, schema, **kw):
        self.prompts.append((system, user, kw))
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return schema(**out)


@pytest.fixture(scope="session")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("site")
    subprocess.run([sys.executable, str(ROOT / "curriculum/tools/export.py"), "--data", str(ROOT / "curriculum/data"),
                    "--out", str(out)], check=True, capture_output=True)
    return out


@pytest.fixture
def client(site):
    saved = app.state.store, app.state.claude
    app.state.store, app.state.claude = curriculum.Store(directory=site), Claude(provider="off")
    yield TestClient(app)
    app.state.store, app.state.claude = saved


SWAP = {
    "program": "CS", "program_name": "Computer Science", "version": "2026.9", "from_version": "2026.8",
    "changes": ["IT013IU chuyển từ kỳ 4 sang kỳ 3", "IT089IU chuyển từ kỳ 3 sang kỳ 4"],
    "downstream": ["IT017IU"], "risk": "trung bình", "audience": "student", "relation": "direct",
    "recipient_courses": ["IT013IU"], "channel": "zalo", "link": "https://example.edu/tin-tuc/cs-2026.9.html",
}


def req(**kw):
    return messages.ChangeMessageRequest(**{**SWAP, **kw})


# ---------------------------------------------------------------- thông báo

def test_template_without_ai_passes_own_checks(client):
    for channel in messages.CHANNELS:
        for audience in ("student", "teacher", "dean", "public"):
            r = client.post("/v1/change/message", json={**SWAP, "channel": channel, "audience": audience})
            assert r.status_code == 200
            body = r.json()
            assert body["source"] == "template" and body["model_version"] == "template"
            assert messages.check(req(channel=channel, audience=audience), body["subject"], body["text"]) == []


def test_ai_draft_used_when_grounded():
    fake = FakeClaude({"subject": "CS 2026.9: IT013IU lên kỳ 3",
                       "text": "Chào bạn, CS 2026.9 đưa IT013IU lên kỳ 3. Xem lại kế hoạch học nhé: "
                               "https://example.edu/tin-tuc/cs-2026.9.html"})
    out = messages.write(req(), fake)
    assert out.source == "ai" and "IT013IU" in out.text
    _system, user, kw = fake.prompts[0]
    assert "zalo" in user and "IT017IU" in user and kw["effort"] == "low"


@pytest.mark.parametrize("subject,text,problem", [
    ("CS 2026.9", "CS 2026.9: IT013IU và IT999IU đổi kỳ.", "mã môn"),            # bịa mã môn
    ("CS 2026.9", "CS 2026.10 có thay đổi IT013IU.", "phiên bản lạ"),            # sai phiên bản
    ("CS 2026.9", "CS 2026.9 đổi IT013IU, xem https://evil.example/x", "link"),  # link lạ
    ("CS", "Chương trình có thay đổi IT013IU.", "phiên bản mới"),                # thiếu phiên bản
    ("CS 2026.9", "CS 2026.9 " + "rất dài " * 200, "tối đa"),                    # quá dài cho Zalo
])
def test_ungrounded_ai_draft_falls_back_to_template(subject, text, problem):
    out = messages.write(req(), FakeClaude({"subject": subject, "text": text}))
    assert out.source == "template"
    assert any(problem in n for n in out.notes)


def test_ai_unavailable_falls_back():
    out = messages.write(req(), FakeClaude(Unavailable("Đã chạm trần chi phí AI hôm nay (1 USD).")))
    assert out.source == "template" and "trần" in out.notes[0]


def test_rejects_bad_input(client):
    assert client.post("/v1/change/message", json={**SWAP, "channel": "fax"}).status_code == 422
    assert client.post("/v1/change/message", json={**SWAP, "version": "mới"}).status_code == 422
    assert client.post("/v1/change/message", json={**SWAP, "changes": []}).status_code == 422


# ---------------------------------------------------------------- hỏi đáp

def test_ask_without_ai_looks_up_course(client):
    r = client.post("/v1/curriculum/ask", json={"question": "it013iu học kỳ mấy?", "program": "CS"}).json()
    assert r["source"] == "template" and r["found"] is True and r["courses"] == ["IT013IU"]
    assert "kỳ 4" in r["answer"] and "IT069IU" in r["answer"]      # IT069IU học trước IT013IU
    assert r["sources"][0]["program"] == "CS"


def test_ask_without_code_explains_limit(client):
    r = client.post("/v1/curriculum/ask", json={"question": "Học phí bao nhiêu?"}).json()
    assert r["found"] is False and "mã môn" in r["answer"] and len(r["sources"]) == 4


def test_ask_with_ai_uses_published_data(site):
    store = curriculum.Store(directory=site)
    fake = FakeClaude({"answer": "Ngành CS 2026.8: IT013IU ở kỳ 4, cần học IT069IU trước.", "courses": ["IT013IU", "IT069IU"],
                       "found": True})
    r = qa.ask(qa.AskRequest(question="IT013IU học khi nào?", program="CS"), store, fake)
    assert r.source == "ai" and r.courses == ["IT013IU", "IT069IU"]
    system, user, kw = fake.prompts[0]
    assert "Ngành CS" in system and "Ngành CE" not in system and "IT013IU" in system
    assert user == "<cau_hoi>IT013IU học khi nào?</cau_hoi>" and kw["effort"] == "medium"


def test_ask_rejects_hallucinated_course(site):
    store = curriculum.Store(directory=site)
    fake = FakeClaude({"answer": "Bạn học IT999IU trước.", "courses": [], "found": True})
    r = qa.ask(qa.AskRequest(question="IT013IU cần gì?", program="CS"), store, fake)
    assert r.source == "template" and "IT999IU" in r.notes[0]


def test_context_is_stable_for_caching(site):
    data = curriculum.Store(directory=site).load()
    assert curriculum.context(data, ["cs", "ds"]) == curriculum.context(data, ["cs", "ds"])


def test_ask_503_when_no_data(client, tmp_path):
    app.state.store = curriculum.Store(directory=tmp_path)
    assert client.post("/v1/curriculum/ask", json={"question": "IT013IU?"}).status_code == 503


# ---------------------------------------------------------------- trần chi phí

def test_budget_cap_blocks_calls():
    c = Claude(provider="anthropic", max_usd_per_day=0.01, client=object())
    c.spent = 0.02
    with pytest.raises(Unavailable, match="trần"):
        c.structured("s", "u", messages.Draft)


def test_off_by_default_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    assert Claude().version == "template"


def test_ask_may_repeat_unknown_code_from_question(site):
    store = curriculum.Store(directory=site)
    fake = FakeClaude({"answer": "Không có môn IT999IU trong chương trình CS 2026.8.", "courses": ["IT999IU"], "found": False})
    r = qa.ask(qa.AskRequest(question="IT999IU học kỳ mấy?", program="CS"), store, fake)
    assert r.source == "ai" and r.found is False and r.courses == []
