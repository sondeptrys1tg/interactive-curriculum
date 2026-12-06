"""Từ một sự kiện phát hành, quyết định ai nhận gì, qua kênh nào, ngay hay gộp tuần.

Ai bị ảnh hưởng (sinh viên trực tiếp/gián tiếp, giảng viên) vẫn dùng đúng logic của curriculum/tools/notify.py
(personal_emails), để đường gửi dự phòng của publish và dịch vụ này luôn chọn giống nhau. Phần thêm ở đây là chủ đề:

    pick(người nhận, kết quả personal_emails, sự kiện) -> (quan hệ, các dòng liên quan) | None
        quan hệ: direct (môn của mình bị đổi), indirect (bị kéo theo), follow (chỉ theo dõi ngành)

    Loại        | mode = affected                         | mode = all
    sinh viên   | môn trong kế hoạch bị đổi / kéo theo     | + mọi phát hành của ngành mình và ngành trong programs
    giảng viên  | môn phụ trách bị đổi hoặc đổi đề cương   | + mọi phát hành của ngành trong programs
    theo dõi    | môn trong courses bị đổi                 | + mọi phát hành của ngành trong programs

Chỉ người active AND confirmed mới được xét. Người chọn frequency = weekly không có tin ngay: plan() trả một mục
bản tin gộp cho họ (app/digest.py gom vào thứ Hai).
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

from .accounts import global_account
from .channels import discord_webhook

# Mức ưu tiên trong hàng đợi (cột deliveries.priority, nhỏ đi trước). Thư xác nhận đăng ký cũng là 0 (main.py),
# bản tin tuần là 3 (digest.py).
PRIORITY_DIRECT, PRIORITY_NORMAL, PRIORITY_FOLLOW, PRIORITY_DIGEST = 0, 1, 2, 3

SHORT_LIMIT = 900          # Zalo, Messenger: đọc trên điện thoại, giống giới hạn của services/ai
KIND_LABEL = {"follow": "theo dõi"}


def priority(row, relation):
    """Sinh viên có môn trong kế hoạch bị đổi: 0. Chỉ theo dõi cả ngành: 2. Còn lại (gián tiếp, giảng viên, người
    theo dõi môn, kênh chung): 1."""
    if relation == "follow":
        return PRIORITY_FOLLOW
    if relation == "direct" and row["kind"] == "student":
        return PRIORITY_DIRECT
    return PRIORITY_NORMAL


def candidates(data):
    """(điều kiện SQL, tham số) chọn trước trong Postgres những người CÓ THỂ nhận tin của sự kiện, để không phải đọc
    cả 10.000 người lên Python. Là tập cha của những người pick() chọn (pick() vẫn quyết định cuối cùng):
      - sinh viên của ngành phát hành: kế hoạch có môn bị đổi/kéo theo, hoặc muốn nhận mọi lần, hoặc bản đầu tiên;
      - ai chọn "mọi lần phát hành" của ngành này;
      - giảng viên, người theo dõi có môn bị đổi, bị kéo theo, hoặc đổi đề cương."""
    changes, report = data.get("changes"), data.get("report") or {}
    touched = set((changes or {}).get("affected_courses", []))
    touched |= {d["course"] for d in report.get("downstream_courses", [])}
    touched |= {d["course"] for d in report.get("details_changes", [])}
    where = ("active AND confirmed AND ("
             "(kind = 'student' AND lower(program) = %(p)s AND (%(first)s OR mode = 'all' OR courses && %(touched)s::text[]))"
             " OR (mode = 'all' AND EXISTS (SELECT 1 FROM unnest(programs) AS x WHERE lower(x) = %(p)s))"
             " OR (kind <> 'student' AND NOT %(first)s AND courses && %(touched)s::text[]))")
    return where, {"p": data["program"].lower(), "first": changes is None, "touched": sorted(touched)}


def subscribers_view(rows):
    """Dòng Postgres → dạng subscribers.yaml mà notify.py hiểu. Người theo dõi có danh sách môn được đưa vào
    nhóm 'teachers' để notify.py xét môn của họ (cùng luật: môn bị đổi, bị kéo theo, hoặc đổi đề cương)."""
    out = {"students": [], "teachers": []}
    for r in rows:
        if r["kind"] == "student":
            out["students"].append({"id": r["id"], "name": r["name"], "email": r["email"],
                                    "program": r["program"] or "", "plan": list(r["courses"])})
        elif r["kind"] == "teacher" or r["courses"]:
            out["teachers"].append({"id": r["id"], "name": r["name"], "email": r["email"], "courses": list(r["courses"])})
    return out


def eligible(row):
    return row.get("active", True) and row.get("confirmed", True)


def pick(row, hits, data):
    """(quan hệ, các dòng thay đổi liên quan) hoặc None. hits: {id: (nhãn notify.py, các dòng)}."""
    if not eligible(row):
        return None
    hit = hits.get(row["id"])
    if hit:
        return ("indirect" if hit[0] == "sinh viên (gián tiếp)" else "direct"), hit[1]
    program = data["program"].lower()
    follows = {p.lower() for p in (row.get("programs") or [])}
    if row["kind"] == "student" and row.get("program"):
        follows.add(row["program"].lower())
    if row.get("mode", "affected") == "all" and program in follows:
        return "follow", []
    return None


def _label(row, hit_label, relation):
    if relation == "follow":
        return KIND_LABEL["follow"]
    if row["kind"] == "follower":
        return "theo dõi môn"
    return hit_label


def _short(subject, lines, link, manage):
    """Bản ngắn cho Zalo, Messenger: tiêu đề, tối đa 5 dòng, link chi tiết, link quản lý."""
    tail = "".join(f"\n{x}" for x in (f"Chi tiết: {link}" if link else "", f"Đổi cách nhận: {manage}") if x)
    body, used = subject, []
    for line in lines[:5]:
        candidate = body + f"\n- {line}"
        if len(candidate) + len(tail) + 20 > SHORT_LIMIT:
            break
        body, used = candidate, used + [line]
    if len(lines) > len(used):
        body += f"\n(và {len(lines) - len(used)} thay đổi khác)"
    return (body + tail)[:SHORT_LIMIT]


def _accounts(cfg, accounts):
    """accounts=None là cách gọi cũ (build() trong test cũ, đường dự phòng): tạo tin cho mọi kênh cá nhân người nhận
    đã chọn như trước, kênh chung theo biến môi trường; worker lo phần kênh chưa cấu hình."""
    if accounts is not None:
        return accounts
    legacy = {ch: global_account(cfg, ch) or {} for ch in ("email", "telegram", "zalo", "messenger")}
    legacy["telegram"] = {**legacy["telegram"], "chat_id": cfg.telegram_chat_id}
    legacy.update({ch: a for ch in ("teams", "discord") if (a := global_account(cfg, ch))})
    return legacy


def plan(data, rows, cfg, accounts=None):
    """data: phần data của CloudEvent; rows: người nhận; accounts: {kênh: cấu hình} của khoa phát hành
    (None = tài khoản chung từ biến môi trường). Trả về dict:
        messages: các tin gửi ngay (dict: recipient, kind, channel, address, subject, body, idem_key, unsubscribe_url)
        digest:   các mục bản tin gộp (dict: subscriber_id, relation, subject, lines)
        skipped:  {kênh: số tin không tạo vì khoa chưa kết nối kênh đó}"""
    accounts = _accounts(cfg, accounts)
    program, version, tag = data["program"], data["version"], data["tag"]
    changes, report, links = data.get("changes"), data.get("report"), data.get("links") or {}
    rows = [r for r in rows if eligible(r)]

    title = f"Chương trình {program.upper()} {version} đã được công bố"
    lines = summary_lines(program, version, changes)
    link_lines = [f"{label}: {links[key]}" for key, label in (("article", "Bài viết"), ("pdf", "PDF diễn giải từng môn"),
                                                              ("site", "Trang chương trình")) if links.get(key)]
    text = "\n".join([title, *[f"- {l}" for l in lines], *link_lines])
    link = links.get("article") or links.get("site") or ""

    out, digest, skipped = [], [], {}
    tg = accounts.get("telegram") or {}
    if tg.get("chat_id"):
        out.append({"recipient": "broadcast", "kind": "kênh chung", "channel": "telegram",
                    "address": str(tg["chat_id"]), "subject": title, "body": text, "priority": PRIORITY_NORMAL})
    if "teams" in accounts:
        out.append({"recipient": "broadcast", "kind": "kênh chung", "channel": "teams", "address": "webhook",
                    "subject": title, "body": json.dumps(teams_payload(title, lines + link_lines, links.get("site", "")),
                                                         ensure_ascii=False)})
    if "discord" in accounts and discord_webhook(accounts["discord"], program.lower()):
        out.append({"recipient": "broadcast", "kind": "kênh chung", "channel": "discord", "address": program.lower(),
                    "subject": title, "body": f"**{title}**\n" + "\n".join([*[f"- {l}" for l in lines], *link_lines])})

    hits = {p["id"]: (kind, mine) for p, kind, mine in personal_emails(subscribers_view(rows), program, changes, report)}
    for row in rows:
        picked = pick(row, hits, data)
        if picked is None:
            continue
        relation, mine = picked
        label = _label(row, hits.get(row["id"], ("",))[0], relation)
        teacher = label == "giảng viên"
        subject = (f"[{program.upper()} {version}] Thay đổi liên quan tới môn thầy/cô phụ trách" if teacher
                   else f"[{program.upper()} {version}] Thay đổi trong kế hoạch học của bạn" if mine and row["kind"] == "student"
                   else f"[{program.upper()} {version}] Thay đổi liên quan tới môn bạn theo dõi" if mine
                   else title)
        if row.get("frequency", "now") == "weekly":
            digest.append({"subscriber_id": row["id"], "relation": relation, "subject": subject,
                           "lines": mine or lines})
            continue
        manage = f"{cfg.public_url}/preferences?token={row['token']}"
        unsubscribe = f"{cfg.public_url}/unsubscribe?token={row['token']}"
        greet = f"Kính gửi thầy/cô {row['name']}," if teacher else f"Chào {row['name']},"
        mine_text = ("Thay đổi liên quan tới " + ("các môn thầy/cô phụ trách" if teacher else
                                                  "kế hoạch học của bạn" if row["kind"] == "student" else "các môn bạn theo dõi")
                     + ":\n" + "\n".join(f"- {l}" for l in mine) + "\n\n") if mine else ""
        prefs = f"\n--\nChọn kênh, chủ đề, tần suất nhận tin: {manage}\nHủy nhận tin: {unsubscribe}\n"
        body = f"{greet}\n\n{mine_text}Toàn bộ thay đổi của phiên bản:\n{text}\n{prefs}"
        short = _short(subject, mine or lines, link, manage)
        wanted = [
            ("email", row.get("email"), body, unsubscribe),
            ("telegram", row.get("telegram_chat_id"), f"{subject}\n\n{body}", None),
            ("zalo", row.get("zalo_user_id"), short, None),
            ("messenger", row.get("messenger_psid"), short, None),
        ]
        for channel, address, msg_body, unsub in wanted:
            if channel not in (row.get("channels") or []) or not address:
                continue
            if channel not in accounts:
                skipped[channel] = skipped.get(channel, 0) + 1
                continue
            out.append({"recipient": row["id"], "kind": label, "channel": channel, "address": str(address),
                        "subject": subject, "body": msg_body, "unsubscribe_url": unsub,
                        "priority": priority(row, relation)})
    for m in out:
        m["idem_key"] = f"{tag}|{m['channel']}|{m['recipient']}"
        m.setdefault("unsubscribe_url", None)
        m.setdefault("priority", PRIORITY_NORMAL)
    return {"messages": out, "digest": digest, "skipped": skipped}


def build(data, rows, cfg, accounts=None):
    """Chỉ các tin gửi ngay (giữ cho code và test cũ)."""
    return plan(data, rows, cfg, accounts)["messages"]
