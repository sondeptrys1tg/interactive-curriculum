"""Release API /v1: điểm ghép giữa web của nhóm (giao diện kéo thả, Dev làm) và phần phát hành (DevOps).

Web lo giao diện và đăng nhập người dùng; API này lo phần sau khi người dùng đã kéo thả xong: xem trước (lỗi kèm
gợi ý, rủi ro, bao nhiêu người bị ảnh hưởng), gửi duyệt (mở PR, CI chạy), duyệt bốn mắt, trả lại và theo dõi trạng
thái. Dữ liệu và luật vẫn một chỗ: cùng curriculum/tools, cùng bảng requests, cùng repo như trang kéo thả mẫu của cổng.

Xác thực máy với máy: web gửi `Authorization: Bearer <RELEASE_API_TOKEN>` (bí mật chung, chỉ máy chủ web giữ, không bao
giờ xuống trình duyệt) và `X-User-Email` của người đang thao tác (web đã đăng nhập họ). Quyền soạn/duyệt vẫn tính theo
vai trò của email đó ở từng khoa trong cổng. Không đặt RELEASE_API_TOKEN thì cả /v1 tắt (503).

Hợp đồng: contracts/release-api.yaml. Đổi API = sửa hợp đồng trong cùng PR (test so khớp hai bên). Xem ADR 0019.
"""
import hmac
import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi import Path as PathParam
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, select

from . import curriculum as cur
from . import db
from .repo import RepoError

# Số yêu cầu vượt kiểu số nguyên của CSDL làm SQLite/Postgres báo lỗi 500 (Schemathesis tìm ra), nên chặn từ cửa.
MAX_ID = 2**31 - 1
CODE = r"^[A-Za-z]{2,4}\d{3,4}[A-Za-z]{0,3}$"


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["move"]
    course: str = Field(pattern=CODE)
    term: int = Field(ge=1, le=20)
    swap: str | None = Field(None, pattern=CODE)


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["edit"]
    course: str = Field(pattern=CODE)
    field: Literal["description", "objectives", "outcomes", "topics", "assessment", "reading"]
    value: Annotated[str, Field(min_length=1, max_length=5000)] | Annotated[
        list[Annotated[str, Field(min_length=1, max_length=1000)]], Field(min_length=1, max_length=50)]
    official: bool = False


Change = Annotated[Move | Edit, Field(discriminator="type")]


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=r"^\d{4}\.\d{1,3}$")


class ChangeSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    program: str = Field(pattern=r"^[a-z][a-z0-9-]{0,19}$")
    changes: list[Change] = Field(default_factory=list, max_length=50)
    release: Release | None = None


class NewRequest(ChangeSet):
    reason: str = Field("", max_length=1000)


class RejectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field("", max_length=1000)


def to_ops(changes):
    """Thay đổi từ web -> thao tác của cổng (cùng dạng với trang kéo thả mẫu, lưu trong requests.ops)."""
    ops = []
    for ch in changes:
        if ch.type == "move":
            op = {"type": "move", "course": ch.course.upper(), "term": ch.term}
            if ch.swap:
                op["swap"] = ch.swap.upper()
        else:
            value = [" ".join(x.split()) for x in ch.value] if isinstance(ch.value, list) else " ".join(ch.value.split())
            op = {"type": "edit", "course": ch.course.upper(), "field": ch.field, "value": value, "official": ch.official}
        ops.append(op)
    return ops


def to_changes(ops):
    out = []
    for op in ops or []:
        if op.get("type") == "move":
            out.append({"type": "move", "course": op["course"], "term": op["term"], "swap": op.get("swap") or None})
        else:
            out.append({"type": "edit", "course": op["course"], "field": op["field"], "value": op["value"],
                        "official": bool(op.get("official"))})
    return out


@lru_cache(maxsize=1)
def contract():
    """Hợp đồng viết tay là nguồn sự thật cho /v1/docs (không sinh từ code, để web đọc đúng cái hai bên đã chốt)."""
    for base in Path(__file__).resolve().parents:
        path = base / "contracts" / "release-api.yaml"
        if path.exists():
            return yaml.safe_load(path.read_text(encoding="utf-8"))
    return None


