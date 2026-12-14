"""Cổng web có đúng hợp đồng contracts/release-api.yaml không (thứ web của nhóm sẽ dựa vào).

1. Đường dẫn + phương thức trong hợp đồng và trong code phải trùng nhau, không thừa không thiếu.
2. Đi trọn luồng web sẽ dùng (xem trước, gửi duyệt, xem trạng thái, duyệt, trả lại), mọi response phải khớp schema
   của hợp đồng ứng với mã trạng thái đó.
3. Schemathesis sinh dữ liệu ngẫu nhiên theo hợp đồng bắn vào từng endpoint: không được lỗi 500, mã trạng thái
   phải có trong hợp đồng, body phải khớp schema.
"""
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.config import Config
from app.main import create_app
from app.repo import LocalRepo
from tests.test_portal import ROOT, TOOLS, setup_faculty

schemathesis = pytest.importorskip("schemathesis")
from hypothesis import HealthCheck, settings
from schemathesis import checks as st_checks

CONTRACT = ROOT / "contracts" / "release-api.yaml"
SPEC = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
TOKEN = "contract-token"
H = {"Authorization": f"Bearer {TOKEN}", "X-User-Email": "soan@hcmiu.edu.vn"}
H_APPROVER = {**H, "X-User-Email": "duyet@hcmiu.edu.vn"}


def make_app(tmp: Path):
    repo = tmp / "repo"
    (repo / "curriculum").mkdir(parents=True)
    subprocess.run(["cp", "-r", str(ROOT / "curriculum" / "data"), str(repo / "curriculum" / "data")], check=True)
    subprocess.run(["cp", str(ROOT / "curriculum" / "subscribers.yaml"), str(repo / "curriculum")], check=True)
    for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "init"]):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=repo, check=True)
    cfg = Config(database_url=f"sqlite:///{tmp / 'portal.db'}", admins=frozenset({"son@hcmiu.edu.vn"}), dev_login=True,
                 repo_mode="local", repo_path=repo, tools_dir=TOOLS, public_url="http://testserver")
    app = create_app(replace(cfg, release_api_token=TOKEN), LocalRepo(repo, TOOLS))
    setup_faculty(app)
    return app


def check(resp, path, method):
    """Response phải có mã trạng thái nằm trong hợp đồng và body khớp schema của mã đó."""
    op = SPEC["paths"][path][method]
    code = str(resp.status_code)
    assert code in op["responses"], f"{method.upper()} {path}: mã {code} không có trong hợp đồng. Body: {resp.text[:300]}"
    res = op["responses"][code]
    if "$ref" in res:
        res = SPEC["components"]["responses"][res["$ref"].split("/")[-1]]
    schema = res["content"]["application/json"]["schema"]
    errs = [f"{'/'.join(map(str, e.path)) or '(gốc)'}: {e.message}"
            for e in Draft202012Validator({**schema, "components": SPEC["components"]}).iter_errors(resp.json())]
    assert not errs, f"{method.upper()} {path} {code} sai hợp đồng: {errs[:5]}"
    return resp.json()


def test_paths_match_contract(tmp_path):
    app = make_app(tmp_path)
    implemented = {(p, m) for p, ops in app.openapi()["paths"].items() if p.startswith("/v1/") for m in ops}
    promised = {(p, m) for p, ops in SPEC["paths"].items() for m in ops}
    assert promised - implemented == set(), "Hợp đồng có mà code chưa có"
    assert implemented - promised == set(), "Code có mà chưa ghi vào hợp đồng"


def test_web_flow_matches_contract(tmp_path):
    c = TestClient(make_app(tmp_path))
    check(c.get("/v1/programs", headers=H), "/v1/programs", "get")
    check(c.get("/v1/programs", headers={}), "/v1/programs", "get")                     # 401
    check(c.get("/v1/programs/cs", headers=H), "/v1/programs/{program}", "get")
    check(c.get("/v1/programs/khong-co", headers=H), "/v1/programs/{program}", "get")   # 404

    ex = SPEC["paths"]["/v1/changes/preview"]["post"]["requestBody"]["content"]["application/json"]["example"]
    pv = check(c.post("/v1/changes/preview", headers=H, json=ex), "/v1/changes/preview", "post")
    assert pv["ok"]
    bad = {"program": "cs", "changes": [{"type": "move", "course": "XX999IU", "term": 3}]}
    assert not check(c.post("/v1/changes/preview", headers=H, json=bad), "/v1/changes/preview", "post")["applied"]
    check(c.post("/v1/changes/preview", headers=H, json={"program": "cs", "changes": [{"type": "x"}]}),
          "/v1/changes/preview", "post")                                                    # 422 của FastAPI

    ex = SPEC["paths"]["/v1/requests"]["post"]["requestBody"]["content"]["application/json"]["example"]
    req = check(c.post("/v1/requests", headers=H, json=ex), "/v1/requests", "post")
    check(c.post("/v1/requests", headers=H, json=ex), "/v1/requests", "post")             # 200 gửi lại
    check(c.post("/v1/requests", headers=H, json={"program": "cs", "changes": []}), "/v1/requests", "post")  # 422 kèm preview
    check(c.get("/v1/requests?status=submitted", headers=H), "/v1/requests", "get")
    check(c.get(f"/v1/requests/{req['id']}", headers=H), "/v1/requests/{id}", "get")
    check(c.post(f"/v1/requests/{req['id']}/approve", headers=H), "/v1/requests/{id}/approve", "post")  # 403 tự duyệt
    done = check(c.post(f"/v1/requests/{req['id']}/approve", headers=H_APPROVER), "/v1/requests/{id}/approve", "post")
    assert done["release_tag"] == "cs-2026.99"
    check(c.post(f"/v1/requests/{req['id']}/approve", headers=H_APPROVER), "/v1/requests/{id}/approve", "post")  # 409

    swap = {"program": "cs", "changes": [{"type": "move", "course": "IT089IU", "term": 3, "swap": "IT013IU"}]}  # đổi ngược lại
    rid = c.post("/v1/requests", headers=H, json=swap).json()["id"]
    note = SPEC["paths"]["/v1/requests/{id}/reject"]["post"]["requestBody"]["content"]["application/json"]["example"]
    out = check(c.post(f"/v1/requests/{rid}/reject", headers=H_APPROVER, json=note), "/v1/requests/{id}/reject", "post")
    assert out["status"] == "rejected"


@pytest.fixture(scope="module")
def fuzz_schema(tmp_path_factory):
    schema = schemathesis.openapi.from_path(CONTRACT)
    schema.app = make_app(tmp_path_factory.mktemp("fuzz"))
    return schema


fuzz = schemathesis.pytest.from_fixture("fuzz_schema")


@fuzz.parametrize()
@settings(max_examples=12, deadline=None, suppress_health_check=list(HealthCheck))
def test_fuzz_against_contract(case):
    # Người duyệt gọi được mọi endpoint; dữ liệu còn lại do Schemathesis sinh theo hợp đồng.
    case.call_and_validate(headers=H_APPROVER, checks=[
        st_checks.not_a_server_error, st_checks.status_code_conformance,
        st_checks.content_type_conformance, st_checks.response_schema_conformance])
