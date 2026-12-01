"""GitHubRepo nói chuyện với API GitHub giả (httpx.MockTransport): mở PR, chờ ci-ok, merge, đóng."""
import json
import subprocess

import httpx
import pytest

from app.repo import GitHubRepo, RepoError

TOKEN = "ghp_secret_should_not_leak"


def git(repo, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True, capture_output=True)


class FakeGitHub:
    def __init__(self):
        self.calls, self.ci, self.merged, self.state = [], None, False, "open"

    def __call__(self, request):
        path, method = request.url.path.removeprefix("/repos/o/r"), request.method
        self.calls.append((method, path))
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if method == "POST" and path == "/pulls":
            body = json.loads(request.content)
            assert body["head"] == "cong-web/7" and body["base"] == "main"
            return httpx.Response(201, json={"number": 42, "html_url": "https://github.com/o/r/pull/42"})
        if method == "GET" and path == "/pulls/42":
            return httpx.Response(200, json={"head": {"sha": "abc"}, "merged": self.merged, "state": self.state})
        if method == "GET" and path == "/commits/abc/check-runs":
            assert request.url.params["check_name"] == "ci-ok"
            runs = [] if self.ci is None else [{"status": "completed", "conclusion": self.ci}]
            return httpx.Response(200, json={"check_runs": runs})
        if method == "PUT" and path == "/pulls/42/merge":
            self.merged = True
            return httpx.Response(200, json={"merged": True})
        if method == "PATCH" and path == "/pulls/42":
            self.state = json.loads(request.content).get("state", self.state)
            return httpx.Response(200, json={"number": 42, "html_url": "https://github.com/o/r/pull/42"})
        if method == "DELETE" and path == "/git/refs/heads/cong-web/7":
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def gh(tmp_path, monkeypatch):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    work = tmp_path / "work"
    (work / "curriculum" / "data").mkdir(parents=True)
    (work / "curriculum" / "data" / "x.yaml").write_text("a: 1\n")
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "init")
    git(work, "push", "-q", str(remote), "main")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    fake = FakeGitHub()
    repo = GitHubRepo(clone, tmp_path, "o/r", TOKEN)
    repo._remote = str(remote)   # đẩy vào remote cục bộ thay vì github.com
    repo.http = httpx.Client(base_url="https://api.github.test", transport=httpx.MockTransport(fake),
                             headers={"Authorization": f"Bearer {TOKEN}"})
    return repo, fake, remote


def test_propose_wait_for_ci_then_merge(gh):
    repo, fake, remote = gh
    req = {"id": 7, "author": "soan@hcmiu.edu.vn", "ref": None, "status": "submitted"}
    ref, url = repo.propose(req, "Đổi kỳ IT013IU", "Chi tiết", {"x.yaml": "a: 2\n"})
    assert (ref, url) == ("42", "https://github.com/o/r/pull/42")
    log = subprocess.run(["git", "log", "-1", "--format=%B", "cong-web/7"], check=True, cwd=remote, capture_output=True, text=True).stdout
    assert "Requested-by: soan@hcmiu.edu.vn" in log and "Portal-request: 7" in log

    req["ref"] = ref
    assert repo.status(req)["ci"] == "pending"
    with pytest.raises(RepoError, match="ci-ok"):
        repo.merge(req, "t")
    fake.ci = "failure"
    with pytest.raises(RepoError):
        repo.merge(req, "t")
    assert ("PUT", "/pulls/42/merge") not in fake.calls
    fake.ci = "success"
    repo.merge(req, "t")
    assert ("PUT", "/pulls/42/merge") in fake.calls and ("DELETE", "/git/refs/heads/cong-web/7") in fake.calls


def test_close_and_token_not_leaked(gh):
    repo, fake, _ = gh
    req = {"id": 7, "author": "a@b", "ref": "42", "status": "submitted"}
    repo.close(req)
    assert fake.state == "closed"
    repo._remote = f"https://x-access-token:{TOKEN}@127.0.0.1:9/o/r.git"
    with pytest.raises(RepoError) as e:
        repo.refresh()
    assert TOKEN not in str(e.value)
