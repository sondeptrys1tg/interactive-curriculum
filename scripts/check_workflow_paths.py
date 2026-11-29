#!/usr/bin/env python3
"""Bắt lỗi đường dẫn artifact trong các workflow GitHub Actions.

`defaults.run.working-directory` chỉ áp dụng cho bước `run`. Bước `uses: actions/download-artifact`
vẫn ghi vào thư mục gốc repo. Nếu một job đặt working-directory là `curriculum` mà tải artifact vào
`release-files`, thì các lệnh sau đó tìm `release-files/...` sẽ không thấy file (file nằm ở
`../release-files`). Lỗi này đã làm hỏng job verify khi phát hành ce-2026.7.

Script báo lỗi khi một bước `run` (không tự đặt working-directory) nhắc tới `<path>/` của một artifact
được tải ra ngoài working-directory của job.

Chạy từ thư mục gốc repo:  python scripts/check_workflow_paths.py
"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def check(path):
    wf = yaml.safe_load(path.read_text(encoding="utf-8"))
    errors = []
    for job_id, job in (wf.get("jobs") or {}).items():
        wd = ((job.get("defaults") or {}).get("run") or {}).get("working-directory")
        if not wd:
            continue
        wd = wd.strip("./")
        outside = []   # thư mục artifact nằm ngoài working-directory của job
        for step in job.get("steps") or []:
            uses = step.get("uses") or ""
            if uses.startswith("actions/download-artifact"):
                p = str((step.get("with") or {}).get("path", ".")).strip()
                if "${{" in p or p.startswith("/"):
                    continue
                p = p.rstrip("/")
                if p not in (wd, ".", "") and not p.startswith(wd + "/"):
                    outside.append(p)
            elif "run" in step and "working-directory" not in step:
                for p in outside:
                    if f"{p}/" in step["run"] and f"../{p}/" not in step["run"]:
                        errors.append(f"{path.name}: job {job_id}, bước \"{step.get('name', step['run'][:40])}\": "
                                      f"artifact tải vào '{p}' (tính từ gốc repo) nhưng lệnh chạy trong '{wd}/', "
                                      f"nên '{p}/...' không tồn tại. Đặt path: {wd}/{p}")
    return errors


def main():
    files = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    errors = [e for f in files for e in check(f)]
    for e in errors:
        print(f"::error::{e}")
    print(f"Đã kiểm {len(files)} workflow, {len(errors)} lỗi đường dẫn artifact.")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
