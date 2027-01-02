"""Bảng dữ liệu của cổng web (SQLite khi thử, Postgres khi chạy thật).

Dữ liệu chương trình đào tạo KHÔNG nằm ở đây: nó vẫn là YAML trong Git. Cổng web chỉ giữ người dùng,
khoa (tenant), quyền, các yêu cầu thay đổi đang soạn/chờ duyệt và nhật ký thao tác.
"""
import json
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    inspect,
    select,
)

meta = MetaData()


def now():
    return datetime.now(UTC)


faculties = Table(
    "faculties", meta,
    Column("slug", String(40), primary_key=True),
    Column("name", String(200), nullable=False),
    Column("status", String(20), nullable=False, default="active"),   # pending: khoa tự đăng ký, chờ quản trị duyệt
    Column("contact", String(200)),                                   # người đăng ký không gian
    Column("note", Text, default=""),
    Column("created_at", DateTime(timezone=True), default=now),
)

# Mỗi ngành thuộc đúng một khoa: khoa khác không xem và không sửa được.
faculty_programs = Table(
    "faculty_programs", meta,
    Column("program", String(20), primary_key=True),
    Column("faculty", String(40), ForeignKey("faculties.slug"), nullable=False),
)

memberships = Table(
    "memberships", meta,
    Column("faculty", String(40), ForeignKey("faculties.slug"), primary_key=True),
    Column("email", String(200), primary_key=True),
    Column("role", String(20), nullable=False),          # editor: soạn thay đổi · approver: soạn và duyệt
)

login_tokens = Table(
    "login_tokens", meta,
    Column("token", String(64), primary_key=True),
    Column("email", String(200), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("used", Boolean, nullable=False, default=False),
)

# Một yêu cầu = các thao tác trên MỘT ngành, đi qua: draft → submitted → merged (hoặc rejected / closed).
requests = Table(
    "requests", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("faculty", String(40), ForeignKey("faculties.slug"), nullable=False),
    Column("program", String(20), nullable=False),
    Column("author", String(200), nullable=False),
    Column("ops", JSON, nullable=False, default=list),
    Column("release", JSON),                             # {"version": "2026.9"} khi yêu cầu kèm phát hành
    Column("reason", Text, default=""),
    Column("status", String(20), nullable=False, default="draft"),
    Column("ref", String(200)),                          # số PR (github) hoặc tên nhánh (local)
    Column("url", String(500)),
    Column("reviewer", String(200)),
    Column("review_note", Text, default=""),
    Column("first_submitted_at", DateTime(timezone=True)),   # lần gửi duyệt đầu; bị trả lại rồi gửi lại vẫn giữ
    Column("submitted_at", DateTime(timezone=True)),         # lần gửi duyệt gần nhất
    Column("approved_at", DateTime(timezone=True)),          # lúc người duyệt bấm Phát hành
    Column("created_at", DateTime(timezone=True), default=now),
    Column("updated_at", DateTime(timezone=True), default=now, onupdate=now),
    UniqueConstraint("id"),
)

# Khóa của từng bên tích hợp Release API (app/apikeys.py, ADR 0020). Chỉ lưu sha256 của bí mật.
api_clients = Table(
    "api_clients", meta,
    Column("id", String(16), primary_key=True),                # công khai, nằm trong khóa: icp_<id>.<bí mật>
    Column("name", String(80), nullable=False),                # tên bên tích hợp, ví dụ web-nhom
    Column("faculties", JSON, nullable=False, default=list),   # phạm vi: chỉ các khoa này
    Column("secret_hash", String(64), nullable=False),
    Column("rate_per_min", Integer, nullable=False, default=120),
    Column("status", String(20), nullable=False, default="active"),   # active · revoked
    Column("created_by", String(200)),
    Column("created_at", DateTime(timezone=True), default=now),
    Column("last_used_at", DateTime(timezone=True)),
    Column("revoked_at", DateTime(timezone=True)),
)

audit = Table(
    "audit", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("at", DateTime(timezone=True), default=now, nullable=False),
    Column("actor", String(200), nullable=False),
    Column("faculty", String(40)),
    Column("action", String(40), nullable=False),
    Column("detail", Text, default=""),
)


TIMES = ("first_submitted_at", "submitted_at", "approved_at")


def add_request_times(engine):
    """Cơ sở dữ liệu tạo trước 01/2027 chưa có cột thời điểm gửi/duyệt (create_all không thêm cột vào bảng có sẵn).
    Thêm cột, rồi điền cho yêu cầu cũ từ nhật ký: mỗi lần gửi và duyệt đều đã ghi "#<số> ..." vào audit."""
    have = {c["name"] for c in inspect(engine).get_columns("requests")}
    missing = [c for c in TIMES if c not in have]
    if not missing:
        return
    with engine.begin() as conn:
        for name in missing:
            kind = requests.c[name].type.compile(engine.dialect)
            conn.exec_driver_sql(f"ALTER TABLE requests ADD COLUMN {name} {kind}")
        times = {}
        for r in conn.execute(select(audit).where(audit.c.action.in_(("submit", "approve"))).order_by(audit.c.id)):
            number = r.detail.split(" ", 1)[0].removeprefix("#")
            if not number.isdigit():
                continue
            t = times.setdefault(int(number), {})
            if r.action == "submit":
                t.setdefault("first_submitted_at", r.at)
                t["submitted_at"] = r.at
            else:
                t["approved_at"] = r.at
        for rid, values in times.items():
            conn.execute(requests.update().where(requests.c.id == rid).values(**values, updated_at=requests.c.updated_at))


def submitted(req, at):
    """Các cột cần ghi khi gửi duyệt."""
    return {"status": "submitted", "first_submitted_at": req.get("first_submitted_at") or at, "submitted_at": at,
            "updated_at": at}


def make_engine(url):
    kwargs = {"json_serializer": lambda o: json.dumps(o, ensure_ascii=False)}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, future=True, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
    meta.create_all(engine)
    add_request_times(engine)
    return engine


def log(conn, actor, action, detail="", faculty=None):
    conn.execute(audit.insert().values(actor=actor, action=action, detail=detail, faculty=faculty, at=now()))
