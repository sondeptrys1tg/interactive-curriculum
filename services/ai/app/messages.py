"""Viết thông báo thay đổi chương trình cho từng người nhận và từng kênh.

Luôn có câu mẫu (không cần AI). Khi AI bật, Claude viết lại cho dễ hiểu và hợp kênh; bản của AI chỉ được dùng
khi qua được bộ kiểm (`check`): không nhắc mã môn, phiên bản hay đường link nào ngoài dữ liệu đầu vào,
không quá dài cho kênh, có nhắc phiên bản mới. Không qua thì gửi câu mẫu, kèm lý do trong `notes`.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

from .curriculum import CODE
from .llm import Unavailable

Audience = Literal["student", "teacher", "dean", "public"]
Channel = Literal["email", "zalo", "messenger", "discord", "telegram", "teams"]
Relation = Literal["direct", "indirect", "none"]

# Độ dài tối đa (ký tự) và có dùng Markdown được không
CHANNELS = {
    "email": (1500, False), "teams": (1200, True), "discord": (1800, True),
    "telegram": (1200, False), "zalo": (900, False), "messenger": (900, False),
}
URL = re.compile(r"https?://[^\s)>\]]+")
VERSION = re.compile(r"\b20\d\d\.\d+\b")


class ChangeMessageRequest(BaseModel):
    program: str = Field(max_length=10)
    program_name: str = Field(default="", max_length=120)
    version: str = Field(pattern=r"^\d{4}\.\d+$")
    from_version: str | None = Field(default=None, pattern=r"^\d{4}\.\d+$")
    changes: list[str] = Field(min_length=1, max_length=30)
    downstream: list[str] = Field(default=[], max_length=50)
    risk: str | None = Field(default=None, max_length=20)
    audience: Audience
    relation: Relation = "none"
    recipient_courses: list[str] = Field(default=[], max_length=30)
    channel: Channel
    link: str | None = Field(default=None, max_length=300)


class ChangeMessage(BaseModel):
    subject: str
    text: str
    source: Literal["ai", "template"]
    model_version: str
    notes: list[str] = []


class Draft(BaseModel):
    subject: str
    text: str


def _allowed(req):
    blob = " ".join([*req.changes, *req.downstream, *req.recipient_courses])
    return set(CODE.findall(blob)) | set(req.recipient_courses)


def check(req, subject, text):
    """Danh sách lỗi của một bản nháp; rỗng là dùng được."""
    limit, _ = CHANNELS[req.channel]
    full = f"{subject}\n{text}"
    problems = []
    unknown = set(CODE.findall(full)) - _allowed(req)
    if unknown:
        problems.append(f"nhắc mã môn không có trong thay đổi: {', '.join(sorted(unknown))}")
    versions = set(VERSION.findall(full)) - {req.version, req.from_version}
    if versions:
        problems.append(f"nhắc phiên bản lạ: {', '.join(sorted(versions))}")
    urls = {u.rstrip(".,;") for u in URL.findall(full)} - ({req.link} if req.link else set())
    if urls:
        problems.append(f"có đường link không được cung cấp: {', '.join(sorted(urls))}")
    if req.version not in full:
        problems.append("không nhắc phiên bản mới")
    if len(text) > limit:
        problems.append(f"dài {len(text)} ký tự, kênh {req.channel} tối đa {limit}")
    if not text.strip() or not subject.strip():
        problems.append("rỗng")
    return problems


def template(req):
    prog = f"{req.program.upper()} {req.version}"
    subject = f"[{prog}] Chương trình đào tạo có thay đổi"
    who = {
        "student": {"direct": "Thay đổi này ảnh hưởng trực tiếp tới kế hoạch học của bạn.",
                    "indirect": "Thay đổi này có thể ảnh hưởng tới các môn học sau trong kế hoạch của bạn.",
                    "none": ""},
        "teacher": {"direct": "Có thay đổi liên quan tới môn thầy/cô phụ trách.",
                    "indirect": "Có thay đổi ở môn liên quan tới môn thầy/cô phụ trách.", "none": ""},
        "dean": {"direct": "", "indirect": "", "none": ""},
        "public": {"direct": "", "indirect": "", "none": ""},
    }[req.audience][req.relation]
    name = f" ({req.program_name})" if req.program_name else ""
    before = f" (trước là {req.from_version})" if req.from_version else ""
    lines = [f"Ngành {req.program.upper()}{name} phát hành phiên bản {req.version}{before}."]
    if who:
        lines.append(who)
    if req.recipient_courses:
        lines.append(f"Môn liên quan tới bạn: {', '.join(req.recipient_courses)}.")
    lines.append("Thay đổi:")
    lines += [f"- {c}" for c in req.changes[:8]]
    if len(req.changes) > 8:
        lines.append(f"- và {len(req.changes) - 8} thay đổi khác")
    if req.downstream and req.audience in ("teacher", "dean"):
        lines.append(f"Môn bị kéo theo: {', '.join(req.downstream[:10])}.")
    if req.risk and req.audience == "dean":
        lines.append(f"Mức rủi ro đánh giá tự động: {req.risk}.")
    if req.link:
        lines.append(f"Chi tiết: {req.link}")
    limit, _ = CHANNELS[req.channel]
    text = "\n".join(lines)
    if len(text) > limit:
        text = text[: limit - 1].rsplit("\n", 1)[0] + "\n…"
    return subject, text


SYSTEM = """Bạn viết thông báo ngắn bằng tiếng Việt cho trường đại học khi chương trình đào tạo của một ngành được phát hành phiên bản mới.

