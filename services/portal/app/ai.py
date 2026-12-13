"""Gọi dịch vụ AI (services/ai). Không có AI_URL hoặc dịch vụ lỗi thì cổng web vẫn chạy, chỉ thiếu phần AI."""
import httpx

from . import httpclient

CHANNELS = {"zalo": "Zalo", "messenger": "Messenger", "discord": "Discord", "telegram": "Telegram",
            "email": "Email", "teams": "Teams"}


class AIError(Exception):
    pass


def client(cfg):
    return httpclient.make_client(cfg.ai_url, 60)


def _post(http, path, payload):
    if http is None:
        raise AIError("Chưa bật dịch vụ AI (AI_URL).")
    try:
        r = httpclient.request(http, "POST", path, json=payload)
    except httpx.HTTPError as e:
        raise AIError(f"Không gọi được dịch vụ AI: {httpclient.explain(e, http)}.") from e
    if r.status_code != 200:
        raise AIError(f"Dịch vụ AI trả lỗi {r.status_code}.")
    return r.json()


def recipients(pv):
    """Ba người nhận mẫu: một sinh viên, một giảng viên, trưởng khoa."""
    imp = pv["impact"]
    affected = list(imp["affected_courses"])
    students = imp["students"]
    out = []
    if students["direct"]:
        out.append(("Sinh viên bị ảnh hưởng trực tiếp", "student", "direct", affected[:3]))
    elif students["indirect"]:
        out.append(("Sinh viên bị ảnh hưởng gián tiếp", "student", "indirect", affected[:3]))
    else:
        out.append(("Sinh viên theo dõi ngành", "student", "none", []))
    if pv["teachers"]:
        t = pv["teachers"][0]
        out.append((f"Giảng viên dạy {', '.join(t['courses'])}", "teacher", "direct", t["courses"]))
    out.append(("Trưởng khoa / người đăng ký theo dõi", "dean", "none", []))
    return out


def samples(http, program, program_name, version, from_version, pv, channel, link=None):
    changes = [line for line in pv["lines"] if not line.startswith("Phát hành ")] or pv["lines"]
    base = {
        "program": program, "program_name": program_name, "version": version, "from_version": from_version,
        "changes": changes[:30], "downstream": [d["course"] for d in pv["impact"]["downstream_courses"]][:50],
        "risk": pv["impact"]["risk"], "channel": channel, "link": link,
    }
    out = []
    for label, audience, relation, courses in recipients(pv):
        msg = _post(http, "/v1/change/message",
                    {**base, "audience": audience, "relation": relation, "recipient_courses": courses})
        out.append({"label": label, **msg})
    return out


def ask(http, question, program=None):
    return _post(http, "/v1/curriculum/ask", {"question": question, "program": program})
