"""Trang HTML cho người nhận: tự đăng ký, xác nhận, tự quản lý. Hàm thuần (không đụng DB) để test dễ.

Mọi giá trị người dùng nhập đều qua escape() trước khi đưa vào HTML.
"""
import re
from html import escape

COURSE = re.compile(r"^[A-Z]{2,4}\d{3}[A-Z]{0,2}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
KINDS = {"student": "Sinh viên", "teacher": "Giảng viên", "follower": "Theo dõi (trưởng khoa, phòng đào tạo, phụ huynh...)"}
MODES = {"affected": "Chỉ khi thay đổi liên quan tới môn của tôi", "all": "Mọi lần phát hành của các ngành tôi chọn"}
FREQS = {"now": "Nhận ngay mỗi lần phát hành", "weekly": "Gộp thành một bản tin mỗi tuần"}
CHANNEL_LABELS = {"email": "Email", "telegram": "Telegram (tin riêng)", "zalo": "Zalo (qua OA của khoa)",
                  "messenger": "Messenger (qua trang Facebook của khoa)"}

PAGE = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:600px;margin:40px auto;padding:0 16px;color:#1d2433}}
label{{display:block;margin:8px 0}}fieldset{{border:1px solid #d6dae3;border-radius:8px;margin:14px 0;padding:8px 14px}}
legend{{font-weight:600}}input[type=email],input[type=text],select{{width:100%;padding:7px;box-sizing:border-box}}
button{{padding:8px 16px}}.muted{{color:#5d6678}}.err{{color:#a1222b;font-weight:600}}.ok{{color:#1d6b35}}</style></head>
<body><h1>{title}</h1>{body}</body></html>"""


class Invalid(ValueError):
    pass


def page(title, body):
    return PAGE.format(title=escape(title), body=body)


def _checks(name, options, chosen):
    return "".join(f"<label><input type=checkbox name={name} value=\"{escape(k)}\"{' checked' if k in chosen else ''}> "
                   f"{escape(v)}</label>" for k, v in options.items())


def _radios(name, options, chosen):
    return "".join(f"<label><input type=radio name={name} value=\"{escape(k)}\"{' checked' if k == chosen else ''}> "
                   f"{escape(v)}</label>" for k, v in options.items())


def topic_fields(programs, v):
    """Các ô chung cho trang đăng ký và trang tự quản lý: ngành, môn, chủ đề, tần suất."""
    progs = {p: p.upper() for p in programs}
    return (f"<fieldset><legend>Theo dõi ngành</legend>{_checks('programs', progs, v.get('programs', []))}</fieldset>"
            f"<label>Mã môn trong kế hoạch học (sinh viên) hoặc môn muốn theo dõi, cách nhau dấu phẩy"
            f"<input type=text name=courses value=\"{escape(', '.join(v.get('courses', [])))}\" "
            f"placeholder=\"IT013IU, IT089IU\"></label>"
            f"<fieldset><legend>Nhận khi nào</legend>{_radios('mode', MODES, v.get('mode', 'affected'))}</fieldset>"
            f"<fieldset><legend>Tần suất</legend>{_radios('frequency', FREQS, v.get('frequency', 'now'))}</fieldset>")


def subscribe_form(programs, values=None, error=""):
    v = values or {}
    err = f"<p class=err>{escape(error)}</p>" if error else ""
    progs = "".join(f"<option value=\"{escape(p)}\"{' selected' if v.get('program') == p else ''}>{escape(p.upper())}</option>"
                    for p in programs)
    body = (f"<p>Nhận thông báo khi chương trình đào tạo thay đổi. Sau khi gửi, bạn sẽ nhận một email để xác nhận; "
            f"chưa xác nhận thì chưa nhận tin nào.</p>{err}"
            f"<form method=post action=subscribe>"
            f"<label>Email<input type=email name=email required value=\"{escape(v.get('email', ''))}\"></label>"
            f"<label>Tên hiển thị<input type=text name=name maxlength=80 value=\"{escape(v.get('name', ''))}\"></label>"
            f"<fieldset><legend>Bạn là</legend>{_radios('kind', KINDS, v.get('kind', 'student'))}"
            f"<label>Ngành đang học (sinh viên)<select name=program><option value=\"\">(không)</option>{progs}</select></label>"
            f"</fieldset>{topic_fields(programs, v)}<button>Đăng ký</button></form>"
            f"<p class=muted>Muốn nhận qua Zalo, Messenger hay Telegram: sau khi xác nhận email, mở trang quản lý trong thư.</p>")
    return page("Đăng ký nhận thông báo chương trình đào tạo", body)


def parse_courses(text):
    codes = [c.strip().upper() for c in re.split(r"[,\s;]+", text or "") if c.strip()]
    bad = [c for c in codes if not COURSE.match(c)]
    if bad:
        raise Invalid(f"Mã môn không hợp lệ: {', '.join(bad[:5])} (ví dụ đúng: IT013IU)")
    return sorted(set(codes))[:60]


def parse_topics(form, programs, kind, program=None):
    """form: dict tên → list giá trị (như parse_qs). Trả programs, courses, mode, frequency đã kiểm tra."""
    chosen = [p for p in form.get("programs", []) if p in programs]
    courses = parse_courses((form.get("courses") or [""])[0])
    mode = (form.get("mode") or ["affected"])[0]
    freq = (form.get("frequency") or ["now"])[0]
    if mode not in MODES or freq not in FREQS:
        raise Invalid("Lựa chọn không hợp lệ")
    if mode == "affected" and not courses:
        raise Invalid("Chọn \"chỉ khi liên quan tới môn của tôi\" thì cần nhập ít nhất một mã môn, "
                      "hoặc chọn nhận mọi lần phát hành.")
    if mode == "all" and not chosen and not (kind == "student" and program):
        raise Invalid("Chọn ít nhất một ngành để theo dõi.")
    return {"programs": chosen, "courses": courses, "mode": mode, "frequency": freq}


def parse_signup(form, programs, domains):
    """Kiểm tra form đăng ký. Trả dict giá trị, hoặc ném Invalid (câu báo lỗi tiếng Việt)."""
    email = (form.get("email") or [""])[0].strip().lower()
    if not EMAIL.match(email) or len(email) > 200:
        raise Invalid("Email không hợp lệ.")
    if domains and email.rsplit("@", 1)[1] not in domains:
        raise Invalid(f"Chỉ nhận email thuộc: {', '.join(sorted(domains))}.")
    kind = (form.get("kind") or ["student"])[0]
    if kind not in KINDS:
        raise Invalid("Hãy chọn bạn là sinh viên, giảng viên hay người theo dõi.")
    program = (form.get("program") or [""])[0].lower() or None
    if kind == "student" and program not in programs:
        raise Invalid("Sinh viên cần chọn ngành đang học.")
    if kind != "student":
        program = None
    name = re.sub(r"\s+", " ", (form.get("name") or [""])[0]).strip()[:80] or email.split("@")[0]
    return {"email": email, "name": name, "kind": kind, "program": program, **parse_topics(form, programs, kind, program)}


def done_page():
    return page("Kiểm tra hộp thư", "<p>Nếu email hợp lệ, bạn sẽ nhận được thư trong vài phút. Bấm link trong thư để xác "
                "nhận (hoặc để mở trang quản lý nếu bạn đã đăng ký trước đó).</p>"
                "<p class=muted>Không thấy thư? Xem thư mục Spam, hoặc đăng ký lại sau 10 phút.</p>")


def confirm_page(row, done=False):
    if done:
        return page("Đã xác nhận", f"<p class=ok>Cảm ơn {escape(row['name'])}, bạn sẽ nhận thông báo theo lựa chọn đã đăng ký.</p>"
                    f"<p><a href=\"preferences?token={escape(row['token'])}\">Chọn thêm kênh hoặc đổi chủ đề</a></p>")
    # Không xác nhận bằng GET: trình quét link của hộp thư (Outlook, antivirus) mở mọi link trong thư,
    # nên GET tự xác nhận thì ai cũng bị "xác nhận" dù không bấm. Người thật bấm nút để gửi POST.
    return page("Xác nhận đăng ký", f"<p>Xác nhận nhận thông báo cho {escape(row['email'] or row['name'])}?</p>"
                f"<form method=post action=confirm><input type=hidden name=token value=\"{escape(row['token'])}\">"
                f"<button>Xác nhận</button></form>")


def preferences_form(row, programs, channels, note=""):
    """channels: các kênh cá nhân người này có địa chỉ VÀ khoa đã kết nối."""
    checks = []
    for ch in channels:
        label = CHANNEL_LABELS[ch] + (f" ({row['email_masked']})" if ch == "email" else "")
        checked = " checked" if ch in row["channels"] else ""
        checks.append(f"<label><input type=checkbox name={ch}{checked}> {escape(label)}</label>")
    active = " checked" if row["active"] else ""
    v = {"programs": list(row.get("programs") or []), "courses": list(row.get("courses") or []),
         "mode": row.get("mode", "affected"), "frequency": row.get("frequency", "now")}
    body = (f"<p>Xin chào {escape(row['name'])}. Chọn nhận gì, qua kênh nào, khi nào.</p>{note}"
            f"<form method=post action=preferences><input type=hidden name=token value=\"{escape(row['token'])}\">"
            f"<input type=hidden name=v value=2>"
            f"<label><input type=checkbox name=active{active}> Nhận thông báo</label>"
            f"<fieldset><legend>Kênh</legend>{''.join(checks) or '<p class=muted>Chưa có kênh nào.</p>'}</fieldset>"
            f"{topic_fields(programs, v)}<button>Lưu</button></form>")
    return page("Nhận thông báo chương trình đào tạo", body)
