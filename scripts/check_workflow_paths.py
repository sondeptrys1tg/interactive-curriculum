#!/usr/bin/env python3
"""Bắt hai loại lỗi trong các workflow GitHub Actions mà CI khác không thấy.

1. Khóa bị lặp (ví dụ hai `with:` trong một bước). GitHub từ chối cả file nên workflow không chạy nữa, kể cả
   theo lịch, còn PyYAML lặng lẽ lấy khóa sau. Lỗi này đã làm wordpress-reconcile ngừng đối soát từ 2026-12-16.

2. Đường dẫn artifact sai.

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


def duplicate_keys(node, name):
    """Các khóa lặp trong cây YAML, kèm số dòng."""
    errors = []
    if isinstance(node, yaml.MappingNode):
        seen = {}
        for key, value in node.value:
            line = key.start_mark.line + 1
            if key.value in seen:
                errors.append(f"{name}:{line}: khóa '{key.value}' bị lặp (đã có ở dòng {seen[key.value]}), "
                              "GitHub sẽ không chạy workflow này. Gộp hai khóa làm một")
            seen.setdefault(key.value, line)
            errors += duplicate_keys(value, name)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            errors += duplicate_keys(item, name)
    return errors


def check(path):
    text = path.read_text(encoding="utf-8")
    errors = duplicate_keys(yaml.compose(text, Loader=yaml.SafeLoader), path.name)
    wf = yaml.safe_load(text)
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
    print(f"Đã kiểm {len(files)} workflow, {len(errors)} lỗi.")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
