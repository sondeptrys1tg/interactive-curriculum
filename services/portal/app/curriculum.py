"""Đọc chương trình, áp các thao tác của một yêu cầu lên bản sao, rồi kiểm tra và đánh giá tác động.

Không viết lại luật: dùng đúng các công cụ trong curriculum/tools mà CI và publish đang dùng
(apply_request.py để sửa YAML, validate.py để kiểm tra, impact.py để đánh giá tác động).
Vì vậy cổng web không bao giờ cho qua một thay đổi mà CI sẽ chặn, và ngược lại.
"""
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import yaml

_tools = {}

# Mục đề cương sửa được trên cổng web: khóa trong course-details.yaml -> (nhãn trên form của apply_request, là danh sách)
FIELDS = {
    "description": ("Mô tả ngắn", False),
    "objectives": ("Mục tiêu môn học", False),
    "outcomes": ("Chuẩn đầu ra (CLO)", True),
    "topics": ("Nội dung chính", True),
    "assessment": ("Hình thức đánh giá", False),
    "reading": ("Tài liệu tham khảo", True),
}

# Lời khuyên cho người không biết code, theo mã luật của validate.py
HINTS = {
    "term-credits": "Mỗi kỳ chính cần từ 14 đến 24 tín chỉ, kỳ hè tối đa 12. Thử đổi chỗ với một môn ở kỳ kia "
                    "thay vì chỉ chuyển một chiều.",
    "prerequisite-order": "Môn này phải học sau môn tiên quyết của nó. Chuyển môn tiên quyết lên sớm hơn, "
                          "hoặc để môn này ở kỳ muộn hơn.",
    "missing-prerequisite": "Chương trình thiếu môn tiên quyết của môn này.",
    "corequisite": "Môn lý thuyết và môn thực hành đi kèm phải ở cùng một kỳ. Hãy chuyển cả hai.",
    "thesis": "Luận văn chỉ được học khi đã tích lũy đủ tín chỉ. Không đưa luận văn lên sớm hơn.",
    "total-credits": "Tổng tín chỉ của chương trình không khớp quy định.",
    "duplicate-in-program": "Một môn chỉ được xuất hiện một lần trong lộ trình.",
}


def tools(tools_dir):
    """Nạp các module trong curriculum/tools một lần."""
    if not _tools:
        path = str(Path(tools_dir).resolve())
        if path not in sys.path:
            sys.path.insert(0, path)
        import apply_request
        import impact
        import validate
        _tools.update(apply_request=apply_request, impact=impact, validate=validate)
    return _tools


class OpError(Exception):
    """Thao tác không áp được (môn không có, kỳ không tồn tại...). Thông điệp đã là tiếng Việt."""


def load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def catalog(data):
    return {c["code"]: c for c in load(Path(data) / "catalog.yaml")["courses"]}


def programs(data):
    return sorted(p.stem for p in (Path(data) / "programs").glob("*.yaml"))


def program(data, slug):
    path = Path(data) / "programs" / f"{slug}.yaml"
    if not path.exists():
        raise OpError(f"Không có ngành {slug.upper()}.")
    return load(path)


def details(data, code):
    doc = load(Path(data) / "course-details.yaml")
    entry = dict(doc.get("defaults", {}))
    entry.update(doc["courses"].get(code, {}))
    return entry


