"""Chuẩn bị cổng web cho stack chạy một lệnh (compose.yaml ở gốc repo). Chạy lại nhiều lần không sao.

    python -m app.seed --source /src --demo

--source  thư mục chứa curriculum/data (và subscribers.yaml): nếu PORTAL_REPO chưa phải repo git thì tạo repo git mới
          từ đó, nhánh main, một commit. Cổng web mở "PR" thành nhánh trong repo này (chế độ local), không đụng repo
          thật của bạn.
--demo    tạo khoa cse (4 ngành cs, ce, ne, ds) và các thành viên trong PORTAL_DEMO_MEMBERS ("email:vai trò" cách nhau
          bằng dấu phẩy, vai trò editor hoặc approver). Quản trị lấy từ PORTAL_ADMINS. Đăng nhập bằng link hiện ngay
          trên trang (PORTAL_DEV_LOGIN=1), không cần email.

Không ghi email nào vào code: stack thử đặt PORTAL_DEMO_MEMBERS trong compose.yaml bằng tên miền .test (không có
hộp thư thật); email thật đặt trong file .env (không đưa vào Git) hoặc biến môi trường.
"""
import argparse
import os
import shutil
import subprocess
from pathlib import Path

from sqlalchemy import select

from . import db
from .config import Config

DEMO_FACULTY = ("cse", "Trường Khoa học và Kỹ thuật Máy tính (CSE)")
DEMO_PROGRAMS = ("cs", "ce", "ne", "ds")
ROLES = ("editor", "approver")
BOT = ["-c", "user.name=Cổng web", "-c", "user.email=portal@localhost"]


def init_repo(repo: Path, source: Path):
    if (repo / ".git").exists():
        print(f"Repo dữ liệu đã có: {repo}")
        return
    data = source / "curriculum" / "data"
    if not data.is_dir():
        raise SystemExit(f"Không thấy {data}. Gắn thư mục curriculum của repo vào {source}/curriculum.")
    (repo / "curriculum").mkdir(parents=True, exist_ok=True)
    shutil.copytree(data, repo / "curriculum" / "data", dirs_exist_ok=True)
    subs = source / "curriculum" / "subscribers.yaml"
    if subs.exists():
        shutil.copy(subs, repo / "curriculum" / "subscribers.yaml")
    for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "Dữ liệu ban đầu cho stack thử"]):
        subprocess.run(["git", *BOT, *args], cwd=repo, check=True)
    print(f"Đã tạo repo dữ liệu {repo} từ {data}")


def demo_members(raw):
    """"a@x.test:editor, b@x.test:approver" -> [("a@x.test", "editor"), ("b@x.test", "approver")]."""
    out = []
    for item in raw.split(","):
        if not item.strip():
            continue
        email, _, role = item.strip().rpartition(":")
        email, role = email.strip().lower(), role.strip().lower()
        if "@" not in email or role not in ROLES:
            raise SystemExit(f"PORTAL_DEMO_MEMBERS sai ở '{item.strip()}': cần dạng email:editor hoặc email:approver")
        out.append((email, role))
    return out


def seed_demo(engine, members):
    slug, name = DEMO_FACULTY
    with engine.begin() as conn:
        if not conn.execute(select(db.faculties).where(db.faculties.c.slug == slug)).first():
            conn.execute(db.faculties.insert().values(slug=slug, name=name, status="active", created_at=db.now()))
        for prog in DEMO_PROGRAMS:
            if not conn.execute(select(db.faculty_programs).where(db.faculty_programs.c.program == prog)).first():
                conn.execute(db.faculty_programs.insert().values(program=prog, faculty=slug))
        for email, role in members:
            q = select(db.memberships).where((db.memberships.c.faculty == slug) & (db.memberships.c.email == email))
            if not conn.execute(q).first():
                conn.execute(db.memberships.insert().values(faculty=slug, email=email, role=role))
    who = ", ".join(f"{e} ({r})" for e, r in members) or "chưa có thành viên (đặt PORTAL_DEMO_MEMBERS)"
    print(f"Khoa {slug}: ngành {', '.join(DEMO_PROGRAMS)}; {who}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", type=Path, help="thư mục chứa curriculum/data để tạo repo dữ liệu nếu chưa có")
    ap.add_argument("--demo", action="store_true", help="tạo khoa cse và các thành viên trong PORTAL_DEMO_MEMBERS")
    args = ap.parse_args()
    cfg = Config()
    if args.source:
        init_repo(cfg.repo_path, args.source)
    engine = db.make_engine(cfg.database_url)
    if args.demo:
        seed_demo(engine, demo_members(os.environ.get("PORTAL_DEMO_MEMBERS", "")))


if __name__ == "__main__":
    main()