Quy tắc:
- Chỉ dùng thông tin trong dữ liệu được đưa. Không thêm mã môn, phiên bản, ngày, đường link hay lời khuyên học vụ nào khác.
- Nói rõ phiên bản mới, thay đổi chính, và việc người nhận nên làm (ví dụ xem lại kế hoạch học, xem chi tiết ở link nếu có).
- Giọng theo người nhận: sinh viên thân thiện, xưng "bạn"; giảng viên và trưởng khoa lịch sự, xưng "thầy/cô".
- Theo kênh: email có lời chào và kết thư ngắn; Zalo, Messenger, Telegram là tin nhắn ngắn vài câu, không Markdown;
  Discord và Teams được dùng Markdown nhẹ (in đậm, gạch đầu dòng).
- Giữ nguyên mã môn (ví dụ IT013IU) để người nhận tra cứu.
- `subject` là tiêu đề ngắn (dùng cho email, hoặc dòng đầu của tin nhắn)."""


def _prompt(req):
    limit, md = CHANNELS[req.channel]
    rel = {"direct": "bị ảnh hưởng trực tiếp", "indirect": "bị ảnh hưởng gián tiếp (môn học sau)", "none": "theo dõi chung"}
    aud = {"student": "sinh viên", "teacher": "giảng viên", "dean": "trưởng khoa / người theo dõi", "public": "công khai"}
    parts = [
        f"Ngành: {req.program.upper()} {req.program_name}".strip(),
        f"Phiên bản mới: {req.version}" + (f" (trước: {req.from_version})" if req.from_version else ""),
        f"Người nhận: {aud[req.audience]}, {rel[req.relation]}",
        f"Kênh: {req.channel}, tối đa {limit} ký tự, {'được' if md else 'không'} dùng Markdown",
        "Thay đổi:", *[f"- {c}" for c in req.changes],
    ]
    if req.recipient_courses:
        parts.append(f"Môn của người nhận bị ảnh hưởng: {', '.join(req.recipient_courses)}")
    if req.downstream:
        parts.append(f"Môn bị kéo theo: {', '.join(req.downstream)}")
    if req.risk:
        parts.append(f"Mức rủi ro: {req.risk}")
    parts.append(f"Link chi tiết: {req.link}" if req.link else "Không có link.")
    return "<du_lieu>\n" + "\n".join(parts) + "\n</du_lieu>"


def write(req, claude):
    subject, text = template(req)
    if not claude.enabled:
        return ChangeMessage(subject=subject, text=text, source="template", model_version=claude.version)
    try:
        draft = claude.structured(SYSTEM, _prompt(req), Draft, effort="low", max_tokens=3000)
    except Unavailable as e:
        return ChangeMessage(subject=subject, text=text, source="template", model_version=claude.version, notes=[str(e)])
    problems = check(req, draft.subject, draft.text)
    if problems:
        return ChangeMessage(subject=subject, text=text, source="template", model_version=claude.version,
                             notes=[f"Bản AI bị loại: {p}" for p in problems])
    return ChangeMessage(subject=draft.subject.strip(), text=draft.text.strip(), source="ai", model_version=claude.version)
