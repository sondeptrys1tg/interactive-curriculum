#!/usr/bin/env python3
"""Kiểm tra dịch vụ AI có đúng hợp đồng contracts/ai-api.yaml không.

1. Mọi đường dẫn và phương thức trong hợp đồng phải có trong dịch vụ.
2. Gọi thử từng endpoint (dùng example trong hợp đồng làm request),
   rồi kiểm response theo schema của hợp đồng.

Chạy từ thư mục gốc repo:  python scripts/check_contract.py
"""
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "ai"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

contract = yaml.safe_load((ROOT / "contracts" / "ai-api.yaml").read_text(encoding="utf-8"))
implemented = app.openapi()["paths"]
client = TestClient(app)
errors = []

for path, ops in contract["paths"].items():
    for method, op in ops.items():
        name = f"{method.upper()} {path}"
        if method not in implemented.get(path, {}):
            errors.append(f"{name}: có trong hợp đồng nhưng dịch vụ AI chưa có.")
            continue

        body = op.get("requestBody", {}).get("content", {}).get("application/json", {})
        if "requestBody" in op and "example" not in body:
            errors.append(f"{name}: hợp đồng thiếu example cho request, không gọi thử được.")
            continue
        resp = client.request(method.upper(), path, json=body.get("example"))
        if resp.status_code != 200:
            errors.append(f"{name}: trả về {resp.status_code}, mong đợi 200. Body: {resp.text[:200]}")
            continue

        schema = op["responses"]["200"]["content"]["application/json"]["schema"]
        before = len(errors)
        validator = Draft202012Validator({**schema, "components": contract["components"]})
        for err in validator.iter_errors(resp.json()):
            where = "/".join(str(p) for p in err.path) or "(gốc)"
            errors.append(f"{name}: response sai hợp đồng tại {where}: {err.message}")
        if len(errors) == before:
            print(f"OK  {name}")

for path in implemented:
    if path not in contract["paths"] and not path.startswith(("/docs", "/openapi", "/redoc")):
        print(f"Lưu ý: {path} có trong dịch vụ nhưng chưa ghi vào hợp đồng.")

for e in errors:
    print(f"::error file=contracts/ai-api.yaml::{e}")
sys.exit(1 if errors else 0)