def board(data, slug, changed=()):
    """Dữ liệu để vẽ bảng các kỳ: mỗi kỳ một cột, mỗi môn một thẻ."""
    prog, cat = program(data, slug), catalog(data)
    changed = set(changed)
    rules = prog.get("rules", {})
    terms = []
    for i, t in enumerate(prog["terms"]):
        cards, credits = [], 0
        for item in t["courses"]:
            if isinstance(item, dict):
                cards.append({"slot": True, "name": item.get("label", "Tự chọn"), "credits": item["credits"]})
                credits += item["credits"]
                continue
            c = cat.get(item, {"name": "?", "credits": 0})
            counts = c.get("counts_toward_total", True)
            credits += c["credits"] if counts else 0
            cards.append({"code": item, "name": c["name"], "credits": c["credits"], "counts": counts,
                          "changed": item in changed})
        summer = t.get("kind") == "summer"
        # Cùng quy tắc với validate.py: kỳ cuối và kỳ có min_exempt không xét mức tối thiểu; kỳ hè có mức tối đa riêng.
        lo = 0 if summer or i == len(prog["terms"]) - 1 or "min_exempt" in t else rules.get("min_credits_per_term", 0)
        hi = rules.get("max_credits_summer" if summer else "max_credits_per_term", 0)
        terms.append({"term": t["term"], "label": t.get("label", f"Kỳ {t['term']}"), "summer": summer,
                      "credits": credits, "cards": cards, "lo": lo, "hi": hi,
                      "state": "under" if lo and credits < lo else "over" if hi and credits > hi else "ok"})
    return {"program": prog["program"], "name": prog.get("name", ""), "version": str(prog["version"]),
            "rules": rules, "terms": terms, "relations": relations(prog, cat)}


RELATION_LABEL = {"prerequisite": "tiên quyết", "previous": "học trước", "corequisite": "song hành"}


def relations(prog, cat):
    """Quan hệ của từng môn trong ngành: môn phải học trước (before), môn mở ra sau nó (after), môn học cùng (with).
    Lấy từ relations của ngành và cặp lý thuyết + lab song hành trong catalog."""
    codes = {c for t in prog["terms"] for c in t["courses"] if isinstance(c, str)}
    out = {c: {"before": [], "after": [], "with": []} for c in codes}

    def add(code, side, other, kind):
        entry = out.setdefault(code, {"before": [], "after": [], "with": []})
        item = {"code": other, "name": cat.get(other, {}).get("name", ""), "type": kind,
                "label": RELATION_LABEL.get(kind, kind)}
        if not any(x["code"] == other for x in entry[side]):
            entry[side].append(item)

    for r in prog.get("relations", []):
        a, b, kind = r["from"], r["to"], r.get("type", "prerequisite")
        if kind == "corequisite":
            add(a, "with", b, kind)
            add(b, "with", a, kind)
        else:
            add(b, "before", a, kind)
            add(a, "after", b, kind)
    for code in codes:
        for other in cat.get(code, {}).get("corequisites", []):
            add(code, "with", other, "corequisite")
    return {c: v for c, v in out.items() if c in codes}


def term_of(prog, code):
    return next((t["term"] for t in prog["terms"] if code in t["courses"]), None)


@contextmanager
def workspace(base_data):
    """Bản sao tạm của thư mục data để áp thử thao tác."""
    tmp = Path(tempfile.mkdtemp(prefix="portal-"))
    try:
        shutil.copytree(base_data, tmp / "data")
        yield tmp / "data"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def apply_ops(tools_dir, data, slug, ops, release=None, ref="cổng web"):
    """Áp lần lượt các thao tác vào thư mục data (đã là bản sao). Trả về các câu mô tả."""
    ar = tools(tools_dir)["apply_request"]
    lines = []
    for op in ops:
        try:
            if op["type"] == "move":
                form = {"Ngành": slug.upper(), "Mã môn": op["course"], "Kỳ học mới": str(op["term"]),
                        "Đổi chỗ với môn": op.get("swap") or ""}
                _, summary = ar.move_course(form, Path(data), ref)
            elif op["type"] == "edit":
                label, _is_list = FIELDS[op["field"]]
                value = op["value"]
                text = "\n".join(value) if isinstance(value, list) else str(value)
                form = {"Mã môn": op["course"], "Mục cần sửa": label, "Nội dung mới": text,
                        "Trạng thái sau khi sửa": "Chính thức" if op.get("official") else ""}
                _, summary = ar.edit_description(form, Path(data), ref)
                summary = summary.split("\n")[0]
            else:
                raise OpError(f"Thao tác không hỗ trợ: {op['type']}")
        except ar.RequestError as e:
            raise OpError(str(e).replace("**", "").replace("`", "")) from e
        lines.append(summary.replace("**", ""))
    if release:
        lines.append(bump_version(Path(data), slug, release["version"]))
    return lines


