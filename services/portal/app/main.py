"""Cổng web tiếng Việt để các khoa tự sửa và phát hành chương trình đào tạo, không cần biết Git hay GitHub.

Luồng: đăng nhập bằng email trường → kéo môn sang kỳ khác hoặc sửa đề cương → xem trước (lỗi, rủi ro,
ai sẽ nhận tin) → Gửi duyệt (cổng web mở PR, CI chạy) → người duyệt của khoa bấm Phát hành (merge,
auto-tag, publish, thông báo chạy như cũ). Quản trị nền tảng chỉ tạo khoa, cấp quyền và theo dõi.
"""
import hashlib
import secrets
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import and_, select
from starlette.middleware.sessions import SessionMiddleware

from . import ai, api, apikeys, campaigns, db, httpclient, mockchat, ratelimit, releases
from . import curriculum as cur
from . import delivery as dlv
from .config import Config
from .repo import RepoError, make_repo

HERE = Path(__file__).parent
STATUS = {"draft": "Đang soạn", "submitted": "Chờ duyệt", "merged": "Đã phát hành", "rejected": "Bị trả lại",
          "closed": "Đã hủy"}
ROLES = {"editor": "Soạn thảo", "approver": "Duyệt và phát hành"}


def create_app(cfg=None, repo=None, ai_http=None, delivery_http=None, mock_http=None):
    cfg = cfg or Config()
    ratelimit.check_config(cfg.ratelimit_mode)   # phần S: chọn counter mà chưa có code thì dừng ngay
    engine = db.make_engine(cfg.database_url)
    repo = repo or make_repo(cfg)
    app = FastAPI(title="Cổng chương trình đào tạo", docs_url=None, redoc_url=None)
    app.add_middleware(SessionMiddleware, secret_key=cfg.secret_key, session_cookie="portal",
                       same_site="lax", https_only=cfg.public_url.startswith("https"), max_age=8 * 3600)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    # Chỉ các trang /nhung/... được nhúng vào web khác, và chỉ vào các web trong PORTAL_EMBED_ORIGINS. Mọi trang còn
    # lại (duyệt, phát hành, quản trị) cấm nhúng hẳn: một web lạ không thể đặt cổng web vào iframe trong suốt rồi lừa
    # người duyệt bấm "Phát hành" (clickjacking).
    embed_ancestors = " ".join(["'self'", *cfg.embed_origins])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/nhung/"):
            resp.headers["Content-Security-Policy"] = f"frame-ancestors {embed_ancestors}"
        else:
            resp.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
            resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return resp
    tpl = Jinja2Templates(directory=HERE / "templates")
    ai_http = ai_http or ai.client(cfg)
    tpl.env.filters["vntime"] = campaigns.vntime
    tpl.env.filters["duration"] = releases.duration
    tpl.env.globals.update(STATUS=STATUS, ROLES=ROLES, FIELDS=cur.FIELDS, AI_ON=ai_http is not None, CHANNELS=ai.CHANNELS)
    app.state.cfg, app.state.engine, app.state.repo, app.state.ai = cfg, engine, repo, ai_http
    delivery_http = delivery_http or dlv.client(cfg)
    mock_http = mock_http or mockchat.client(cfg)
    tpl.env.globals.update(SUBSCRIBE_URL=f"{cfg.delivery_public_url}/subscribe" if cfg.delivery_public_url else "",
                           MOCK_ON=mock_http is not None, MOCK_LABELS=mockchat.LABELS)

    # ------------------------------------------------------------ tiện ích

    def conn_dep():
        with engine.begin() as conn:
            yield conn

    async def form_dep(request: Request):
        """Route cần cả form thì nhận qua đây và vẫn là `def` thường. Route `async def` chạy SQL ngay trên event loop: khi
        nó đợi khóa ghi của một yêu cầu khác thì yêu cầu đó cũng không commit được, SQLite báo "database is locked"."""
        return await request.form()

    def flash(request, text, kind="ok"):
        request.session.setdefault("flash", []).append({"text": text, "kind": kind})

    def render(request, name, status=200, **ctx):
        ctx.update(request=request, me=current(request), flashes=request.session.pop("flash", []),
                   login_hint=f"ten@{min(cfg.email_domains)}" if cfg.email_domains else "Email của trường")
        return tpl.TemplateResponse(request, name, ctx, status_code=status)

    def go(url):
        return RedirectResponse(url, status_code=303)

    def safe_next(url):
        """Chỉ cho quay về một trang trong cổng. `//evil.com` và `/\\evil.com` cũng bắt đầu bằng `/` nhưng trình duyệt
        hiểu là trang của máy khác (chuyển hướng mở, CWE-601), nên chỉ nhận đường dẫn tương đối không có máy chủ."""
        if (not isinstance(url, str) or not url.startswith("/") or url.startswith(("//", "/\\"))
                or "\\" in url or any(ord(ch) < 32 or ord(ch) == 127 for ch in url)):
            return "/"
        parts = urlsplit(url)
        return url if not parts.scheme and not parts.netloc else "/"

    def token_hash(token):
        """Bảng login_tokens chỉ giữ SHA-256 của token, như khóa API: ai đọc được DB hay bản sao lưu vẫn không có link
        đăng nhập dùng được. Token có 256 bit ngẫu nhiên nên băm một lần là đủ, không cần muối hay hàm băm chậm."""
        return hashlib.sha256(token.encode()).hexdigest()

    def access(conn, email):
        """Quyền của một người: quản trị nền tảng? vai trò ở từng khoa."""
        roles = {r.faculty: r.role for r in conn.execute(select(db.memberships).where(db.memberships.c.email == email))}
        return {"email": email, "admin": email in cfg.admins, "roles": roles}

    def owner(conn, slug):
        row = conn.execute(select(db.faculty_programs).where(db.faculty_programs.c.program == slug)).first()
        return row.faculty if row else None

    def require_program(conn, me, slug):
        fac = owner(conn, slug)
        if fac is None or not (me["admin"] or fac in me["roles"]):
            raise HTTPException(403, "Bạn không có quyền với ngành này.")
        return fac

    def can_approve(me, faculty):
        return me["admin"] or me["roles"].get(faculty) == "approver"

    def get_request(conn, me, rid):
        row = conn.execute(select(db.requests).where(db.requests.c.id == rid)).mappings().first()
        if not row or not (me["admin"] or row["faculty"] in me["roles"]):
            raise HTTPException(404, "Không tìm thấy yêu cầu.")
        return dict(row)

    def draft_for(conn, me, slug, create=False):
        q = select(db.requests).where(and_(db.requests.c.program == slug, db.requests.c.author == me["email"],
                                           db.requests.c.status == "draft"))
        row = conn.execute(q).mappings().first()
        if row or not create:
            return dict(row) if row else None
        fac = owner(conn, slug)
        rid = conn.execute(db.requests.insert().values(faculty=fac, program=slug, author=me["email"], ops=[],
                                                       status="draft", created_at=db.now(), updated_at=db.now())).inserted_primary_key[0]
        return dict(conn.execute(select(db.requests).where(db.requests.c.id == rid)).mappings().first())

    def save_ops(conn, req, ops, release="keep"):
        values = {"ops": ops, "updated_at": db.now()}
        if release != "keep":
            values["release"] = release
        conn.execute(db.requests.update().where(db.requests.c.id == req["id"]).values(**values))

    def try_ops(slug, ops, release=None):
        """Áp thử để báo lỗi ngay khi người dùng thao tác (môn không có, kỳ không tồn tại...)."""
        with cur.workspace(repo.data) as data:
            cur.apply_ops(cfg.tools_dir, data, slug, ops, release)

    def preview(req):
        return cur.preview(cfg.tools_dir, repo.data, repo.subscribers, req["program"], req["ops"], req.get("release"))

    def current(request: Request):
        if not hasattr(request.state, "me"):
            email = request.session.get("email") if "session" in request.scope else None
            if email:
                with engine.connect() as conn:
                    request.state.me = access(conn, email)
            else:
                request.state.me = None
        return request.state.me

    def me_dep(request: Request):
        me = current(request)
        if not me:
            raise HTTPException(401)
        return me

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if request.url.path.startswith("/v1/"):    # Release API cho web nhóm: luôn JSON, không chuyển hướng
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
        if exc.status_code == 401:
            return go(f"/dang-nhap?next={quote(safe_next(request.url.path), safe='/')}")
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return render(request, "error.html", status=exc.status_code, code=exc.status_code, detail=exc.detail)

    # ------------------------------------------------------------ đăng nhập bằng link qua email

    login_limiter = ratelimit.make(cfg.ratelimit_mode)
    login_email_limiter = ratelimit.make(cfg.ratelimit_mode, window=15 * 60)

    def login_wait(request, email):
        """0 nếu còn được xin link; số giây nên chờ nếu IP này (theo phút) hoặc email này (theo 15 phút) đã xin đủ."""
        checks = [(login_limiter, ratelimit.client_key(request.client.host if request.client else ""),
                   cfg.login_per_ip_per_min),
                  (login_email_limiter, f"email:{email}", cfg.login_per_email_per_15min)]
        for limiter, key, limit in checks:
            if limit > 0:
                ok, wait = limiter.allow(key, limit)
                if not ok:
                    return wait
        return 0

    @app.get("/dang-nhap", response_class=HTMLResponse)
    def login_page(request: Request, next: str = "/"):
        return render(request, "login.html", next=safe_next(next), link=None)

    @app.post("/dang-nhap", response_class=HTMLResponse)
    def login(request: Request, email: str = Form(...), next: str = Form("/"), conn=Depends(conn_dep)):
        email, next = email.strip().lower(), safe_next(next)
        if "@" not in email or (cfg.email_domains and email.split("@")[1] not in cfg.email_domains):
            flash(request, "Hãy dùng email của trường.", "error")
            return go("/dang-nhap")
        wait = login_wait(request, email)
        if wait:
            flash(request, f"Bạn xin link đăng nhập nhanh quá. Hãy thử lại sau {wait} giây, "
                           "hoặc mở link trong email đã nhận.", "error")
            resp = render(request, "login.html", status=429, next=next, link=None)
            resp.headers["Retry-After"] = str(wait)
            return resp
        token = secrets.token_urlsafe(32)
        conn.execute(db.login_tokens.insert().values(token=token_hash(token), email=email, used=False,
                                                     expires_at=db.now() + timedelta(minutes=20)))
        link = f"{cfg.public_url}/xac-thuc?token={token}&next={quote(next, safe='/')}"
        if cfg.dev_login:
            return render(request, "login.html", next=next, link=link, sent=email)
        send_mail(cfg, email, "Đăng nhập cổng chương trình đào tạo",
                  f"Bấm vào link sau để đăng nhập (hết hạn sau 20 phút):\n\n{link}\n\n"
                  "Nếu bạn không yêu cầu, hãy bỏ qua email này.")
        return render(request, "login.html", next=next, link=None, sent=email)

    @app.get("/xac-thuc")
    def verify(request: Request, token: str, next: str = "/", conn=Depends(conn_dep)):
        key = token_hash(token)
        row = conn.execute(select(db.login_tokens).where(db.login_tokens.c.token == key)).first()
        expires = row.expires_at if row else None
        if expires is not None and expires.tzinfo is None:
            expires = expires.replace(tzinfo=db.now().tzinfo)
        # Đánh dấu đã dùng bằng MỘT câu UPDATE có điều kiện used = false: hai lần bấm cùng lúc thì chỉ một lần đổi
        # được dòng (rowcount 1), lần kia nhận 0 và bị từ chối. Đọc trước rồi mới ghi thì cả hai cùng qua.
        claimed = (row is not None and expires >= db.now() and conn.execute(
            db.login_tokens.update().where(and_(db.login_tokens.c.token == key, db.login_tokens.c.used.is_(False)))
            .values(used=True)).rowcount == 1)
        if not claimed:
            flash(request, "Link đăng nhập đã hết hạn hoặc đã dùng. Hãy lấy link mới.", "error")
            return go("/dang-nhap")
        request.session.clear()
        request.session["email"] = row.email
        db.log(conn, row.email, "login")
        return go(safe_next(next))

    @app.post("/dang-xuat")
    def logout(request: Request):
        request.session.clear()
        return go("/dang-nhap")

    # ------------------------------------------------------------ trang chủ

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request, me=Depends(me_dep), conn=Depends(conn_dep)):
        repo.refresh()
        facs = conn.execute(select(db.faculties).order_by(db.faculties.c.name)).mappings().all()
        progs = conn.execute(select(db.faculty_programs)).mappings().all()
        visible = [dict(f) for f in facs if f["status"] == "active" and (me["admin"] or f["slug"] in me["roles"])]
        for f in visible:
            f["programs"] = []
            for p in sorted(r["program"] for r in progs if r["faculty"] == f["slug"]):
                try:
                    prog = cur.program(repo.data, p)
                    f["programs"].append({"slug": p, "name": prog.get("name", p.upper()), "version": prog["version"]})
                except cur.OpError:
                    f["programs"].append({"slug": p, "name": "(không còn trong dữ liệu)", "version": "?"})
        reqs = conn.execute(select(db.requests).order_by(db.requests.c.updated_at.desc()).limit(200)).mappings().all()
        mine = [r for r in reqs if r["author"] == me["email"] and r["status"] in ("draft", "submitted")]
        waiting = [r for r in reqs if r["status"] == "submitted" and can_approve(me, r["faculty"])]
        own_pending = [f for f in facs if f["status"] == "pending" and f["contact"] == me["email"]]
        own = [r for r in reqs if me["admin"] or r["faculty"] in me["roles"]]
        kpi = {"programs": sum(len(f["programs"]) for f in visible), "waiting": len(waiting), "mine": len(mine),
               "merged": sum(1 for r in own if r["status"] == "merged")}
        return render(request, "home.html", faculties=visible, mine=mine, waiting=waiting, own_pending=own_pending,
                      kpi=kpi)

    @app.get("/tao-thay-doi")
    def new_change(nganh: str = "", me=Depends(me_dep)):
        """Nút "Tạo thay đổi" ở trang tổng quan: mở bảng kỳ của ngành đã chọn (quyền kiểm ở trang ngành)."""
        slug = "".join(ch for ch in nganh.lower() if ch.isalnum() or ch == "-")[:40]
        return go(f"/nganh/{slug}" if slug else "/")

    # ------------------------------------------------------------ khoa tự đăng ký không gian

    @app.get("/dang-ky-khoa", response_class=HTMLResponse)
    def faculty_signup_page(request: Request, me=Depends(me_dep)):
        return render(request, "signup.html")

    @app.post("/dang-ky-khoa")
    def faculty_signup(request: Request, slug: str = Form(...), name: str = Form(...), note: str = Form(""),
                       me=Depends(me_dep), conn=Depends(conn_dep)):
        slug = "".join(ch for ch in slug.lower() if ch.isalnum() or ch == "-")[:40]
        if not slug or conn.execute(select(db.faculties).where(db.faculties.c.slug == slug)).first():
            flash(request, "Mã khoa trống hoặc đã có người dùng. Chọn mã khác.", "error")
            return go("/dang-ky-khoa")
        conn.execute(db.faculties.insert().values(slug=slug, name=name.strip(), status="pending", contact=me["email"],
                                                  note=note.strip(), created_at=db.now()))
        db.log(conn, me["email"], "faculty-signup", f"{slug}: {name}", slug)
        flash(request, "Đã gửi đăng ký. Quản trị nền tảng sẽ duyệt và gán ngành cho khoa.")
        return go("/")

    # ------------------------------------------------------------ bảng chương trình (kéo thả)

    @app.get("/nganh/{slug}", response_class=HTMLResponse)
    def program_page(request: Request, slug: str, me=Depends(me_dep), conn=Depends(conn_dep)):
        fac = require_program(conn, me, slug)
        repo.refresh()
        req = draft_for(conn, me, slug)
        if req and (req["ops"] or req.get("release")):
            pv = preview(req)
            board = pv["board"] if pv["applied"] else cur.board(repo.data, slug)
        else:
            pv, board = None, cur.board(repo.data, slug)
        open_reqs = conn.execute(select(db.requests).where(and_(db.requests.c.program == slug,
                                                                db.requests.c.status == "submitted"))).mappings().all()
        return render(request, "program.html", slug=slug, faculty=fac, board=board, req=req, pv=pv, open_reqs=open_reqs)

    @app.post("/nganh/{slug}/chuyen")
    def move(request: Request, slug: str, course: str = Form(...), term: int = Form(...), swap: str = Form(""),
             me=Depends(me_dep), conn=Depends(conn_dep)):
        require_program(conn, me, slug)
        req = draft_for(conn, me, slug, create=True)
        op = {"type": "move", "course": course.strip().upper(), "term": term}
        if swap.strip():
            op["swap"] = swap.strip().upper()
        ops = req["ops"] + [op]
        try:
            try_ops(slug, ops, req.get("release"))
        except cur.OpError as e:
            flash(request, f"Chưa chuyển được: {e}", "error")
            return go(f"/nganh/{slug}")
        save_ops(conn, req, ops)
        db.log(conn, me["email"], "edit", f"#{req['id']} chuyển {op['course']} sang kỳ {term}", req["faculty"])
        return go(f"/nganh/{slug}")

    @app.get("/nganh/{slug}/mon/{code}", response_class=HTMLResponse)
    def course_page(request: Request, slug: str, code: str, me=Depends(me_dep), conn=Depends(conn_dep)):
        require_program(conn, me, slug)
        req = draft_for(conn, me, slug)
        with cur.workspace(repo.data) as data:
            if req:
                try:
                    cur.apply_ops(cfg.tools_dir, data, slug, req["ops"])
                except cur.OpError:
                    pass
            cat = cur.catalog(data)
            if code not in cat:
                raise HTTPException(404, f"Không có môn {code}.")
            info = cur.details(data, code)
            place = course_place(data, slug, code)
        return render(request, "course.html", slug=slug, code=code, course=cat[code], info=info, place=place,
                      diff=None)

    def course_place(data, slug, code):
        """Môn đang ở kỳ nào, quan hệ với môn khác, và các kỳ khác để chuyển tới (form chuyển kỳ trên trang môn)."""
        b = cur.board(data, slug)
        term = next((t for t in b["terms"] if any(c.get("code") == code for c in t["cards"])), None)
        return {"term": term, "rel": b["relations"].get(code, {"before": [], "after": [], "with": []}),
                "terms": [t for t in b["terms"] if not term or t["term"] != term["term"]]}

    def syllabus_changes(form, current):
        """So form sửa đề cương với nội dung hiện tại: (khóa, giá trị mới, dòng diff để xem trước)."""
        out = []
        for key, (label, is_list) in cur.FIELDS.items():
            raw = str(form.get(key, ""))
            value = [x.strip() for x in raw.splitlines() if x.strip()] if is_list else " ".join(raw.split())
            old = current.get(key) or ([] if is_list else "")
            if value == old or not value:
                continue
            if is_list:
                lines = [("del", x) for x in old if x not in value] + [("add", x) for x in value if x not in old]
                lines = lines or [("add", "(đổi thứ tự các dòng)")]
            else:
                lines = ([("del", old)] if old else []) + [("add", value)]
            out.append({"key": key, "label": label, "value": value, "lines": lines})
        return out

    @app.post("/nganh/{slug}/mon/{code}")
    def course_save(request: Request, slug: str, code: str, me=Depends(me_dep), conn=Depends(conn_dep),
                    form=Depends(form_dep)):
        require_program(conn, me, slug)
        # Bước xem trước không tạo bản nháp; chỉ khi bấm "Thêm vào yêu cầu" mới tạo.
        req = draft_for(conn, me, slug, create=form.get("step") != "xem") or {"ops": []}
        with cur.workspace(repo.data) as data:
            try:
                cur.apply_ops(cfg.tools_dir, data, slug, req["ops"])
            except cur.OpError:
                pass
            current = cur.details(data, code)
            diff = syllabus_changes(form, current)
            if form.get("step") == "xem" and diff:
                # Bước xem trước: hiện các dòng thêm/bớt, giữ nguyên nội dung đang sửa trong form để bấm xác nhận.
                cat = cur.catalog(data)
                info = dict(current, **{d["key"]: d["value"] for d in diff})
                return render(request, "course.html", slug=slug, code=code, course=cat[code], info=info,
                              place=course_place(data, slug, code), diff=diff, official=form.get("official") == "on")
        ops = list(req["ops"])
        changed = len(diff)
        for d in diff:
            key = d["key"]
            ops = [o for o in ops if not (o["type"] == "edit" and o["course"] == code and o["field"] == key)]
            ops.append({"type": "edit", "course": code, "field": key, "value": d["value"], "official": form.get("official") == "on"})
        if not changed:
            flash(request, "Không có mục nào thay đổi.")
            return go(f"/nganh/{slug}/mon/{code}")
        try:
            try_ops(slug, ops, req.get("release"))
        except cur.OpError as e:
            flash(request, f"Chưa lưu được: {e}", "error")
            return go(f"/nganh/{slug}/mon/{code}")
        save_ops(conn, req, ops)
        db.log(conn, me["email"], "edit", f"#{req['id']} sửa đề cương {code} ({changed} mục)", req["faculty"])
        flash(request, f"Đã thêm {changed} mục sửa của {code} vào yêu cầu #{req['id']}.")
        return go(f"/yeu-cau/{req['id']}")

    # ------------------------------------------------------------ yêu cầu: xem trước, gửi duyệt, phát hành

    @app.get("/yeu-cau", response_class=HTMLResponse)
    def request_list(request: Request, me=Depends(me_dep), conn=Depends(conn_dep)):
        rows = conn.execute(select(db.requests).order_by(db.requests.c.id.desc()).limit(300)).mappings().all()
        rows = [r for r in rows if me["admin"] or r["faculty"] in me["roles"]]
        return render(request, "requests.html", rows=rows)

    @app.get("/yeu-cau/{rid}", response_class=HTMLResponse)
    def request_page(request: Request, rid: int, me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        repo.refresh()
        pv = preview(req) if req["status"] in ("draft", "submitted") else None
        st = None
        if req["status"] == "submitted" and req["ref"]:
            try:
                st = repo.status(req)
            except RepoError as e:
                st = {"ci": "unknown", "error": str(e)}
        prog = cur.program(repo.data, req["program"])
        approve_ok = can_approve(me, req["faculty"]) and (req["author"] != me["email"] or cfg.allow_self_approve)
        history = conn.execute(select(db.audit).where(db.audit.c.detail.like(f"#{rid} %")).order_by(db.audit.c.id)).mappings().all()
        return render(request, "request.html", req=req, pv=pv, st=st, current=str(prog["version"]),
                      suggested=cur.next_version(prog["version"]), approve_ok=approve_ok, history=history)

    @app.get("/yeu-cau/{rid}/thong-bao", response_class=HTMLResponse)
    def request_messages(request: Request, rid: int, kenh: str = "zalo", me=Depends(me_dep), conn=Depends(conn_dep)):
        """Thông báo mẫu AI viết cho từng kiểu người nhận, để người duyệt đọc trước khi phát hành."""
        req = get_request(conn, me, rid)
        channel = kenh if kenh in ai.CHANNELS else "zalo"
        repo.refresh()
        pv = preview(req)
        prog = cur.program(repo.data, req["program"])
        version = (req.get("release") or {}).get("version") or cur.next_version(prog["version"])
        error, items = "", []
        if not pv["applied"]:
            error = pv["error"]
        else:
            try:
                items = ai.samples(app.state.ai, prog["program"], prog.get("name", ""), version, str(prog["version"]), pv, channel)
            except ai.AIError as e:
                error = str(e)
        return render(request, "messages.html", req=req, channel=channel, items=items, error=error, version=version,
                      released=bool(req.get("release")))

    @app.get("/hoi-dap", response_class=HTMLResponse)
    def qa_page(request: Request, me=Depends(me_dep)):
        return render(request, "ask.html", q="", program="", result=None, error="")

    @app.post("/hoi-dap", response_class=HTMLResponse)
    def qa_ask(request: Request, q: str = Form(...), program: str = Form(""), me=Depends(me_dep)):
        result, error = None, ""
        try:
            result = ai.ask(app.state.ai, q.strip()[:500], program or None)
        except ai.AIError as e:
            error = str(e)
        return render(request, "ask.html", q=q, program=program, result=result, error=error)

    # ------------------------------------------------------------ trạng thái phát hành: phiên bản nào đã tới kênh nào

    def release_rows(conn, me, nganh=""):
        """(các ngành được xem, ngành đang lọc, các bản phát hành, câu báo lỗi). Gộp yêu cầu của cổng web với số liệu
        của Delivery Service lúc được hỏi, không lưu lại (ADR 0022). Dịch vụ lỗi thì vẫn hiện phần của cổng web."""
        progs = [r.program for r in conn.execute(select(db.faculty_programs).order_by(db.faculty_programs.c.program))
                 if me["admin"] or r.faculty in me["roles"]]
        chosen = nganh if nganh in progs else ""
        wanted = [chosen] if chosen else progs
        reqs = conn.execute(select(db.requests).where(and_(
            db.requests.c.status == "merged", db.requests.c.program.in_(wanted)))
            .order_by(db.requests.c.id.desc())).mappings().all()
        sent, error = [], ""
        if delivery_http is None:
            error = "Chưa bật dịch vụ gửi thông báo (DELIVERY_URL), nên chỉ có thời điểm gửi và duyệt."
        elif wanted:
            try:
                sent = dlv.releases(delivery_http, wanted, releases.LIMIT)
            except dlv.DeliveryError as e:
                error = str(e)
        return progs, chosen, releases.build(reqs, sent, known=not error), error

    @app.get("/phat-hanh", response_class=HTMLResponse)
    def release_page(request: Request, nganh: str = "", me=Depends(me_dep), conn=Depends(conn_dep)):
        progs, chosen, rows, error = release_rows(conn, me, nganh)
        return render(request, "releases.html", rows=rows, programs=progs, chosen=chosen, error=error,
                      columns=releases.columns(rows), kpi=releases.summary(rows), LABELS=releases.LABELS)

    @app.get("/phat-hanh.csv")
    def release_csv(nganh: str = "", me=Depends(me_dep), conn=Depends(conn_dep)):
        """Số liệu thô để tính thời gian xử lý. Thiếu số liệu kênh thì báo lỗi thay vì xuất file thiếu cột mà không ai biết."""
        _, _, rows, error = release_rows(conn, me, nganh)
        if error and delivery_http is not None:
            raise HTTPException(502, error)
        return Response(releases.to_csv(rows), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="trang-thai-phat-hanh.csv"'})

    @app.post("/yeu-cau/{rid}/bo/{index}")
    def drop_op(request: Request, rid: int, index: int, me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        if req["status"] != "draft" or req["author"] != me["email"]:
            raise HTTPException(403, "Chỉ người soạn sửa được yêu cầu đang soạn.")
        ops = [o for i, o in enumerate(req["ops"]) if i != index]
        save_ops(conn, req, ops)
        return go(f"/yeu-cau/{rid}")

    @app.post("/yeu-cau/{rid}/phat-hanh")
    def set_release(request: Request, rid: int, enabled: str = Form(""), version: str = Form(""),
                    me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        if req["status"] != "draft" or req["author"] != me["email"]:
            raise HTTPException(403, "Chỉ người soạn sửa được yêu cầu đang soạn.")
        release = None
        if enabled == "on":
            version = version.strip() or cur.next_version(cur.program(repo.data, req["program"])["version"])
            if f"{req['program']}-{version}" in repo.tags():
                flash(request, f"Phiên bản {version} đã phát hành trước đây. Chọn số lớn hơn.", "error")
                return go(f"/yeu-cau/{rid}")
            release = {"version": version}
            try:
                try_ops(req["program"], req["ops"], release)
            except cur.OpError as e:
                flash(request, str(e), "error")
                return go(f"/yeu-cau/{rid}")
        save_ops(conn, req, req["ops"], release)
        return go(f"/yeu-cau/{rid}")

    @app.post("/yeu-cau/{rid}/gui")
    def submit(request: Request, rid: int, reason: str = Form(""), release_form: str = Form(""), enabled: str = Form(""),
               version: str = Form(""), me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        if req["status"] != "draft" or req["author"] != me["email"]:
            raise HTTPException(403, "Chỉ người soạn gửi được yêu cầu của mình.")
        repo.refresh()
        # Giữ lý do đã gõ dù gửi chưa được, để không phải gõ lại.
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(reason=reason.strip()))
        if release_form:
            # Trang yêu cầu gửi kèm lựa chọn phát hành trong cùng một lần bấm "Gửi duyệt".
            release = None
            if enabled == "on":
                version = version.strip() or cur.next_version(cur.program(repo.data, req["program"])["version"])
                if f"{req['program']}-{version}" in repo.tags():
                    flash(request, f"Phiên bản {version} đã phát hành trước đây. Chọn số lớn hơn.", "error")
                    return go(f"/yeu-cau/{rid}")
                release = {"version": version}
                try:
                    try_ops(req["program"], req["ops"], release)
                except cur.OpError as e:
                    flash(request, str(e), "error")
                    return go(f"/yeu-cau/{rid}")
            save_ops(conn, req, req["ops"], release)
            req["release"] = release
        pv = preview(req)
        if not pv["ok"]:
            flash(request, "Yêu cầu còn lỗi hoặc chưa có thay đổi nào, chưa gửi duyệt được.", "error")
            return go(f"/yeu-cau/{rid}")
        if not reason.strip():
            flash(request, "Ghi lý do thay đổi trước khi gửi duyệt. Người duyệt và sinh viên sẽ đọc lý do này.", "error")
            return go(f"/yeu-cau/{rid}")
        req["reason"] = reason.strip()
        title = title_of(req, pv)
        body = body_of(req, pv)
        files = cur.files_after(cfg.tools_dir, repo.data, req["program"], req["ops"], req.get("release"))
        try:
            ref, url = repo.propose(req, title, body, files)
        except RepoError as e:
            flash(request, f"Không gửi được: {e}", "error")
            return go(f"/yeu-cau/{rid}")
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(
            **db.submitted(req, db.now()), ref=ref, url=url, reason=req["reason"]))
        db.log(conn, me["email"], "submit", f"#{rid} gửi duyệt: {title}", req["faculty"])
        flash(request, "Đã gửi duyệt. Hệ thống đang kiểm tra tự động; người duyệt của khoa sẽ thấy yêu cầu này.")
        return go(f"/yeu-cau/{rid}")

    @app.post("/yeu-cau/{rid}/duyet")
    def approve(request: Request, rid: int, me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        if req["status"] != "submitted":
            raise HTTPException(409, "Yêu cầu không ở trạng thái chờ duyệt.")
        if not can_approve(me, req["faculty"]):
            raise HTTPException(403, "Bạn không có quyền duyệt của khoa này.")
        if req["author"] == me["email"] and not cfg.allow_self_approve:
            raise HTTPException(403, "Người soạn không tự duyệt yêu cầu của mình. Nhờ một người duyệt khác trong khoa.")
        pv = preview(req)
        try:
            result = repo.merge(req, title_of(req, pv) if pv["applied"] else f"Yêu cầu #{rid}")
        except RepoError as e:
            flash(request, f"Chưa phát hành được: {e}", "error")
            return go(f"/yeu-cau/{rid}")
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(
            status="merged", reviewer=me["email"], approved_at=db.now(), updated_at=db.now()))
        tags = ", ".join(result.get("tags", []))
        db.log(conn, me["email"], "approve", f"#{rid} duyệt và phát hành" + (f" (tag {tags})" if tags else ""), req["faculty"])
        flash(request, "Đã duyệt. Hệ thống đang phát hành: trang web, PDF, website các khoa và thông báo sẽ cập nhật trong vài phút."
              if req.get("release") else "Đã duyệt và đưa vào dữ liệu chính. Thay đổi sẽ lên website ở lần phát hành tới.")
        return go(f"/yeu-cau/{rid}")

    @app.post("/yeu-cau/{rid}/tra-lai")
    def reject(request: Request, rid: int, note: str = Form(""), me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        withdraw = req["author"] == me["email"]
        if req["status"] != "submitted" or not (withdraw or can_approve(me, req["faculty"])):
            raise HTTPException(403, "Không thể trả lại yêu cầu này.")
        try:
            repo.close(req)
        except RepoError as e:
            flash(request, f"Không đóng được PR: {e}", "error")
        # Trả về trạng thái đang soạn để người soạn sửa tiếp, giữ nguyên các thao tác.
        values = {"status": "draft", "ref": None, "url": None, "updated_at": db.now()}
        if not withdraw:
            values.update(reviewer=me["email"], review_note=note.strip())
        existing = draft_for(conn, {"email": req["author"]}, req["program"])
        if existing:  # người soạn đã có bản nháp khác cho ngành này
            values["status"] = "rejected"
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(**values))
        db.log(conn, me["email"], "withdraw" if withdraw else "reject", f"#{rid} " + ("rút lại" if withdraw else f"trả lại: {note}"),
               req["faculty"])
        return go(f"/yeu-cau/{rid}")

    @app.post("/yeu-cau/{rid}/huy")
    def cancel(request: Request, rid: int, me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        if req["status"] != "draft" or req["author"] != me["email"]:
            raise HTTPException(403, "Chỉ hủy được yêu cầu đang soạn của mình.")
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(status="closed", updated_at=db.now()))
        return go(f"/nganh/{req['program']}")

    # ------------------------------------------------------------ thành viên khoa (người duyệt của khoa tự quản lý)

    @app.get("/khoa/{slug}", response_class=HTMLResponse)
    def faculty_page(request: Request, slug: str, me=Depends(me_dep), conn=Depends(conn_dep)):
        if not (me["admin"] or slug in me["roles"]):
            raise HTTPException(403, "Bạn không thuộc khoa này.")
        fac = conn.execute(select(db.faculties).where(db.faculties.c.slug == slug)).mappings().first()
        if not fac:
            raise HTTPException(404, "Không có khoa này.")
        members = conn.execute(select(db.memberships).where(db.memberships.c.faculty == slug)).mappings().all()
        progs = [r.program for r in conn.execute(select(db.faculty_programs).where(db.faculty_programs.c.faculty == slug))]
        log = conn.execute(select(db.audit).where(db.audit.c.faculty == slug).order_by(db.audit.c.id.desc()).limit(50)).mappings().all()
        manage = can_approve(me, slug)
        chans, chan_error = None, None
        if manage and delivery_http is not None:
            try:
                chans = dlv.channels(delivery_http, slug)
            except dlv.DeliveryError as e:
                chan_error = str(e)
        return render(request, "faculty.html", fac=fac, members=members, programs=progs, log=log, manage=manage,
                      chans=chans, chan_error=chan_error, LABELS=dlv.LABELS, HELP=dlv.HELP,
                      delivery_on=delivery_http is not None)

    # ------------------------------------------------------------ kênh thông báo của khoa (tài khoản riêng của khoa)

    def channel_guard(me, slug, channel):
        if not can_approve(me, slug):
            raise HTTPException(403, "Chỉ người duyệt của khoa được kết nối kênh thông báo.")
        if delivery_http is None:
            raise HTTPException(404, "Chưa bật dịch vụ gửi thông báo (DELIVERY_URL).")
        if channel not in dlv.LABELS:
            raise HTTPException(404, "Kênh không hỗ trợ.")

    @app.post("/khoa/{slug}/kenh/{channel}")
    def channel_save(request: Request, slug: str, channel: str, me=Depends(me_dep), conn=Depends(conn_dep),
                     form=Depends(form_dep)):
        channel_guard(me, slug, channel)
        form = dict(form)
        try:
            fields = next(c["fields"] for c in dlv.channels(delivery_http, slug)["channels"] if c["channel"] == channel)
            progs = [r.program for r in conn.execute(select(db.faculty_programs).where(db.faculty_programs.c.faculty == slug))]
            dlv.set_programs(delivery_http, slug, progs)      # dịch vụ cần biết ngành nào là của khoa này
            dlv.save(delivery_http, slug, channel, dlv.config_from_form(channel, fields, form), me["email"])
            db.log(conn, me["email"], "channel-set", dlv.LABELS[channel], slug)
            flash(request, f"Đã kết nối {dlv.LABELS[channel]}. Bấm 'Gửi thử' để kiểm tra.")
        except dlv.DeliveryError as e:
            flash(request, f"{dlv.LABELS[channel]}: {e}", "error")
        return go(f"/khoa/{slug}#kenh")

    @app.post("/khoa/{slug}/kenh/{channel}/thu")
    def channel_test(request: Request, slug: str, channel: str, address: str = Form(""), me=Depends(me_dep),
                     conn=Depends(conn_dep)):
        channel_guard(me, slug, channel)
        try:
            res = dlv.test(delivery_http, slug, channel, address.strip(), me["email"])
            if res["ok"]:
                flash(request, f"Gửi thử {dlv.LABELS[channel]} thành công.")
            else:
                flash(request, f"Gửi thử {dlv.LABELS[channel]} thất bại: {res['error']}", "error")
            db.log(conn, me["email"], "channel-test", f"{dlv.LABELS[channel]}: {'ok' if res['ok'] else 'lỗi'}", slug)
        except dlv.DeliveryError as e:
            flash(request, str(e), "error")
        return go(f"/khoa/{slug}#kenh")

    @app.post("/khoa/{slug}/kenh/{channel}/xoa")
    def channel_delete(request: Request, slug: str, channel: str, me=Depends(me_dep), conn=Depends(conn_dep)):
        channel_guard(me, slug, channel)
        try:
            dlv.remove(delivery_http, slug, channel, me["email"])
            db.log(conn, me["email"], "channel-delete", dlv.LABELS[channel], slug)
            flash(request, f"Đã ngắt {dlv.LABELS[channel]}.")
        except dlv.DeliveryError as e:
            flash(request, str(e), "error")
        return go(f"/khoa/{slug}#kenh")

    # ------------------------------------------------------------ chiến dịch nội dung (ADR 0023)
    # Thành viên khoa (người soạn) tạo; người duyệt của khoa, khác người tạo, duyệt; Delivery Service đăng đúng giờ.

    def campaign_guard(me, slug):
        if not (me["admin"] or slug in me["roles"]):
            raise HTTPException(403, "Bạn không thuộc khoa này.")
        if delivery_http is None:
            raise HTTPException(404, "Chưa bật dịch vụ gửi thông báo (DELIVERY_URL).")

    def faculty_programs(conn, slug):
        return [r.program for r in conn.execute(select(db.faculty_programs).where(db.faculty_programs.c.faculty == slug))]

    def campaign_of(slug, cid):
        try:
            c = dlv.campaign(delivery_http, cid)
        except dlv.DeliveryError as e:
            raise HTTPException(404, str(e)) from e
        if c.get("faculty") != slug:
            raise HTTPException(404, "Không có chiến dịch này.")
        return c

    def campaign_form(request, slug, conn, program, title, audience, posts, status=200):
        return render(request, "campaign_new.html", status, slug=slug, programs=faculty_programs(conn, slug),
                      program=program, title=title, audience=audience, posts=posts, AUDIENCE=campaigns.AUDIENCE,
                      FILL=campaigns.FILL, MAX_POSTS=campaigns.MAX_POSTS)

    @app.get("/khoa/{slug}/chien-dich", response_class=HTMLResponse)
    def campaign_list(request: Request, slug: str, me=Depends(me_dep), conn=Depends(conn_dep)):
        campaign_guard(me, slug)
        rows, error = [], None
        try:
            rows = dlv.campaigns(delivery_http, slug)
        except dlv.DeliveryError as e:
            error = str(e)
        return render(request, "campaigns.html", slug=slug, rows=rows, error=error, programs=faculty_programs(conn, slug),
                      CSTATUS=campaigns.STATUS, start=campaigns.tomorrow_8am().strftime("%Y-%m-%dT%H:%M"))

    @app.get("/khoa/{slug}/chien-dich/moi", response_class=HTMLResponse)
    def campaign_new(request: Request, slug: str, program: str = "", start: str = "", every: int = 7, count: int = 4,
                     me=Depends(me_dep), conn=Depends(conn_dep)):
        campaign_guard(me, slug)
        progs = faculty_programs(conn, slug)
        program = program if program in progs else (progs[0] if progs else "")
        if not program:
            raise HTTPException(400, "Khoa chưa được gán ngành nào.")
        repo.refresh()
        board = campaigns.board_for(repo.data, program)
        first = campaigns.parse_start(start, campaigns.tomorrow_8am())
        posts = campaigns.suggest(board, first, max(1, min(every, 60)), count)
        title = f"Giới thiệu chương trình {program.upper()} {board['version']}"
        return campaign_form(request, slug, conn, program, title, ["group"], posts)

    @app.post("/khoa/{slug}/chien-dich")
    def campaign_create(request: Request, slug: str, me=Depends(me_dep), conn=Depends(conn_dep),
                        form=Depends(form_dep)):
        campaign_guard(me, slug)
        program, title = (form.get("program") or "").strip(), (form.get("title") or "").strip()
        audience = [a for a in form.getlist("audience") if a in campaigns.AUDIENCE]
        posts = campaigns.posts_from_form(form)
        if program not in faculty_programs(conn, slug):
            raise HTTPException(403, "Ngành không thuộc khoa này.")
        problem = None
        if not audience:
            problem = "Chọn ít nhất một nhóm người nhận."
        elif not posts:
            problem = "Chiến dịch cần ít nhất một bài."
        elif campaigns.unfilled(posts):
            problem = ("Còn chỗ trống chưa điền ở bài " + ", ".join(map(str, campaigns.unfilled(posts)))
                       + f": thay đoạn {campaigns.FILL} ...] bằng nội dung thật, hoặc xóa trống bài đó.")
        if problem is None:
            try:
                dlv.set_programs(delivery_http, slug, faculty_programs(conn, slug))
                c = dlv.create_campaign(delivery_http, slug, {"program": program, "title": title, "audience": audience,
                                                              "posts": posts, "actor": me["email"]})
            except dlv.DeliveryError as e:
                problem = str(e)
        if problem:
            flash(request, problem, "error")
            return campaign_form(request, slug, conn, program, title, audience, posts, 400)
        db.log(conn, me["email"], "campaign-create", f"#{c['id']} {title} ({len(posts)} bài)", slug)
        flash(request, "Đã tạo chiến dịch. Người duyệt của khoa (khác bạn) duyệt thì các bài mới được đăng.")
        return go(f"/khoa/{slug}/chien-dich/{c['id']}")

    @app.get("/khoa/{slug}/chien-dich/{cid}", response_class=HTMLResponse)
    def campaign_view(request: Request, slug: str, cid: int, me=Depends(me_dep)):
        campaign_guard(me, slug)
        c = campaign_of(slug, cid)
        mine = (c.get("created_by") or "").lower() == me["email"].lower()
        return render(request, "campaign.html", slug=slug, c=c, can_approve=can_approve(me, slug) and not mine,
                      can_cancel=c["status"] in ("draft", "scheduled") and (mine or can_approve(me, slug)),
                      approver=can_approve(me, slug), mine=mine, AUDIENCE=campaigns.AUDIENCE, CSTATUS=campaigns.STATUS,
                      PSTATUS=campaigns.POST_STATUS)

    @app.post("/khoa/{slug}/chien-dich/{cid}/duyet")
    def campaign_approve(request: Request, slug: str, cid: int, me=Depends(me_dep), conn=Depends(conn_dep)):
        campaign_guard(me, slug)
        if not can_approve(me, slug):
            raise HTTPException(403, "Chỉ người duyệt của khoa được duyệt chiến dịch.")
        c = campaign_of(slug, cid)
        try:
            dlv.approve_campaign(delivery_http, cid, me["email"])
            db.log(conn, me["email"], "campaign-approve", f"#{cid} {c['title']}", slug)
            flash(request, "Đã duyệt. Các bài sẽ được đăng đúng giờ đã hẹn.")
        except dlv.DeliveryError as e:
            flash(request, f"Chưa duyệt được: {e}", "error")
        return go(f"/khoa/{slug}/chien-dich/{cid}")

    @app.post("/khoa/{slug}/chien-dich/{cid}/huy")
    def campaign_cancel(request: Request, slug: str, cid: int, me=Depends(me_dep), conn=Depends(conn_dep)):
        campaign_guard(me, slug)
        c = campaign_of(slug, cid)
        if not (can_approve(me, slug) or (c.get("created_by") or "").lower() == me["email"].lower()):
            raise HTTPException(403, "Chỉ người tạo hoặc người duyệt của khoa được hủy chiến dịch.")
        try:
            res = dlv.cancel_campaign(delivery_http, cid, me["email"])
            db.log(conn, me["email"], "campaign-cancel", f"#{cid} {c['title']}: hủy {res['cancelled_posts']} bài", slug)
            flash(request, f"Đã hủy {res['cancelled_posts']} bài chưa đăng. Bài đã đăng không rút lại được.")
        except dlv.DeliveryError as e:
            flash(request, str(e), "error")
        return go(f"/khoa/{slug}/chien-dich/{cid}")

    @app.post("/khoa/{slug}/thanh-vien")
    def add_member(request: Request, slug: str, email: str = Form(...), role: str = Form("editor"), remove: str = Form(""),
                   me=Depends(me_dep), conn=Depends(conn_dep)):
        if not can_approve(me, slug):
            raise HTTPException(403, "Chỉ người duyệt của khoa hoặc quản trị được cấp quyền.")
        email = email.strip().lower()
        conn.execute(db.memberships.delete().where(and_(db.memberships.c.faculty == slug, db.memberships.c.email == email)))
        if remove:
            db.log(conn, me["email"], "member-remove", email, slug)
        else:
            if role not in ROLES:
                raise HTTPException(400, "Vai trò không hợp lệ.")
            conn.execute(db.memberships.insert().values(faculty=slug, email=email, role=role))
            db.log(conn, me["email"], "member-add", f"{email}: {ROLES[role]}", slug)
        return go("/admin" if request.headers.get("referer", "").endswith("/admin") else f"/khoa/{slug}")

    # ------------------------------------------------------------ quản trị nền tảng

    def admin_dep(me=Depends(me_dep)):
        if not me["admin"]:
            raise HTTPException(403, "Chỉ quản trị nền tảng.")
        return me

    @app.get("/admin", response_class=HTMLResponse)
    def admin_page(request: Request, me=Depends(admin_dep), conn=Depends(conn_dep)):
        return admin_view(request, conn)

    def admin_view(request, conn, new_key=None):
        facs = conn.execute(select(db.faculties).order_by(db.faculties.c.status.desc(), db.faculties.c.name)).mappings().all()
        assigned = {r.program: r.faculty for r in conn.execute(select(db.faculty_programs))}
        members = conn.execute(select(db.memberships)).mappings().all()
        reqs = conn.execute(select(db.requests).order_by(db.requests.c.id.desc()).limit(30)).mappings().all()
        log = conn.execute(select(db.audit).order_by(db.audit.c.id.desc()).limit(50)).mappings().all()
        counts = {s: sum(1 for r in reqs if r["status"] == s) for s in STATUS}
        delivery_state = httpclient.health(delivery_http, "/healthz")
        if delivery_state[0] and dlv.problem(delivery_http):
            delivery_state = (False, dlv.problem(delivery_http))
        services = [("Dịch vụ gửi thông báo", "DELIVERY_URL, DELIVERY_ADMIN_TOKEN", *delivery_state),
                    ("Dịch vụ AI", "AI_URL", *httpclient.health(ai_http, "/health")),
                    ("Kênh chat giả (stack thử)", "MOCK_CHAT_URL", *httpclient.health(mock_http, "/health"))]
        page = render(request, "admin.html", facs=facs, assigned=assigned, all_programs=cur.programs(repo.data),
                      members=members, reqs=reqs, log=log, counts=counts, mode=repo.mode, services=services,
                      api_keys=apikeys.listing(conn), new_key=new_key, legacy_token=bool(cfg.release_api_token),
                      dev_login=cfg.dev_login)
        if new_key:
            page.headers["Cache-Control"] = "no-store"   # trang có khóa vừa tạo: trình duyệt không được lưu lại
        return page

    @app.post("/admin/khoa-api", response_class=HTMLResponse)
    def admin_api_key(request: Request, name: str = Form(""), faculty: list[str] = Form(default_factory=list),
                      rate: int = Form(apikeys.DEFAULT_RATE), me=Depends(admin_dep), conn=Depends(conn_dep)):
        """Cấp khóa cho một bên tích hợp. Khóa chỉ hiện ngay trên trang trả về (không qua cookie, không lưu)."""
        try:
            kid, key = apikeys.create(conn, name, faculty, rate, actor=me["email"])
        except (apikeys.KeyInputError, ValueError) as e:
            flash(request, str(e), "error")
            return go("/admin")
        return admin_view(request, conn, new_key={"id": kid, "name": name.strip().lower(), "key": key})

    @app.post("/admin/khoa-api/{kid}/thu-hoi")
    def admin_api_key_revoke(request: Request, kid: str, me=Depends(admin_dep), conn=Depends(conn_dep)):
        if apikeys.revoke(conn, kid, actor=me["email"]):
            flash(request, f"Đã thu hồi khóa {kid}. Bên dùng khóa này bị từ chối (401) ngay từ lời gọi tiếp theo.")
        else:
            flash(request, "Không có khóa đang hoạt động với mã đó.", "error")
        return go("/admin")

    @app.post("/admin/khoa")
    def admin_faculty(request: Request, slug: str = Form(...), name: str = Form(""), action: str = Form("create"),
                      program: str = Form(""), me=Depends(admin_dep), conn=Depends(conn_dep)):
        slug = slug.strip().lower()
        exists = conn.execute(select(db.faculties).where(db.faculties.c.slug == slug)).first()
        if action == "create":
            if exists:
                flash(request, "Mã khoa đã có.", "error")
            else:
                conn.execute(db.faculties.insert().values(slug=slug, name=name.strip() or slug.upper(), status="active",
                                                          contact=me["email"], created_at=db.now()))
                db.log(conn, me["email"], "faculty-create", name, slug)
        elif action == "approve" and exists:
            conn.execute(db.faculties.update().where(db.faculties.c.slug == slug).values(status="active"))
            contact = exists.contact
            if contact and not conn.execute(select(db.memberships).where(and_(db.memberships.c.faculty == slug,
                                                                               db.memberships.c.email == contact))).first():
                conn.execute(db.memberships.insert().values(faculty=slug, email=contact, role="approver"))
            db.log(conn, me["email"], "faculty-approve", f"người đăng ký {contact} thành người duyệt", slug)
        elif action == "assign" and exists and program:
            conn.execute(db.faculty_programs.delete().where(db.faculty_programs.c.program == program))
            conn.execute(db.faculty_programs.insert().values(program=program, faculty=slug))
            db.log(conn, me["email"], "program-assign", program, slug)
            if delivery_http is not None:   # tin của ngành này đi bằng tài khoản kênh của khoa mới
                progs = [r.program for r in conn.execute(select(db.faculty_programs).where(db.faculty_programs.c.faculty == slug))]
                try:
                    dlv.set_programs(delivery_http, slug, progs)
                except dlv.DeliveryError as e:
                    flash(request, f"Đã gán ngành, nhưng chưa báo được dịch vụ gửi thông báo: {e}", "error")
        return go("/admin")

    # ------------------------------------------------------------ phân phối: trang đăng ký, kênh giả của stack thử

    @app.get("/dang-ky-nhan-tin", response_class=HTMLResponse)
    def subscribe_page(request: Request, me=Depends(me_dep)):
        if not cfg.delivery_public_url:
            raise HTTPException(404, "Chưa bật dịch vụ gửi thông báo (DELIVERY_URL).")
        return render(request, "subscribe.html")

    def mock_dep(me=Depends(me_dep)):
        if mock_http is None:
            raise HTTPException(404, "Chưa đặt MOCK_CHAT_URL (chỉ có ở stack thử).")
        if not (me["admin"] or "approver" in me["roles"].values()):
            raise HTTPException(403, "Chỉ quản trị và người duyệt của khoa xem được kênh giả.")
        return me

    @app.get("/kenh-gia/tin-nhan", response_class=HTMLResponse)
    def mock_messages(request: Request, kenh: str = "", me=Depends(mock_dep)):
        channel = kenh if kenh in mockchat.CHANNELS else None
        try:
            data, error = mockchat.messages(mock_http, channel), None
        except mockchat.MockError as e:
            data, error = {"counts": {}, "rows": []}, str(e)
        return render(request, "mock_messages.html", data=data, error=error, kenh=channel, limit=mockchat.LIMIT)

    @app.get("/kenh-gia/thong-ke", response_class=HTMLResponse)
    def mock_stats(request: Request, me=Depends(mock_dep)):
        try:
            data, error = mockchat.stats(mock_http), None
        except mockchat.MockError as e:
            data, error = None, str(e)
        return render(request, "mock_stats.html", data=data, error=error)

    @app.get("/api/kenh-gia/thong-ke")
    def api_mock_stats(me=Depends(mock_dep)):
        try:
            return mockchat.stats(mock_http)
        except mockchat.MockError as e:
            raise HTTPException(502, str(e)) from e

    # ------------------------------------------------------------ chế độ nhúng: trang công khai cho web trường

    # Trang /nhung/... không cần đăng nhập, không có thanh bên, chỉ đọc dữ liệu đã phát hành (nhánh main của repo,
    # vì phát hành = merge) của các ngành thuộc khoa đang hoạt động. Web nhúng bằng static/embed.js (tự co giãn chiều
    # cao) hoặc một thẻ iframe. Công cụ soạn và duyệt không nhúng: mở ở tab riêng (xem ADR 0018).

    def public_programs(conn):
        rows = conn.execute(select(db.faculty_programs.c.program, db.faculties.c.name)
                            .join(db.faculties, db.faculties.c.slug == db.faculty_programs.c.faculty)
                            .where(db.faculties.c.status == "active")).all()
        out = []
        for slug, faculty in sorted(rows):
            try:
                prog = cur.program(repo.data, slug)
            except cur.OpError:
                continue
            out.append({"slug": slug, "name": prog.get("name", slug.upper()), "version": str(prog["version"]),
                        "faculty": faculty})
        return out

    def embed(request, name, **ctx):
        ctx.update(request=request, public_url=cfg.public_url)
        return tpl.TemplateResponse(request, name, ctx)

    @app.get("/nhung/", response_class=HTMLResponse)
    def embed_index(request: Request, conn=Depends(conn_dep)):
        repo.refresh()
        return embed(request, "embed_index.html", programs=public_programs(conn))

    @app.get("/nhung/nganh/{slug}", response_class=HTMLResponse)
    def embed_program(request: Request, slug: str, conn=Depends(conn_dep)):
        repo.refresh()
        if slug not in {p["slug"] for p in public_programs(conn)}:
            raise HTTPException(404, "Không có ngành này hoặc khoa chưa công khai.")
        return embed(request, "embed_program.html", board=cur.board(repo.data, slug), slug=slug)

    def embed_ai():
        if app.state.ai is None:
            raise HTTPException(404, "Chưa bật hỏi đáp (AI_URL).")

    @app.get("/nhung/hoi-dap", response_class=HTMLResponse)
    def embed_ask_page(request: Request, nganh: str = "", conn=Depends(conn_dep)):
        embed_ai()
        return embed(request, "embed_ask.html", q="", program=nganh.upper(), programs=public_programs(conn),
                     result=None, error="")

    ask_limiter = ratelimit.make(cfg.ratelimit_mode)

    def ask_wait(request):
        """0 nếu IP này còn được hỏi; số giây nên chờ nếu IP này (hoặc cả cổng) đã hỏi đủ trong phút vừa qua."""
        checks = [(ratelimit.client_key(request.client.host if request.client else ""), cfg.ask_per_ip_per_min),
                  ("tổng", cfg.ask_total_per_min)]
        for key, limit in checks:
            if limit > 0:
                ok, wait = ask_limiter.allow(key, limit)
                if not ok:
                    return wait
        return 0

    @app.post("/nhung/hoi-dap", response_class=HTMLResponse)
    def embed_ask(request: Request, q: str = Form(...), program: str = Form(""), conn=Depends(conn_dep)):
        embed_ai()
        wait = ask_wait(request)
        if wait:
            resp = embed(request, "embed_ask.html", q=q, program=program.upper(), programs=public_programs(conn),
                         result=None, error=f"Bạn hỏi nhanh quá. Thử lại sau {wait} giây nhé.")
            resp.status_code = 429
            resp.headers["Retry-After"] = str(wait)
            return resp
        result, error = None, ""
        try:
            result = ai.ask(app.state.ai, q.strip()[:500], program.upper() or None)
        except ai.AIError as e:
            error = str(e)
        return embed(request, "embed_ask.html", q=q, program=program.upper(), programs=public_programs(conn),
                     result=result, error=error)

    @app.get("/nhung-vao-web", response_class=HTMLResponse)
    def embed_help(request: Request, me=Depends(me_dep), conn=Depends(conn_dep)):
        repo.refresh()
        return render(request, "embed_help.html", programs=public_programs(conn), origins=cfg.embed_origins,
                      public_url=cfg.public_url)

    # ------------------------------------------------------------ máy đọc

    @app.get("/healthz")
    def healthz():
        with engine.connect() as conn:
            conn.execute(select(1))
        return {"status": "ok", "repo": repo.mode, "data": repo.data.exists()}

    # ------------------------------------------------------------ Release API cho web của nhóm (ADR 0019)

    app.include_router(api.router(SimpleNamespace(
        cfg=cfg, repo=repo, conn_dep=conn_dep, access=access, owner=owner, can_approve=can_approve,
        title_of=title_of, body_of=body_of)))

    @app.get("/api/yeu-cau/{rid}/xem-truoc")
    def api_preview(rid: int, me=Depends(me_dep), conn=Depends(conn_dep)):
        req = get_request(conn, me, rid)
        pv = preview(req)
        pv.pop("board", None)
        return pv

    return app


def title_of(req, pv):
    prog = req["program"].upper()
    if req.get("release"):
        return f"[Cổng web] Phát hành {prog} {req['release']['version']}"
    n = len(req["ops"])
    return f"[Cổng web] {prog}: {pv['lines'][0]}" if n == 1 and pv["lines"] else f"[Cổng web] {prog}: {n} thay đổi"


def body_of(req, pv):
    lines = [f"- {line}" for line in pv["lines"]]
    rep = pv.get("impact", {})
    st = rep.get("students", {"direct": [], "indirect": []})
    out = ["**Thay đổi**", "", *lines, "",
           f"Rủi ro: **{rep.get('risk', '?')}**" + (f" ({'; '.join(rep.get('reasons', []))})" if rep.get("reasons") else ""),
           (f"Sinh viên bị ảnh hưởng: {len(st['direct'])} trực tiếp, {len(st['indirect'])} gián tiếp. "
           f"Giảng viên liên quan: {len(pv.get('teachers', []))}.")]
    if req.get("reason"):
        out += ["", f"Lý do: {req['reason']}"]
    return "\n".join(out)


def send_mail(cfg, to, subject, text):
    if not cfg.smtp_host:
        raise HTTPException(503, "Chưa cấu hình gửi email (SMTP_HOST). Liên hệ quản trị.")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg.mail_from, to, subject
    msg.set_content(text)
    with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=20) as s:
        if cfg.smtp_starttls:
            s.starttls()
        if cfg.smtp_user:
            s.login(cfg.smtp_user, cfg.smtp_password)
        s.send_message(msg)


app = None


def get_app():
    """Cho uvicorn --factory: uvicorn app.main:get_app --factory"""
    cfg = Config()
    if cfg.secret_key == "dev-only-secret-change-me" and (cfg.repo_mode == "github" or not cfg.dev_login):
        raise SystemExit("Đặt PORTAL_SECRET (chuỗi ngẫu nhiên dài) trước khi chạy thật, ví dụ: openssl rand -hex 32")
    return create_app(cfg)
