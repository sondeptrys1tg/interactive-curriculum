"""Nơi lưu dữ liệu chương trình: một repo Git. Người dùng cổng web không cần biết tới nó.

LocalRepo   repo git trên máy chủ cổng web. Dùng để thử và trong CI: "PR" là một nhánh, "CI" là validate.py,
            "merge" là git merge, và gắn tag <ngành>-<version> giống workflow curriculum-autotag.yml.
GitHubRepo  như trên nhưng đẩy nhánh lên GitHub, mở Pull Request thật, đọc check ci-ok và merge qua API.
            Sau merge, các workflow sẵn có (auto-tag, publish, thông báo) chạy như khi người dùng GitHub làm tay.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import httpx

BOT = ["-c", "user.name=Cong web curriculum", "-c", "user.email=portal@curriculum.local"]


class RepoError(Exception):
    pass


def git(repo, *args, check=True):
    out = subprocess.run(["git", *args], check=False, cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if check and out.returncode != 0:
        msg = re.sub(r"x-access-token:[^@\s]+@", "x-access-token:***@", out.stderr.strip() or out.stdout.strip())
        raise RepoError(f"git {args[0]}: {msg}")
    return out.stdout.strip()


def version_of(text):
    m = re.search(r'^version:\s*"?([^"\s]+)"?', text, re.MULTILINE)
    return m[1] if m else None


def run_validate(tools_dir, data_dir):
    """Chạy validate.py ở tiến trình con. Ép UTF-8 cho tiến trình con: trên Windows, khi stdout là pipe, Python dùng
    bảng mã của máy (cp1252) và chết với UnicodeEncodeError ngay khi in chữ Việt ("lỗi", "cảnh báo"), làm kiểm tra
    tự động báo "không đạt" dù dữ liệu không có lỗi nào."""
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(Path(tools_dir) / "validate.py"), "--data", str(data_dir)],
                          check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def failure_reason(run):
    """Một dòng giải thích vì sao kiểm tra không đạt, để hiện ngay cạnh chữ "không đạt" thay vì bắt người dùng đoán."""
    lines = [ln.strip() for ln in (run.stdout or "").splitlines() if ln.startswith("[LỖI]")]
    if lines:
        return "; ".join(lines[:3]) + (f" (và {len(lines) - 3} lỗi khác)" if len(lines) > 3 else "")
    tail = [ln.strip() for ln in ((run.stderr or "") + (run.stdout or "")).splitlines() if ln.strip()]
    return f"validate.py thoát với mã {run.returncode}: " + (tail[-1] if tail else "không có thông báo")[:300]


class LocalRepo:
    mode = "local"

    def __init__(self, path, tools_dir):
        self.path = Path(path)
        self.tools_dir = Path(tools_dir)
        self.lock = threading.Lock()

    @property
    def data(self):
        return self.path / "curriculum" / "data"

    @property
    def subscribers(self):
        return self.path / "curriculum" / "subscribers.yaml"

    def refresh(self):
        pass

    def tags(self):
        return set(git(self.path, "tag", "-l").split())

    def branch(self, req):
        return f"cong-web/{req['id']}"

    def _commit(self, req, title, body, files):
        branch = self.branch(req)
        tmp = Path(tempfile.mkdtemp(prefix="portal-wt-"))
        try:
            git(self.path, "worktree", "add", "-q", "-B", branch, str(tmp), self.main_ref())
            for rel, content in files.items():
                target = tmp / "curriculum" / "data" / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            git(tmp, "add", "curriculum/data")
            message = f"{title}\n\n{body}\n\nRequested-by: {req['author']}\nPortal-request: {req['id']}"
            git(tmp, *BOT, "commit", "-q", "-m", message)
            return branch, tmp
        except Exception:
            self._drop_worktree(tmp)
            raise

    def _drop_worktree(self, tmp):
        git(self.path, "worktree", "remove", "--force", str(tmp), check=False)
        shutil.rmtree(tmp, ignore_errors=True)

    def main_ref(self):
        return "main"

    def propose(self, req, title, body, files):
        with self.lock:
            branch, tmp = self._commit(req, title, body, files)
            self._drop_worktree(tmp)
        return branch, None

    def status(self, req):
        branch = req["ref"]
        exists = git(self.path, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False)
        merged = req["status"] == "merged"
        if not exists:
            return {"ci": "unknown", "merged": merged, "open": False}
        tmp = Path(tempfile.mkdtemp(prefix="portal-ci-"))
        try:
            git(self.path, "worktree", "add", "-q", "--detach", str(tmp), branch)
            run = run_validate(self.tools_dir, tmp / "curriculum" / "data")
            ci = "success" if run.returncode == 0 else "failure"
        finally:
            self._drop_worktree(tmp)
        out = {"ci": ci, "merged": merged, "open": not merged}
        if ci == "failure":
            out["error"] = failure_reason(run)
        return out

    def merge(self, req, title):
        with self.lock:
            if self.status(req)["ci"] != "success":
                raise RepoError("Kiểm tra tự động chưa đạt nên chưa phát hành được.")
            before = self._versions()
            git(self.path, *BOT, "merge", "-q", "--no-ff", "-m", title, req["ref"])
            tags = []
            for slug, version in self._versions().items():
                if before.get(slug) != version:
                    tag = f"{slug}-{version}"
                    if tag not in self.tags():
                        git(self.path, *BOT, "tag", tag)
                        tags.append(tag)
            git(self.path, "branch", "-q", "-D", req["ref"], check=False)
        return {"tags": tags}

    def close(self, req):
        with self.lock:
            git(self.path, "branch", "-q", "-D", req["ref"], check=False)

    def _versions(self):
        out = {}
        for p in (self.data / "programs").glob("*.yaml"):
            out[p.stem] = version_of(p.read_text(encoding="utf-8"))
        return out


class GitHubRepo(LocalRepo):
    """Bản sao repo GitHub trên máy cổng web, luôn kéo main mới nhất trước khi đọc."""
    mode = "github"

    def __init__(self, path, tools_dir, repo, token, api="https://api.github.com", required_check="ci-ok"):
        super().__init__(path, tools_dir)
        if not repo or not token:
            raise RepoError("Chế độ github cần PORTAL_GITHUB_REPO và PORTAL_GITHUB_TOKEN.")
        self.repo, self.token, self.check = repo, token, required_check
        self.http = httpx.Client(base_url=api, timeout=20, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "curriculum-portal"})
        self._remote = f"https://x-access-token:{token}@github.com/{repo}.git"
        if not (self.path / ".git").exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            out = subprocess.run(["git", "clone", "-q", "--filter=blob:none", self._remote, str(self.path)],
                                 check=False, capture_output=True, text=True,
                                 env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
            if out.returncode != 0:   # không đưa lệnh (có token) vào thông báo lỗi
                raise RepoError(f"Không clone được {repo}: {out.stderr.replace(token, '***').strip()}")

    def main_ref(self):
        return "origin/main"

    def refresh(self):
        with self.lock:
            git(self.path, "fetch", "-q", "--tags", "--force", self._remote, "+refs/heads/main:refs/remotes/origin/main")
            git(self.path, "checkout", "-q", "--detach", "origin/main")

    def _api(self, method, url, **kw):
        r = self.http.request(method, f"/repos/{self.repo}{url}", **kw)
        if r.status_code >= 400:
            msg = r.json().get("message", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text
            raise RepoError(f"GitHub {r.status_code}: {msg}")
        return r.json() if r.content else {}

    def propose(self, req, title, body, files):
        self.refresh()
        with self.lock:
            branch, tmp = self._commit(req, title, body, files)
            try:
                git(tmp, "push", "-q", "--force", self._remote, f"HEAD:refs/heads/{branch}")
            finally:
                self._drop_worktree(tmp)
        pr_body = (f"{body}\n\n---\nYêu cầu #{req['id']} tạo từ cổng web bởi **{req['author']}**. "
                   "Đừng merge tay: người duyệt bấm phát hành trên cổng web.")
        if req.get("ref"):
            pr = self._api("PATCH", f"/pulls/{req['ref']}", json={"title": title, "body": pr_body, "state": "open"})
        else:
            pr = self._api("POST", "/pulls", json={"title": title, "body": pr_body, "head": branch, "base": "main"})
        return str(pr["number"]), pr["html_url"]

    def status(self, req):
        pr = self._api("GET", f"/pulls/{req['ref']}")
        runs = self._api("GET", f"/commits/{pr['head']['sha']}/check-runs", params={"check_name": self.check})
        ci = "pending"
        if runs.get("check_runs"):
            run = runs["check_runs"][0]
            if run["status"] == "completed":
                ci = "success" if run["conclusion"] in ("success", "neutral", "skipped") else "failure"
        return {"ci": ci, "merged": pr["merged"], "open": pr["state"] == "open"}

    def merge(self, req, title):
        if self.status(req)["ci"] != "success":
            raise RepoError("Kiểm tra tự động (ci-ok) chưa xanh nên chưa phát hành được. Đợi vài phút rồi thử lại.")
        self._api("PUT", f"/pulls/{req['ref']}/merge", json={"merge_method": "merge", "commit_title": title})
        self._api("DELETE", f"/git/refs/heads/{self.branch(req)}")
        # Gắn tag và publish do workflow curriculum-autotag.yml làm khi main thay đổi.
        return {"tags": []}

    def close(self, req):
        self._api("PATCH", f"/pulls/{req['ref']}", json={"state": "closed"})
        try:
            self._api("DELETE", f"/git/refs/heads/{self.branch(req)}")
        except RepoError:
            pass


def make_repo(cfg):
    if cfg.repo_mode == "github":
        return GitHubRepo(cfg.repo_path, cfg.tools_dir, cfg.github_repo, cfg.github_token, cfg.github_api, cfg.required_check)
    if not (cfg.repo_path / ".git").exists():
        raise RepoError(f"PORTAL_REPO={cfg.repo_path} không phải repo git.")
    return LocalRepo(cfg.repo_path, cfg.tools_dir)