def router(ctx):
    """ctx: cfg, repo, conn_dep, access, owner, can_approve, title_of, body_of (lấy từ create_app)."""
    cfg, repo = ctx.cfg, ctx.repo
    api = APIRouter(prefix="/v1", tags=["release"])

    # ------------------------------------------------------------ xác thực

    def caller(authorization: str = Header(""), x_user_email: str = Header(""), conn=Depends(ctx.conn_dep)):
        if not cfg.release_api_token:
            raise HTTPException(503, "Release API chưa bật: quản trị đặt RELEASE_API_TOKEN cho cổng web.")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.strip().encode(), cfg.release_api_token.encode()):
            raise HTTPException(401, "Sai hoặc thiếu token của web (Authorization: Bearer ...).")
        email = x_user_email.strip().lower()
        local, at, domain = email.partition("@")
        if not (local and at and "." in domain) or len(email) > 200 or any(ch.isspace() for ch in email):
            raise HTTPException(401, "Thiếu X-User-Email của người đang thao tác (web phải đăng nhập họ trước).")
        if cfg.email_domains and domain not in cfg.email_domains:
            raise HTTPException(403, "Email này không thuộc tên miền được phép.")
        return ctx.access(conn, email)

    def program_of(conn, me, slug):
        fac = ctx.owner(conn, slug)
        if fac is None:
            raise HTTPException(404, f"Ngành {slug} chưa thuộc khoa nào trên cổng.")
        if not (me["admin"] or fac in me["roles"]):
            raise HTTPException(403, "Bạn không có quyền với ngành này.")
        return fac

    def load_request(conn, me, rid):
        row = conn.execute(select(db.requests).where(db.requests.c.id == rid)).mappings().first()
        if not row or not (me["admin"] or row["faculty"] in me["roles"]):
            raise HTTPException(404, "Không tìm thấy yêu cầu.")
        return dict(row)

    # ------------------------------------------------------------ định dạng trả về

    def preview_out(slug, ops, release):
        if release and f"{slug}-{release['version']}" in repo.tags():
            return {"program": slug, "ok": False, "applied": False,
                    "error": f"Phiên bản {release['version']} đã phát hành trước đây. Chọn số lớn hơn.",
                    "lines": [], "errors": [], "warnings": [], "risk": None, "reasons": [], "affected": None, "board": None}, None
        pv = cur.preview(cfg.tools_dir, repo.data, repo.subscribers, slug, ops, release)
        out = {"program": slug, "ok": pv["ok"], "applied": pv["applied"], "error": pv["error"], "lines": pv["lines"],
               "errors": pv["errors"], "warnings": pv["warnings"], "risk": None, "reasons": [], "affected": None,
               "board": pv.get("board")}
        if pv["applied"]:
            rep = pv["impact"]
            st = rep["students"]
            # Chỉ trả số người, không trả mã sinh viên: web hiển thị cho người soạn, không cần biết là ai.
            out.update(risk=rep["risk"], reasons=rep["reasons"], affected={
                "students_direct": len(st["direct"]), "students_indirect": len(st["indirect"]),
                "teachers": len(pv["teachers"]), "courses": rep["affected_courses"],
                "downstream_courses": [d["course"] for d in rep["downstream_courses"]]})
        return out, pv

    def iso(t):
        return t.isoformat() if t else None

    def request_out(conn, row, detail=False):
        rel = row.get("release")
        out = {"id": row["id"], "program": row["program"], "faculty": row["faculty"], "status": row["status"],
               "author": row["author"], "reason": row.get("reason") or "", "changes": to_changes(row["ops"]),
               "release": rel, "release_tag": f"{row['program']}-{rel['version']}" if rel and row["status"] == "merged" else None,
               "pr": {"ref": row["ref"], "url": row.get("url")} if row.get("ref") else None,
               "reviewer": row.get("reviewer"), "review_note": row.get("review_note") or "",
               "created_at": iso(row.get("created_at")), "updated_at": iso(row.get("updated_at"))}
        if detail:
            out["checks"] = None
            if row["status"] == "submitted" and row.get("ref"):
                try:
                    st = repo.status(row)
                    out["checks"] = {"ci": st["ci"], "error": st.get("error", "")}
                except RepoError as e:
                    out["checks"] = {"ci": "unknown", "error": str(e)}
            hist = conn.execute(select(db.audit).where(db.audit.c.detail.like(f"#{row['id']} %"))
                                .order_by(db.audit.c.id)).mappings().all()
            out["history"] = [{"at": iso(h["at"]), "actor": h["actor"], "action": h["action"], "detail": h["detail"]}
                              for h in hist]
        return out

    # ------------------------------------------------------------ ngành

    @api.get("/programs")
    def list_programs(me=Depends(caller), conn=Depends(ctx.conn_dep)):
        rows = conn.execute(select(db.faculty_programs.c.program, db.faculty_programs.c.faculty)
                            .join(db.faculties, db.faculties.c.slug == db.faculty_programs.c.faculty)
                            .where(db.faculties.c.status == "active")).all()
        repo.refresh()
        items = []
        for slug, fac in sorted(rows):
            if not (me["admin"] or fac in me["roles"]):
                continue
            try:
                prog = cur.program(repo.data, slug)
            except cur.OpError:
                continue
            items.append({"program": slug, "name": prog.get("name", ""), "version": str(prog["version"]), "faculty": fac,
                          "role": "admin" if me["admin"] else me["roles"][fac], "can_approve": ctx.can_approve(me, fac)})
        return {"items": items}

    @api.get("/programs/{program}")
    def get_program(program: str, me=Depends(caller), conn=Depends(ctx.conn_dep)):
        fac = program_of(conn, me, program)
        repo.refresh()
        try:
            board = cur.board(repo.data, program)
        except cur.OpError as e:
            raise HTTPException(404, str(e)) from e
        pending = conn.execute(select(db.requests.c.id).where(and_(db.requests.c.program == program,
                                                                   db.requests.c.status == "submitted"))).scalars().all()
        return {"program": program, "faculty": fac, "next_version": cur.next_version(board["version"]),
                "pending_requests": list(pending), "board": board}

    # ------------------------------------------------------------ xem trước, gửi duyệt

    @api.post("/changes/preview")
    def preview(body: ChangeSet, me=Depends(caller), conn=Depends(ctx.conn_dep)):
        program_of(conn, me, body.program)
        repo.refresh()
        out, _ = preview_out(body.program, to_ops(body.changes), body.release.model_dump() if body.release else None)
        return out

    @api.post("/requests", status_code=201)
    def create_request(body: NewRequest, response: Response, me=Depends(caller), conn=Depends(ctx.conn_dep)):
        fac = program_of(conn, me, body.program)
        ops, release = to_ops(body.changes), body.release.model_dump() if body.release else None
        # Gửi lại đúng bộ thay đổi đang chờ duyệt (web bấm hai lần, mạng chập chờn) trả về yêu cầu cũ, không mở PR thứ hai.
        same = conn.execute(select(db.requests).where(and_(
            db.requests.c.program == body.program, db.requests.c.author == me["email"],
            db.requests.c.status == "submitted"))).mappings().all()
        for row in same:
            if json.dumps(row["ops"], sort_keys=True) == json.dumps(ops, sort_keys=True) and row["release"] == release:
                response.status_code = 200
                return request_out(conn, dict(row))
        repo.refresh()
        out, pv = preview_out(body.program, ops, release)
        if not out["ok"]:
            return JSONResponse({"detail": "Thay đổi còn lỗi hoặc chưa có thay đổi nào, chưa gửi duyệt được.",
                                 "preview": out}, status_code=422)
        rid = conn.execute(db.requests.insert().values(
            faculty=fac, program=body.program, author=me["email"], ops=ops, release=release, reason=body.reason.strip(),
            status="draft", created_at=db.now(), updated_at=db.now())).inserted_primary_key[0]
        req = dict(conn.execute(select(db.requests).where(db.requests.c.id == rid)).mappings().first())
        title = ctx.title_of(req, pv)
        try:
            files = cur.files_after(cfg.tools_dir, repo.data, body.program, ops, release)
            ref, url = repo.propose(req, title, ctx.body_of(req, pv), files)
        except (RepoError, cur.OpError) as e:
            # Lỗi thì cả giao dịch hoàn tác: không để lại yêu cầu treo; web gọi lại sau là được.
            raise HTTPException(502, f"Không mở được yêu cầu duyệt trên kho dữ liệu: {e}") from e
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(
            status="submitted", ref=ref, url=url, updated_at=db.now()))
        db.log(conn, me["email"], "submit", f"#{rid} gửi duyệt qua Release API: {title}", fac)
        response.headers["Location"] = f"/v1/requests/{rid}"
        return request_out(conn, {**req, "status": "submitted", "ref": ref, "url": url})

    # ------------------------------------------------------------ theo dõi, duyệt, trả lại

    @api.get("/requests")
    def list_requests(program: str | None = Query(None, max_length=20),
                      status: Literal["draft", "submitted", "merged", "rejected", "closed"] | None = None,
                      limit: int = Query(50, ge=1, le=200), me=Depends(caller), conn=Depends(ctx.conn_dep)):
        q = select(db.requests).order_by(db.requests.c.id.desc())
        if program:
            q = q.where(db.requests.c.program == program)
        if status:
            q = q.where(db.requests.c.status == status)
        rows = [dict(r) for r in conn.execute(q.limit(500)).mappings() if me["admin"] or r["faculty"] in me["roles"]]
        return {"items": [request_out(conn, r) for r in rows[:limit]]}

    @api.get("/requests/{id}")
    def get_request(rid: int = PathParam(alias="id", ge=1, le=MAX_ID), me=Depends(caller), conn=Depends(ctx.conn_dep)):
        return request_out(conn, load_request(conn, me, rid), detail=True)

    @api.post("/requests/{id}/approve")
    def approve(rid: int = PathParam(alias="id", ge=1, le=MAX_ID), me=Depends(caller), conn=Depends(ctx.conn_dep)):
        req = load_request(conn, me, rid)
        if not ctx.can_approve(me, req["faculty"]):
            raise HTTPException(403, "Bạn không có quyền duyệt của khoa này.")
        if req["author"] == me["email"] and not cfg.allow_self_approve:
            raise HTTPException(403, "Người soạn không tự duyệt yêu cầu của mình. Nhờ một người duyệt khác trong khoa.")
        if req["status"] != "submitted":
            raise HTTPException(409, "Yêu cầu không ở trạng thái chờ duyệt.")
        repo.refresh()
        pv = cur.preview(cfg.tools_dir, repo.data, repo.subscribers, req["program"], req["ops"], req.get("release"))
        try:
            result = repo.merge(req, ctx.title_of(req, pv) if pv["applied"] else f"Yêu cầu #{rid}")
        except RepoError as e:
            raise HTTPException(409, f"Chưa phát hành được: {e}") from e
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(
            status="merged", reviewer=me["email"], updated_at=db.now()))
        tags = ", ".join(result.get("tags", []))
        db.log(conn, me["email"], "approve", f"#{rid} duyệt và phát hành qua Release API" + (f" (tag {tags})" if tags else ""),
               req["faculty"])
        return request_out(conn, load_request(conn, me, rid), detail=True)

    @api.post("/requests/{id}/reject")
    def reject(rid: int = PathParam(alias="id", ge=1, le=MAX_ID), body: RejectBody | None = None, me=Depends(caller), conn=Depends(ctx.conn_dep)):
        req = load_request(conn, me, rid)
        withdraw = req["author"] == me["email"]
        if not (withdraw or ctx.can_approve(me, req["faculty"])):
            raise HTTPException(403, "Chỉ người soạn (rút lại) hoặc người duyệt của khoa (trả lại) làm được việc này.")
        if req["status"] != "submitted":
            raise HTTPException(409, "Yêu cầu không ở trạng thái chờ duyệt.")
        try:
            repo.close(req)
        except RepoError:
            pass  # PR không đóng được thì vẫn đánh dấu; người quản trị đóng tay sau, merge không xảy ra vì yêu cầu đã khóa
        note = (body.note if body else "").strip()
        values = {"status": "closed", "updated_at": db.now()} if withdraw else {
            "status": "rejected", "reviewer": me["email"], "review_note": note, "updated_at": db.now()}
        conn.execute(db.requests.update().where(db.requests.c.id == rid).values(**values))
        db.log(conn, me["email"], "withdraw" if withdraw else "reject",
               f"#{rid} " + ("rút lại qua Release API" if withdraw else f"trả lại qua Release API: {note}"), req["faculty"])
        return request_out(conn, load_request(conn, me, rid), detail=True)

    # ------------------------------------------------------------ tài liệu cho Dev

    @api.get("/openapi.json", include_in_schema=False)
    def openapi_json():
        spec = contract()
        if spec is None:
            raise HTTPException(404, "Không tìm thấy contracts/release-api.yaml cạnh cổng web.")
        return spec

    @api.get("/docs", include_in_schema=False, response_class=HTMLResponse)
    def docs():
        return get_swagger_ui_html(openapi_url="/v1/openapi.json", title="Release API")

    return api