def next_version(current):
    year, minor = (int(x) for x in str(current).split("."))
    return f"{year}.{minor + 1}"


def bump_version(data, slug, new):
    path = data / "programs" / f"{slug}.yaml"
    text = path.read_text(encoding="utf-8")
    current = str(yaml.safe_load(text)["version"])
    if not re.fullmatch(r"\d{4}\.\d+", new):
        raise OpError(f"Phiên bản {new} sai dạng, phải như 2026.9.")
    if tuple(int(x) for x in new.split(".")) <= tuple(int(x) for x in current.split(".")):
        raise OpError(f"Phiên bản mới {new} phải lớn hơn phiên bản hiện tại {current}.")
    text, n = re.subn(r'^version:\s*"?[^"\n]*"?\s*$', f'version: "{new}"', text, count=1, flags=re.MULTILINE)
    if n != 1:
        raise OpError("Không tìm thấy dòng version.")
    path.write_text(text, encoding="utf-8")
    return f"Phát hành {slug.upper()} phiên bản {new} (từ {current})."


def _issues(v, data, slug):
    keep = (f"{slug}.yaml", "catalog.yaml")
    return [i for i in v.validate(data) if str(i.file).endswith(keep)]


def friendly(issue):
    return {"level": issue.level, "rule": issue.rule, "message": issue.message, "hint": HINTS.get(issue.rule, "")}


def preview(tools_dir, base_data, subscribers, slug, ops, release=None):
    """Áp thử các thao tác và trả về mọi thứ người duyệt cần thấy trước khi bấm phát hành."""
    t = tools(tools_dir)
    v, impact = t["validate"], t["impact"]
    with workspace(base_data) as data:
        try:
            lines = apply_ops(tools_dir, data, slug, ops, release)
        except OpError as e:
            return {"ok": False, "applied": False, "error": str(e), "lines": [], "errors": [], "warnings": []}
        before = {(i.level, i.rule, i.message) for i in _issues(v, base_data, slug)}
        after = _issues(v, data, slug)
        new = [friendly(i) for i in after if (i.level, i.rule, i.message) not in before]
        errors = [i for i in new if i["level"] == "error"]
        old_prog, new_prog = program(base_data, slug), program(data, slug)
        cat_old, cat_new = load(Path(base_data) / "catalog.yaml"), load(data / "catalog.yaml")
        subs = load(subscribers) if subscribers and Path(subscribers).exists() else {}
        report = impact.assess(old_prog, new_prog, cat_old, cat_new, subs.get("students", []))
        touched = set(report["affected_courses"]) | {op["course"] for op in ops}
        teachers = [{"id": tch["id"], "name": tch["name"], "courses": sorted(set(tch.get("courses", [])) & touched)}
                    for tch in subs.get("teachers", []) if set(tch.get("courses", [])) & touched]
        return {
            "ok": not errors and bool(ops or release),
            "applied": True,
            "error": "",
            "lines": lines,
            "errors": errors,
            "warnings": [i for i in new if i["level"] == "warning"],
            "impact": report,
            "teachers": teachers,
            "board": board(data, slug, touched),
        }


def files_after(tools_dir, base_data, slug, ops, release=None):
    """Nội dung các file đổi sau khi áp thao tác: {đường dẫn tương đối trong data: nội dung}."""
    with workspace(base_data) as data:
        apply_ops(tools_dir, data, slug, ops, release)
        out = {}
        for path in sorted(p for p in data.rglob("*") if p.is_file()):
            rel = path.relative_to(data).as_posix()
            new = path.read_text(encoding="utf-8")
            old_path = Path(base_data) / rel
            if not old_path.exists() or old_path.read_text(encoding="utf-8") != new:
                out[rel] = new
        return out
