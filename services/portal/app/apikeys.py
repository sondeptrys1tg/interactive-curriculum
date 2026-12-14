"""Khóa riêng cho từng bên tích hợp Release API (ADR 0020).

Mỗi bên (web của nhóm, cổng thông tin trường, một khoa tự làm web...) có một khóa riêng, chỉ dùng được với các khoa
ghi trên khóa. Bên đó vẫn gửi X-User-Email của người đang thao tác, nhưng quyền thật là phần GIAO giữa vai trò của
người đó và phạm vi khoa của khóa: lộ khóa của bên A không đụng được tới khoa ngoài phạm vi của A.

    icp_<id>.<bí mật>       id 8 ký tự hex (công khai, để tra và ghi nhật ký); bí mật 43 ký tự, chỉ hiện MỘT lần khi tạo

Cổng chỉ lưu sha256 của bí mật (bí mật ngẫu nhiên 256 bit nên không cần hàm băm chậm như mật khẩu người dùng).
Xoay khóa: tạo khóa mới cho cùng bên, bên đó đổi sang khóa mới, rồi thu hồi khóa cũ. Hai khóa cùng chạy trong lúc đổi.

Dòng lệnh (trong container: docker compose exec portal python -m app.apikeys ...):

    python -m app.apikeys create --name web-nhom --faculty cse [--faculty khac] [--rate 120]
    python -m app.apikeys list
    python -m app.apikeys revoke <id>
"""
import argparse
import hashlib
import hmac
import re
import secrets
import time
from collections import deque
from threading import Lock

from sqlalchemy import select

from . import db

PREFIX = "icp_"
KEY_RE = re.compile(r"^icp_([0-9a-f]{8})\.([A-Za-z0-9_-]{20,100})$")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
DEFAULT_RATE = 120          # lời gọi mỗi phút cho mỗi khóa; xem trước được gọi mỗi lần thả một môn nên không để quá thấp


