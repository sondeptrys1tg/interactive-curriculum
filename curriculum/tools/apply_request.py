#!/usr/bin/env python3
"""Áp dụng một yêu cầu gửi qua form GitHub Issue vào dữ liệu curriculum, cho người không dùng Git.

Ba loại form (.github/ISSUE_TEMPLATE/):
    mo-ta      sửa đề cương một môn (mô tả, mục tiêu, CLO, nội dung, đánh giá, tài liệu) trong course-details.yaml
    doi-ky     chuyển một môn sang kỳ khác trong chương trình của một ngành
    phat-hanh  tăng version của một ngành; khi PR được merge, main tự gắn tag và publish

Loại form được nhận ra từ các tiêu đề trong nội dung issue. Công cụ sửa file, rồi chạy validate.
Workflow curriculum-requests.yml dùng kết quả để mở PR (hợp lệ) hoặc trả lời lỗi trên issue.

    python tools/apply_request.py --body-file body.md --issue 12 --summary summary.md
Mã thoát: 0 đã sửa file · 1 yêu cầu sai (lý do trong summary) · 3 không phải form yêu cầu.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

PROGRAMS = {"CS": "cs", "CE": "ce", "NE": "ne", "DS": "ds"}
# Nhãn trên form "Sửa đề cương môn" → (khóa trong course-details.yaml, là danh sách hay không)
FIELDS = {
    "Mô tả ngắn": ("description", False),
    "Mục tiêu môn học": ("objectives", False),
    "Chuẩn đầu ra (CLO)": ("outcomes", True),
    "Nội dung chính": ("topics", True),
    "Hình thức đánh giá": ("assessment", False),
    "Tài liệu tham khảo": ("reading", True),
}
NO_RESPONSE = {"", "_No response_", "None"}


class RequestError(Exception):
    pass


def parse_form(body):
    """Nội dung issue từ form: '### Nhãn' rồi giá trị, lặp lại."""
    out = {}
    for m in re.finditer(r"^###\s+(.+?)\s*\n(.*?)(?=^###\s|\Z)", body.replace("\r\n", "\n"), re.S | re.M):
        value = m[2].strip()
        out[m[1].strip()] = "" if value in NO_RESPONSE else value
    return out


def kind_of(form):
    if "Mục cần sửa" in form:
        return "mo-ta"
    if "Kỳ học mới" in form:
        return "doi-ky"
    if "Ngành phát hành" in form:
        return "phat-hanh"
    return None


def need(form, label):
    value = form.get(label, "").strip()
    if not value:
        raise RequestError(f"Thiếu mục **{label}**.")
    return value


def course_code(form, catalog):
    code = need(form, "Mã môn").upper().replace(" ", "")
    if re.fullmatch(r"[A-Z]{2}\d{3}", code):
        code += "IU"
    if code not in catalog:
        raise RequestError(f"Mã môn `{code}` không có trong catalog.yaml.")
    return code


def program_slug(form, label):
    name = need(form, label).split()[0].upper()
    if name not in PROGRAMS:
        raise RequestError(f"Ngành `{name}` không hợp lệ (CS, CE, NE, DS).")
    return PROGRAMS[name]


def as_list(text):
    items = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip() for line in text.splitlines()]
    return [i for i in items if i]


# ---------- sửa đề cương ----------

def edit_description(form, data, issue):
    catalog = load_catalog(data)
    code = course_code(form, catalog)
    label = need(form, "Mục cần sửa")
    if label not in FIELDS:
        raise RequestError(f"Mục cần sửa `{label}` không hợp lệ.")
    key, is_list = FIELDS[label]
    text = need(form, "Nội dung mới")
    value = as_list(text) if is_list else " ".join(text.split())

    path = data / "course-details.yaml"
    raw = path.read_text(encoding="utf-8")
    details = yaml.safe_load(raw)
    entry = details["courses"].setdefault(code, {})
    old = entry.get(key)
    entry[key] = value
    official = form.get("Trạng thái sau khi sửa", "").startswith("Chính thức")
    if official:
        entry["status"] = "official"
    if official or entry.get("status") == "official":
        entry["source"] = f"Cập nhật qua yêu cầu #{issue}" + (f" (trước đó: {entry['source']})"
                                                             if entry.get("source") and "yêu cầu #" not in entry["source"] else "")
    header = raw.split("\ndefaults:")[0]
    path.write_text(header + "\n" + yaml.safe_dump({"defaults": details["defaults"], "courses": details["courses"]},
                                                   allow_unicode=True, sort_keys=False, width=110), encoding="utf-8")

    def show(v):
        if not v:
            return "_(trống)_"
        return "\n".join(f"- {i}" for i in v) if isinstance(v, list) else v

    name = catalog[code]["name"]
    title = f"Sửa {label.lower()} {code} {name}"
    summary = (f"**{code} {name}**, mục *{label}*" + (" (đánh dấu chính thức)" if official else "") +
               f"\n\nTrước:\n\n{show(old)}\n\nSau:\n\n{show(value)}")
    return title, summary


# ---------- chuyển kỳ ----------

def split_top(s):
    """Tách danh sách YAML dạng [a, b, { slot: x, credits: 4 }] ở dấu phẩy cấp ngoài cùng."""
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def term_list_span(text, term):
    """Vị trí phần bên trong 'courses: [...]' của kỳ có số thứ tự term."""
    m = re.search(rf"^\s*-\s*term:\s*{term}\s*$", text, re.M)
    if not m:
        raise RequestError(f"Không tìm thấy kỳ {term}.")
    c = re.compile(r"^\s*courses:\s*\[", re.M).search(text, m.end())
    nxt = re.compile(r"^\s*-\s*term:", re.M).search(text, m.end())
    if not c or (nxt and c.start() > nxt.start()):
        raise RequestError(f"Kỳ {term} không có danh sách môn.")
    depth, i = 1, c.end()
    while depth:
        depth += {"[": 1, "]": -1}.get(text[i], 0)
        i += 1
    return c.end(), i - 1


def move_course(form, data, issue):
    catalog = load_catalog(data)
    slug = program_slug(form, "Ngành")
    code = course_code(form, catalog)
    try:
        target = int(need(form, "Kỳ học mới"))
    except ValueError:
        raise RequestError("**Kỳ học mới** phải là một số, ví dụ 5.")
    path = data / "programs" / f"{slug}.yaml"
    text = path.read_text(encoding="utf-8")
    prog = yaml.safe_load(text)
    terms = {t["term"]: t for t in prog["terms"]}
    if target not in terms:
        raise RequestError(f"Ngành {slug.upper()} không có kỳ {target} (có kỳ {min(terms)} đến {max(terms)}).")
    source = next((t["term"] for t in prog["terms"] if code in t["courses"]), None)
    if source is None:
        raise RequestError(f"{code} không nằm trong lộ trình bắt buộc của {slug.upper()} (môn tự chọn không chuyển kỳ được).")
    if source == target:
        raise RequestError(f"{code} đã ở kỳ {target}.")
    other = None
    if form.get("Đổi chỗ với môn"):
        other = course_code({"Mã môn": form["Đổi chỗ với môn"]}, catalog)
        if other not in terms[target]["courses"]:
            raise RequestError(f"{other} không nằm ở kỳ {target} nên không đổi chỗ được.")

    # Sửa từ kỳ có số lớn xuống để vị trí phần đầu file không bị lệch
    changes = {source: ([code], [other] if other else []), target: ([other] if other else [], [code])}
    for term in sorted(changes, reverse=True):
        remove, add = changes[term]
        a, b = term_list_span(text, term)
        items = [i for i in split_top(text[a:b]) if i not in remove] + add
        # Môn thường đứng trước ô tự chọn { slot: ... }
        items = [i for i in items if not i.startswith("{")] + [i for i in items if i.startswith("{")]
        text = text[:a] + ", ".join(items) + text[b:]
    path.write_text(text, encoding="utf-8")

    name = catalog[code]["name"]
    label = lambda t: terms[t].get("label", f"kỳ {t}")
    title = f"{slug.upper()}: chuyển {code} từ kỳ {source} sang kỳ {target}" + (f", đổi chỗ với {other}" if other else "")
    summary = f"**{slug.upper()}**: chuyển **{code} {name}** từ kỳ {source} ({label(source)}) sang kỳ {target} ({label(target)})."
    if other:
        summary += f" **{other} {catalog[other]['name']}** chuyển ngược lại sang kỳ {source}."
    if form.get("Lý do"):
        summary += f"\n\nLý do: {form['Lý do']}"
    return title, summary


# ---------- phát hành ----------

def release(form, data, issue):
    slug = program_slug(form, "Ngành phát hành")
    path = data / "programs" / f"{slug}.yaml"
    text = path.read_text(encoding="utf-8")
    current = str(yaml.safe_load(text)["version"])
    cur = tuple(int(x) for x in current.split("."))
    wanted = form.get("Phiên bản mới", "").strip()
    if wanted:
        if not re.fullmatch(r"\d{4}\.\d+", wanted):
            raise RequestError(f"Phiên bản `{wanted}` sai dạng, phải như 2026.5.")
        new = wanted
        if tuple(int(x) for x in new.split(".")) <= cur:
            raise RequestError(f"Phiên bản mới `{new}` phải lớn hơn phiên bản hiện tại `{current}`.")
    else:
        new = f"{cur[0]}.{cur[1] + 1}"
    tag = f"{slug}-{new}"
    if subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"], capture_output=True).returncode == 0:
        raise RequestError(f"Tag `{tag}` đã tồn tại. Chọn phiên bản khác, hoặc nhờ người quản trị xóa tag đó.")
    text, n = re.subn(r'^version:\s*"?[^"\n]*"?\s*$', f'version: "{new}"', text, count=1, flags=re.M)
    if n != 1:
        raise RequestError(f"Không tìm thấy dòng version trong {path.name}.")
    path.write_text(text, encoding="utf-8")
    title = f"Phát hành {slug.upper()} {new}"
    summary = (f"Nâng **{slug.upper()}** từ {current} lên **{new}**. Khi PR này được merge, hệ thống tự gắn tag "
               f"`{tag}` và publish (trang web, PDF, Release, thông báo).")
    if form.get("Ghi chú phát hành"):
        summary += f"\n\nGhi chú: {form['Ghi chú phát hành']}"
    return title, summary


# ---------- chung ----------

def load_catalog(data):
    return {c["code"]: c for c in yaml.safe_load((data / "catalog.yaml").read_text(encoding="utf-8"))["courses"]}


HANDLERS = {"mo-ta": edit_description, "doi-ky": move_course, "phat-hanh": release}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--body-file", required=True)
    ap.add_argument("--issue", required=True)
    ap.add_argument("--data", default="data")
    ap.add_argument("--summary", required=True, help="file Markdown ghi kết quả (để comment/PR)")
    args = ap.parse_args()

    data = Path(args.data)
    form = parse_form(Path(args.body_file).read_text(encoding="utf-8"))
    kind = kind_of(form)
    if not kind:
        print("Không phải form yêu cầu curriculum.")
        return 3
    try:
        title, summary = HANDLERS[kind](form, data, args.issue)
    except RequestError as e:
        Path(args.summary).write_text(str(e), encoding="utf-8")
        print(f"Yêu cầu sai: {e}")
        return 1

    # Sửa xong phải qua được validate; không qua thì trả lỗi, không mở PR
    check = subprocess.run([sys.executable, str(Path(__file__).with_name("validate.py")), "--data", str(data)],
                           capture_output=True, text=True, encoding="utf-8")
    if check.returncode != 0:
        Path(args.summary).write_text(f"{summary}\n\nThay đổi này làm chương trình không hợp lệ:\n\n```\n"
                                      f"{(check.stdout + check.stderr).strip()}\n```", encoding="utf-8")
        print(check.stdout + check.stderr)
        return 1
    Path(args.summary).write_text(summary, encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"kind={kind}\ntitle={title}\n")
    print(f"{kind}: {title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
