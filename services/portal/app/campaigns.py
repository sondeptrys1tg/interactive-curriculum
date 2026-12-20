"""Chiến dịch nội dung trên cổng web (ADR 0023): khoa chia việc giới thiệu một phiên bản chương trình thành nhiều bài,
mỗi bài một giờ đăng, rồi Delivery Service tự đăng đúng giờ qua các kênh của khoa.

Cổng web chỉ lo phần người dùng: gợi ý bài từ dữ liệu chương trình, form sửa, kiểm tra quyền (người soạn tạo, người
duyệt khác người soạn duyệt). Lưu, lên lịch, đăng, đếm tin đều ở Delivery Service (services/delivery/app/campaign.py).

Gợi ý bài lấy từ buổi họp 14/12: tuần đầu nói về điểm nổi bật, tuần sau môn hot nhất ngành, rồi các môn nền tảng, cơ hội
việc làm, môn có giá trị trong thời AI. Phần nào hệ thống có dữ liệu thật (môn năm nhất, môn năm cuối, số tín chỉ) thì
điền sẵn; phần cần người của khoa viết thì để chỗ trống [Khoa điền: ...], và cổng web không cho tạo khi còn chỗ trống đó.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import curriculum as cur

FILL = "[Khoa điền:"
AUDIENCE = {"group": "Kênh chung của khoa (nhóm Telegram, Teams, Discord của ngành)",
            "followers": "Người đã đăng ký nhận mọi tin của ngành (email, Telegram, Zalo, Messenger)"}
STATUS = {"draft": "Chờ duyệt", "scheduled": "Đã lên lịch", "done": "Đã đăng xong", "cancelled": "Đã hủy"}
POST_STATUS = {"waiting": "Chờ tới giờ", "released": "Đã đăng", "cancelled": "Đã hủy"}
MAX_POSTS = 10


def _courses(board, terms):
    out = []
    for t in terms:
        for c in t["cards"]:
            if not c.get("slot") and c.get("counts", True):
                out.append(f"- {c['code']} {c['name']} ({c['credits']} TC)")
    return out


def topics(board):
    """Các bài gợi ý, theo thứ tự đăng. Mỗi bài: (tiêu đề, nội dung)."""
    p, name, version = board["program"].upper(), board["name"] or board["program"].upper(), board["version"]
    main = [t for t in board["terms"] if not t["summer"]]
    total = sum(t["credits"] for t in board["terms"])
    first = _courses(board, main[:2])
    last = _courses(board, main[-2:])
    return [
        (f"Ra mắt chương trình {p} {version}",
         (f"Chương trình {name} phiên bản {version} đã được công bố: {len(main)} học kỳ chính, {total} tín chỉ.\n"
          "Trong vài tuần tới, khoa sẽ giới thiệu lần lượt từng phần của chương trình.")),
        ("Năm nhất học gì?",
         "Hai học kỳ đầu của chương trình gồm:\n" + "\n".join(first[:12])
         + ("\n(và các môn khác)" if len(first) > 12 else "")),
        ("Môn được quan tâm nhất của ngành",
         f"{FILL} tên môn, vì sao sinh viên chọn nhiều, học xong làm được gì]"),
        ("Các môn chuyên sâu năm cuối",
         "Năm cuối, sinh viên học:\n" + "\n".join(last[:12]) + ("\n(và các môn khác)" if len(last) > 12 else "")),
        ("Cơ hội việc làm sau khi tốt nghiệp", f"{FILL} vị trí việc làm, doanh nghiệp đối tác, mức lương tham khảo]"),
        ("Môn học có giá trị trong thời AI", f"{FILL} các môn giúp sinh viên dùng và xây dựng AI, ví dụ đồ án]"),
    ]


def suggest(board, start, every_days, count):
    """Danh sách bài gợi ý: bài i đăng lúc start + i * every_days ngày."""
    count = max(1, min(count, MAX_POSTS))
    items = topics(board)
    out = []
    for i in range(count):
        title, body = items[i] if i < len(items) else (f"Bài {i + 1}", f"{FILL} nội dung bài {i + 1}]")
        out.append({"send_at": (start + timedelta(days=every_days * i)).strftime("%Y-%m-%dT%H:%M"),
                    "title": title, "body": body, "link": ""})
    return out


TZ = ZoneInfo("Asia/Ho_Chi_Minh")   # giờ trên form là giờ Việt Nam; Delivery Service hiểu giờ không múi theo DIGEST_TZ


def tomorrow_8am():
    return (datetime.now(TZ) + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0, tzinfo=None)


def vntime(value):
    """Giờ ISO từ Delivery Service → '05/01/2027 08:00' giờ Việt Nam (filter cho template)."""
    try:
        t = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    return (t.astimezone(TZ) if t.tzinfo else t).strftime("%d/%m/%Y %H:%M")


def parse_start(value, default):
    try:
        return datetime.fromisoformat(value) if value else default
    except ValueError:
        return default


def posts_from_form(form):
    """Form (send_at_1, title_1, body_1, link_1, ...) → các bài; bỏ bài trống tiêu đề và nội dung (người dùng xóa)."""
    posts, i = [], 1
    while f"title_{i}" in form or f"body_{i}" in form:
        title, body = (form.get(f"title_{i}") or "").strip(), (form.get(f"body_{i}") or "").strip()
        if title or body:
            posts.append({"send_at": (form.get(f"send_at_{i}") or "").strip(), "title": title,
                          "body": body.replace("\r\n", "\n"), "link": (form.get(f"link_{i}") or "").strip()})
        i += 1
    return posts


def unfilled(posts):
    """Số thứ tự các bài còn chỗ trống [Khoa điền: ...]."""
    return [i for i, p in enumerate(posts, 1) if FILL in p["title"] or FILL in p["body"]]


def board_for(data, slug):
    return cur.board(data, slug)