class KeyInputError(ValueError):
    """Dữ liệu tạo khóa không hợp lệ (tên, khoa, giới hạn)."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def create(conn, name, faculties, rate=DEFAULT_RATE, actor="cli"):
    """Tạo khóa, trả (id, khóa đầy đủ). Khóa đầy đủ không lưu ở đâu cả: mất thì tạo khóa mới."""
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise KeyInputError("Tên bên tích hợp: 2-40 ký tự a-z, 0-9, dấu gạch ngang, ví dụ web-nhom.")
    facs = sorted({f.strip().lower() for f in faculties if f and f.strip()})
    if not facs:
        raise KeyInputError("Chọn ít nhất một khoa cho khóa (khóa không có phạm vi thì không cấp).")
    known = set(conn.execute(select(db.faculties.c.slug)).scalars())
    unknown = [f for f in facs if f not in known]
    if unknown:
        raise KeyInputError(f"Khoa không có trên cổng: {', '.join(unknown)}.")
    if not (1 <= int(rate) <= 6000):
        raise KeyInputError("Giới hạn phải từ 1 đến 6000 lời gọi mỗi phút.")
    kid = secrets.token_hex(4)
    while conn.execute(select(db.api_clients.c.id).where(db.api_clients.c.id == kid)).first():
        kid = secrets.token_hex(4)
    secret = secrets.token_urlsafe(32)
    conn.execute(db.api_clients.insert().values(
        id=kid, name=name, faculties=facs, secret_hash=_hash(secret), rate_per_min=int(rate), status="active",
        created_by=actor, created_at=db.now()))
    db.log(conn, actor, "api-key-create", f"khóa {kid} cho {name}, khoa {', '.join(facs)}, {int(rate)} lời gọi/phút")
    return kid, f"{PREFIX}{kid}.{secret}"


def revoke(conn, kid, actor="cli"):
    row = conn.execute(select(db.api_clients).where(db.api_clients.c.id == kid)).mappings().first()
    if not row or row["status"] != "active":
        return False
    conn.execute(db.api_clients.update().where(db.api_clients.c.id == kid).values(status="revoked", revoked_at=db.now()))
    db.log(conn, actor, "api-key-revoke", f"khóa {kid} của {row['name']}")
    return True


def listing(conn):
    return [dict(r) for r in conn.execute(select(db.api_clients).order_by(db.api_clients.c.status,
                                                                           db.api_clients.c.created_at.desc())).mappings()]


def any_key(conn):
    """Đã từng cấp khóa nào chưa (kể cả đã thu hồi): chưa thì /v1 coi như chưa bật (503), rồi thì khóa sai là 401."""
    return conn.execute(select(db.api_clients.c.id).limit(1)).first() is not None


def authenticate(conn, token):
    """Khóa đúng và còn hiệu lực thì trả dòng của bên đó, không thì None. Không nói khóa sai ở phần nào."""
    m = KEY_RE.match(token or "")
    if not m:
        return None
    row = conn.execute(select(db.api_clients).where(db.api_clients.c.id == m[1])).mappings().first()
    # Vẫn so khi không có dòng nào, để thời gian trả lời không lộ id nào tồn tại
    stored = row["secret_hash"] if row else "0" * 64
    if not hmac.compare_digest(_hash(m[2]), stored) or not row or row["status"] != "active":
        return None
    conn.execute(db.api_clients.update().where(db.api_clients.c.id == row["id"]).values(last_used_at=db.now()))
    return dict(row)


class RateLimiter:
    """Cửa sổ trượt 60 giây cho mỗi khóa, giữ trong bộ nhớ của tiến trình cổng web.

    Đủ cho một tiến trình (cách chạy hiện tại). Chạy nhiều bản cổng web sau load balancer thì chuyển sang Redis,
    như token bucket của Delivery Service (ADR 0017)."""

    def __init__(self, window=60.0, clock=time.monotonic):
        self.window, self.clock, self.lock, self.calls = window, clock, Lock(), {}

    def allow(self, key, limit):
        """(True, 0) nếu được gọi; (False, số giây nên chờ) nếu đã đủ `limit` lời gọi trong cửa sổ."""
        now = self.clock()
        with self.lock:
            q = self.calls.setdefault(key, deque())
            while q and q[0] <= now - self.window:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(q[0] + self.window - now) + 1)
            q.append(now)
            return True, 0


def main():
    from .config import Config

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="tạo khóa cho một bên tích hợp")
    c.add_argument("--name", required=True)
    c.add_argument("--faculty", action="append", required=True, help="mã khoa trong phạm vi khóa, lặp lại nếu nhiều")
    c.add_argument("--rate", type=int, default=DEFAULT_RATE, help="lời gọi mỗi phút")
    sub.add_parser("list", help="liệt kê các khóa (không hiện bí mật)")
    r = sub.add_parser("revoke", help="thu hồi một khóa")
    r.add_argument("id")
    args = ap.parse_args()
    engine = db.make_engine(Config().database_url)
    with engine.begin() as conn:
        if args.cmd == "create":
            try:
                kid, key = create(conn, args.name, args.faculty, args.rate)
            except KeyInputError as e:
                raise SystemExit(str(e)) from e
            print(f"Đã tạo khóa {kid} cho {args.name}. Khóa chỉ hiện một lần, gửi riêng cho bên đó:\n{key}")
        elif args.cmd == "list":
            for k in listing(conn):
                used = k["last_used_at"].strftime("%d/%m %H:%M") if k["last_used_at"] else "chưa dùng"
                print(f"{k['id']}  {k['status']:8} {k['name']:20} khoa {','.join(k['faculties'])}  "
                      f"{k['rate_per_min']}/phút  lần cuối: {used}")
        elif not revoke(conn, args.id):
            raise SystemExit(f"Không có khóa {args.id} đang hoạt động.")
        else:
            print(f"Đã thu hồi khóa {args.id}.")


if __name__ == "__main__":
    main()
