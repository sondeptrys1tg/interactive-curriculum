"""Từ một sự kiện phát hành, tạo danh sách tin cần gửi (các dòng outbox).

Dùng lại đúng logic chọn người nhận của curriculum/tools/notify.py (personal_emails): sinh viên có môn bị đổi
hoặc bị kéo theo, giảng viên phụ trách môn bị đổi hoặc đổi đề cương. Chỉ khác: danh sách người nhận lấy từ
Postgres và tôn trọng lựa chọn kênh của từng người.
"""
import json
import os
import sys
from pathlib import Path

_here = Path(__file__).resolve().parent
for candidate in (os.environ.get("CURRICULUM_TOOLS"), _here.parent / "curriculum_tools",
                  _here.parent.parent.parent / "curriculum" / "tools"):   # trong image / chạy từ repo
    if candidate and (Path(candidate) / "notify.py").exists():
        sys.path.insert(0, str(candidate))
        break

from notify import personal_emails, summary_lines, teams_payload


def subscribers_view(rows):
    """Dòng Postgres → dạng subscribers.yaml mà notify.py hiểu."""
    out = {"students": [], "teachers": []}
    for r in rows:
        if r["kind"] == "student":
            out["students"].append({"id": r["id"], "name": r["name"], "email": r["email"],
                                    "program": r["program"] or "", "plan": list(r["courses"])})
        else:
            out["teachers"].append({"id": r["id"], "name": r["name"], "email": r["email"], "courses": list(r["courses"])})
    return out


def build(data, rows, cfg):
    """data: phần data của CloudEvent. Trả về list dict: recipient, kind, channel, address, subject, body."""
    program, version, tag = data["program"], data["version"], data["tag"]
    changes, report, links = data.get("changes"), data.get("report"), data.get("links") or {}
    by_id = {r["id"]: r for r in rows if r["active"]}

    title = f"Chương trình {program.upper()} {version} đã được công bố"
    lines = summary_lines(program, version, changes)
    link_lines = [f"{label}: {links[key]}" for key, label in (("article", "Bài viết"), ("pdf", "PDF diễn giải từng môn"),
                                                              ("site", "Trang chương trình")) if links.get(key)]
    text = "\n".join([title, *[f"- {l}" for l in lines], *link_lines])

    out = []
    if cfg.telegram_chat_id:
        out.append({"recipient": "broadcast", "kind": "kênh chung", "channel": "telegram",
                    "address": cfg.telegram_chat_id, "subject": title, "body": text})
    if cfg.teams_webhook:
        out.append({"recipient": "broadcast", "kind": "kênh chung", "channel": "teams", "address": "webhook",
                    "subject": title, "body": json.dumps(teams_payload(title, lines + link_lines, links.get("site", "")),
                                                         ensure_ascii=False)})

    for person, kind, mine in personal_emails(subscribers_view(by_id.values()), program, changes, report):
        row = by_id[person["id"]]
        teacher = kind == "giảng viên"
        greet = f"Kính gửi thầy/cô {person['name']}," if teacher else f"Chào {person['name']},"
        mine_text = ("Thay đổi liên quan tới " + ("các môn thầy/cô phụ trách" if teacher else "kế hoạch học của bạn")
                     + ":\n" + "\n".join(f"- {l}" for l in mine) + "\n\n") if mine else ""
        prefs = (f"\n--\nChọn kênh nhận tin: {cfg.public_url}/preferences?token={row['token']}\n"
                 f"Hủy nhận tin: {cfg.public_url}/unsubscribe?token={row['token']}\n")
        body = f"{greet}\n\n{mine_text}Toàn bộ thay đổi của phiên bản:\n{text}\n{prefs}"
        subject = (f"[{program.upper()} {version}] Thay đổi liên quan tới môn thầy/cô phụ trách" if teacher
                   else f"[{program.upper()} {version}] Thay đổi trong kế hoạch học của bạn" if mine else title)
        if "email" in row["channels"] and row["email"]:
            out.append({"recipient": row["id"], "kind": kind, "channel": "email", "address": row["email"],
                        "subject": subject, "body": body})
        if "telegram" in row["channels"] and row["telegram_chat_id"]:
            out.append({"recipient": row["id"], "kind": kind, "channel": "telegram", "address": row["telegram_chat_id"],
                        "subject": subject, "body": f"{subject}\n\n{body}"})
    for m in out:
        m["idem_key"] = f"{tag}|{m['channel']}|{m['recipient']}"
    return out
