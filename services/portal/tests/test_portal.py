"""Cổng web chạy trên một repo git tạm (LocalRepo): không cần GitHub, không cần mạng."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app
from app.repo import LocalRepo

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "curriculum" / "tools"
ADMIN = "son@truong.test"


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def env(tmp_path):
    repo = tmp_path / "repo"
    (repo / "curriculum").mkdir(parents=True)
    shutil.copytree(ROOT / "curriculum" / "data", repo / "curriculum" / "data")
    shutil.copy(ROOT / "curriculum" / "subscribers.yaml", repo / "curriculum" / "subscribers.yaml")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
    cfg = Config(database_url=f"sqlite:///{tmp_path / 'portal.db'}", admins=frozenset({ADMIN}), dev_login=True,
                 repo_mode="local", repo_path=repo, tools_dir=TOOLS, public_url="http://testserver")
    app = create_app(cfg, LocalRepo(repo, TOOLS))
    return app, repo


def login(app, email):
    c = TestClient(app)
    page = c.post("/dang-nhap", data={"email": email, "next": "/"}).text
    link = re.search(r'href="http://testserver(/xac-thuc\?[^"]+)"', page)[1].replace("&amp;", "&")
    assert c.get(link).status_code == 200
    return c


def setup_faculty(app):
    admin = login(app, ADMIN)
    admin.post("/admin/khoa", data={"action": "create", "slug": "cntt", "name": "Khoa CNTT"})
    admin.post("/admin/khoa", data={"action": "assign", "slug": "cntt", "program": "cs"})
    admin.post("/khoa/cntt/thanh-vien", data={"email": "soan@truong.test", "role": "editor"})
    admin.post("/khoa/cntt/thanh-vien", data={"email": "duyet@truong.test", "role": "approver"})
    return admin


def request_id(page):
    return int(re.search(r'/yeu-cau/(\d+)', page)[1])


def test_login_required_and_dev_link(env):
    app, _ = env
    c = TestClient(app)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/dang-nhap")
    assert c.get("/healthz").json()["status"] == "ok"
    c = login(app, "ai@truong.test")
    assert "Bạn chưa thuộc khoa nào" in c.get("/").text


def test_swap_preview_submit_approve_release(env):
    app, repo = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    board = editor.get("/nganh/cs").text
    assert "IT013IU" in board and "Kỳ 4" in board

    # Đổi chỗ hai môn: hợp lệ, rủi ro trung bình (IT017IU ở kỳ 6 cần cả hai)
    page = editor.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3, "swap": "IT089IU"}).text
    rid = request_id(page)
    pv = editor.get(f"/api/yeu-cau/{rid}/xem-truoc").json()
    assert pv["ok"] and not pv["errors"]
    assert pv["impact"]["risk"] == "trung bình"
    assert "IT017IU" in [d["course"] for d in pv["impact"]["downstream_courses"]]
    assert len(pv["impact"]["students"]["direct"]) >= 1

    editor.post(f"/yeu-cau/{rid}/phat-hanh", data={"enabled": "on", "version": ""})
    page = editor.post(f"/yeu-cau/{rid}/gui", data={"reason": "Cân bằng tải kỳ 3"}).text
    assert "Chờ duyệt" in page
    git_branches = subprocess.run(["git", "branch"], check=False, cwd=repo, capture_output=True, text=True).stdout
    assert f"cong-web/{rid}" in git_branches

    # Người soạn không tự duyệt được
    assert editor.post(f"/yeu-cau/{rid}/duyet").status_code == 403

    approver = login(app, "duyet@truong.test")
    assert f"#{rid}" in approver.get("/").text          # nằm trong "Chờ bạn duyệt"
    page = approver.post(f"/yeu-cau/{rid}/duyet").text
    assert "Đã phát hành" in page

    cs = yaml.safe_load((repo / "curriculum/data/programs/cs.yaml").read_text(encoding="utf-8"))
    term3 = next(t for t in cs["terms"] if t["term"] == 3)["courses"]
    assert "IT013IU" in term3 and "IT089IU" not in term3
    tags = subprocess.run(["git", "tag"], check=False, cwd=repo, capture_output=True, text=True).stdout.split()
    assert f"cs-{cs['version']}" in tags
    log = subprocess.run(["git", "log", "-1", "--format=%B", "HEAD^2"], check=False, cwd=repo, capture_output=True, text=True).stdout
    assert "Requested-by: soan@truong.test" in log


def test_invalid_move_blocked_with_hint(env):
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    page = editor.post("/nganh/cs/chuyen", data={"course": "IT079IU", "term": 8}).text
    rid = request_id(page)
    pv = editor.get(f"/api/yeu-cau/{rid}/xem-truoc").json()
    assert not pv["ok"]
    rules = {e["rule"] for e in pv["errors"]}
    assert "term-credits" in rules
    assert all(e["hint"] for e in pv["errors"] if e["rule"] == "term-credits")
    page = editor.post(f"/yeu-cau/{rid}/gui", data={"reason": ""}).text
    assert "còn lỗi" in page


def test_bad_course_rejected_immediately(env):
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    page = editor.post("/nganh/cs/chuyen", data={"course": "XX999IU", "term": 3}).text
    assert "Chưa chuyển được" in page and "không có trong catalog" in page


def test_edit_syllabus_and_reject_back_to_draft(env):
    app, repo = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    page = editor.post("/nganh/cs/mon/IT013IU", data={"description": "Mô tả mới cho môn cấu trúc dữ liệu.",
                                                      "reading": "Sách A\nSách B"}).text
    rid = request_id(page)
    pv = editor.get(f"/api/yeu-cau/{rid}/xem-truoc").json()
    assert pv["ok"] and len(pv["lines"]) == 2
    editor.post(f"/yeu-cau/{rid}/gui", data={"reason": "Cập nhật đề cương"})
    approver = login(app, "duyet@truong.test")
    page = approver.post(f"/yeu-cau/{rid}/tra-lai", data={"note": "Thiếu tài liệu chính"}).text
    assert "Thiếu tài liệu chính" in page and "Đang soạn" in page
    branches = subprocess.run(["git", "branch"], check=False, cwd=repo, capture_output=True, text=True).stdout
    assert f"cong-web/{rid}" not in branches


def test_faculty_isolation_and_self_signup(env):
    app, _ = env
    admin = setup_faculty(app)
    outsider = login(app, "sinhhoc@truong.test")
    assert outsider.get("/nganh/cs").status_code == 403
    assert outsider.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3}).status_code == 403
    outsider.post("/dang-ky-khoa", data={"slug": "cnsh", "name": "Khoa Công nghệ Sinh học", "note": "ngành BT"})
    assert "chờ quản trị duyệt" in outsider.get("/").text
    admin.post("/admin/khoa", data={"action": "approve", "slug": "cnsh"})
    admin.post("/admin/khoa", data={"action": "assign", "slug": "cnsh", "program": "ds"})
    outsider = login(app, "sinhhoc@truong.test")
    assert outsider.get("/nganh/ds").status_code == 200
    assert outsider.get("/nganh/cs").status_code == 403
    # Người đăng ký trở thành người duyệt và tự mời đồng nghiệp
    outsider.post("/khoa/cnsh/thanh-vien", data={"email": "gv@truong.test", "role": "editor"})
    assert "gv@truong.test" in outsider.get("/khoa/cnsh").text
    # Không cấp quyền được ở khoa khác
    assert outsider.post("/khoa/cntt/thanh-vien", data={"email": "x@truong.test", "role": "approver"}).status_code == 403


def test_release_version_must_increase(env):
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    page = editor.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3, "swap": "IT089IU"}).text
    rid = request_id(page)
    page = editor.post(f"/yeu-cau/{rid}/phat-hanh", data={"enabled": "on", "version": "2020.1"}).text
    assert "phải lớn hơn" in page


def test_local_ci_survives_windows_console_encoding(env, monkeypatch):
    """Windows: tiến trình con in ra pipe bằng cp1252 thì chết khi in "lỗi"/"cảnh báo". Mô phỏng bằng
    PYTHONIOENCODING=cp1252; kiểm tra tự động vẫn phải đạt với dữ liệu đúng."""
    _, repo = env
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    git(repo, "branch", "yeu-cau/1")
    local = LocalRepo(repo, TOOLS)
    st = local.status({"ref": "yeu-cau/1", "status": "pending"})
    assert st["ci"] == "success" and "error" not in st


def test_local_ci_failure_shows_reason(env):
    _, repo = env
    git(repo, "checkout", "-q", "-b", "yeu-cau/2")
    cs = repo / "curriculum" / "data" / "programs" / "cs.yaml"
    data = yaml.safe_load(cs.read_text(encoding="utf-8"))
    data["terms"][0]["courses"] += data["terms"][1]["courses"]          # kỳ 1 quá nhiều tín chỉ
    cs.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "hỏng")
    git(repo, "checkout", "-q", "main")
    st = LocalRepo(repo, TOOLS).status({"ref": "yeu-cau/2", "status": "pending"})
    assert st["ci"] == "failure"
    assert st["error"].startswith("[LỖI]") and "cs.yaml" in st["error"]


def test_ux_home_todo_board_and_course_place(env):
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    home = editor.get("/").text
    assert "Việc cần làm" in home and "Tạo thay đổi" in home
    r = editor.get("/tao-thay-doi?nganh=cs", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/nganh/cs"
    board = editor.get("/nganh/cs").text
    assert 'id="board-data"' in board and "/14–24 TC" in board and "Giao diện mẫu" not in board
    course = editor.get("/nganh/cs/mon/IT013IU").text
    assert "Phải học trước" in course and "IT069IU" in course and "Chuyển sang kỳ" in course


def test_syllabus_preview_step_creates_nothing_until_confirmed(env):
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    form = {"assessment": "Giữa kỳ 30%, cuối kỳ 40%, thực hành 30%", "step": "xem"}
    page = editor.post("/nganh/cs/mon/IT013IU", data=form).text
    assert "Xem lại 1 mục bạn đã sửa" in page and "Giữa kỳ 30%" in page and 'class="del"' in page
    assert "/yeu-cau/" not in editor.get("/nganh/cs").text          # bước xem trước không tạo yêu cầu
    form.pop("step")
    page = editor.post("/nganh/cs/mon/IT013IU", data=form).text
    assert "Đã thêm 1 mục sửa của IT013IU" in page


def test_submit_needs_reason_and_carries_release_choice(env):
    app, _ = env
    setup_faculty(app)
    editor = login(app, "soan@truong.test")
    rid = request_id(editor.post("/nganh/cs/chuyen", data={"course": "IT013IU", "term": 3, "swap": "IT089IU"}).text)
    page = editor.post(f"/yeu-cau/{rid}/gui", data={"release_form": "1", "enabled": "on", "version": "", "reason": " "}).text
    assert "Ghi lý do thay đổi" in page and "Đang soạn" in page
    page = editor.post(f"/yeu-cau/{rid}/gui", data={"release_form": "1", "enabled": "on", "version": "",
                                                     "reason": "Cân bằng tải kỳ 3"}).text
    assert "Chờ duyệt" in page and "Khi duyệt sẽ phát hành" in page


def test_demo_members_from_env_not_code():
    """Thành viên demo đọc từ PORTAL_DEMO_MEMBERS, không có email nào viết sẵn trong code."""
    from app import seed
    assert seed.demo_members("") == []
    assert seed.demo_members(" A@Truong.test:editor , b@truong.test:Approver,") == [
        ("a@truong.test", "editor"), ("b@truong.test", "approver")]
    for bad in ("a@truong.test", "a@truong.test:admin", "khong-phai-email:editor"):
        with pytest.raises(SystemExit):
            seed.demo_members(bad)


def test_login_placeholder_follows_allowed_domain(tmp_path):
    cfg = Config(database_url=f"sqlite:///{tmp_path / 'p.db'}", dev_login=True, repo_mode="local",
                 repo_path=tmp_path, tools_dir=TOOLS, email_domains=frozenset({"khoa.test"}))
    assert 'placeholder="ten@khoa.test"' in TestClient(create_app(cfg, LocalRepo(tmp_path, TOOLS))).get("/dang-nhap").text
