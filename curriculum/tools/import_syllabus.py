#!/usr/bin/env python3
"""Nạp đề cương môn học (COURSE SYLLABUS) từ Program Specification của khoa vào data/course-details.yaml.

Đầu vào là bản văn bản của file PDF (pdftotext hoặc "Save as text"). Mỗi đề cương có dạng bảng
"1. General information"; công cụ đọc các mục cần cho tài liệu chương trình:
    Course designation      → description (mô tả ngắn)
    Course objectives       → objectives
    Course learning outcomes→ outcomes (CLO)
    Content                 → topics (phạm vi nội dung)
    Required ... prerequisites → prerequisites_text (ghi nguyên văn để đối chiếu quan hệ môn)
    Examination forms       → assessment
    Reading list            → reading
Môn có trong catalog.yaml mới được nạp (mã cũ như IT013 được hiểu là IT013IU). Mục đã có
status: official mà không đến từ công cụ này (source khác) thì giữ nguyên, không ghi đè.

Cách dùng (trong thư mục curriculum/):
    python tools/import_syllabus.py "CS Program Specification.txt" "IT Program Specification.txt"
    python tools/import_syllabus.py ... --dry-run     # chỉ in báo cáo
"""
import argparse
import re
import sys
from pathlib import Path

import yaml

FIELDS = [
    ("designation", r"Course\s+designation"),
    ("semesters", r"Semester\(s\)\s+in\s+which\s+the\s+course\s+is\s+taught"),
    ("responsible", r"Person\s+responsible\s+for\s+the\s+course"),
    ("language", r"Language"),
    ("relation", r"Relation\s+to\s+curriculum"),
    ("methods", r"Teaching\s+methods"),
    ("workload", r"Workload"),
    ("credits", r"Credit\s+points"),
    ("prerequisites", r"Required\s+and\s+recommended\s+prerequisites\s+for\s+joining\s+the\s+course"),
    ("objectives", r"Course\s+objectives"),
    ("outcomes", r"Course\s+learning\s+outcomes"),
    ("content", r"\nContent\b"),
    ("exam", r"Examination\s+forms"),
    ("requirements", r"Study\s+and\s+examination\s+requirements"),
    ("reading", r"Reading\s+list"),
    ("end", r"2\.\s*Learning\s+Outcomes\s+Matrix"),
]
NONE_WORDS = {"", "none", "no", "n/a", "na", "-", "nothing", "not required", "none.", "no prerequisite"}


def clean(text):
    lines = [l.strip() for l in text.splitlines()]
    lines = [l for l in lines if l and not l.isdigit()]   # bỏ số trang
    return lines


def join(lines):
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "-", " ".join(lines))   # ký tự điều khiển do PDF (dấu gạch nối)
    return re.sub(r"\s+", " ", text).strip()


FOOTNOTE = re.compile(r"\n\d\s*When calculating contact time.*?should\s+be\s+counted\.", re.S)


def parse_block(block):
    block = FOOTNOTE.sub("", block)   # chú thích cuối trang về giờ học chen vào giữa đề cương
    name = re.search(r"Course\s+Name:\s*(.+?)\s*\n\s*Course\s+Code:\s*([A-Z]{2,4}\d{3}(?:IU)?)", block)
    if not name:
        return None
    rec = {"name": re.sub(r"\s+", " ", name[1]).strip(), "code": name[2]}
    pos, found = name.end(), {}
    for key, pattern in FIELDS:
        m = re.compile(pattern).search(block, pos)
        if m:
            found[key] = (m.start(), m.end())
            pos = m.end()
    keys = [k for k, _ in FIELDS if k in found]
    for a, b in zip(keys, keys[1:]):
        rec[a] = block[found[a][1]:found[b][0]]
    if keys and keys[-1] != "end":
        rec[keys[-1]] = block[found[keys[-1]][1]:]
    return rec


ROW_END = re.compile(r"\s(\d+(?:[.,]\d+)?)\s+([ITU](?:\s*,\s*[ITU])*)(?=\s|$)")


def topics(content):
    """Bảng "Topic Weight Level": mỗi dòng kết thúc bằng trọng số và mức (I/T/U); tên có thể xuống dòng."""
    text = re.sub(r"\.(\d+(?:[.,]\d+)?\s+[ITU]\b)", r". \1", join(clean(content or "")))
    head = re.search(r"(?:Topic|Content|Topics)\s+Weight\s+Level", text)
    if not head:
        return []
    out, pos = [], head.end()
    for m in ROW_END.finditer(text, pos):
        name = text[pos:m.start()].strip(" .;:▪•-")
        name = re.sub(r"\s*\(continue[d]?\)", "", name).replace(" ▪ ", "; ").replace("▪", "")
        if name and name not in out:
            out.append(name)
        pos = m.end()
    return out


def outcomes(text):
    """CLO1. ... CLO2. ...; nhãn Knowledge/Skill/Attitude và "(Program outcomes: ...)" bị bỏ."""
    text = join(clean(text or "")).replace("Competency level Course learning outcome (CLO)", " ")
    items = {}
    for m in re.finditer(r"CLO\s*(\d+)\s*[.:)]?\s*(.*?)(?=CLO\s*\d|$)", text):
        body = re.sub(r"\(Program outcomes?:[^)]*\)?", "", m[2])
        body = re.sub(r"(\s*\b(Knowledge|Skills?|Attitudes?)\b)+\s*$", "", body).strip(" ,;")
        if len(body.split()) >= 3 and m[1] not in items:
            items[m[1]] = body
    return list(items.values())


def reading(text):
    text = join(clean(text or ""))
    parts = re.split(r"(?:^|\s)(?:\[\d{1,2}\]|\d{1,2}[.)])\s+", text)
    return [p.strip() for p in parts if p.strip()][:6]


def normalize(rec):
    prereq = join(clean(rec.get("prerequisites", "")))
    objectives = join(clean(rec.get("objectives", "")))
    out = {
        # Thiếu mô tả ngắn thì lấy câu đầu của mục tiêu môn học
        "description": join(clean(rec.get("designation", ""))) or re.split(r"(?<=\.)\s", objectives)[0],
        "objectives": objectives,
        "outcomes": outcomes(rec.get("outcomes")),
        "topics": topics(rec.get("content")),
        "prerequisites_text": "" if prereq.lower().strip(" .") in NONE_WORDS else prereq,
        "assessment": join(clean(rec.get("exam", ""))),
        "reading": reading(rec.get("reading")),
    }
    return {k: v for k, v in out.items() if v}


def score(d):
    return sum(len(v) if isinstance(v, list) else 1 for v in d.values())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sources", nargs="+", help="file văn bản của Program Specification")
    ap.add_argument("--data", default="data")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = Path(args.data)
    catalog = {c["code"]: c for c in yaml.safe_load((data / "catalog.yaml").read_text(encoding="utf-8"))["courses"]}
    details_file = data / "course-details.yaml"
    details = yaml.safe_load(details_file.read_text(encoding="utf-8"))

    found, skipped = {}, {}
    for src in args.sources:
        text = Path(src).read_text(encoding="utf-8", errors="replace")
        # "f8fe1f5b-CS_Program_Specification_CS_-_Full.pdf.txt" → "CS Program Specification CS - Full"
        label = re.sub(r"^[0-9a-f]{8}-", "", Path(src).name)
        label = re.sub(r"(\.pdf)?\.txt$", "", label).replace("_", " ")
        for block in re.split(r"COURSE\s+SYLLABUS", text)[1:]:
            rec = parse_block(block)
            if not rec:
                continue
            code = rec["code"] if rec["code"].endswith("IU") else rec["code"] + "IU"
            if code not in catalog:
                skipped[code] = rec["name"]
                continue
            d = normalize(rec)
            d["source"] = f"Đề cương {rec['code']} ({rec['name']}), {label}"
            d["spec_name"] = rec["name"]
            if code not in found or score(d) > score(found[code]):
                found[code] = d

    report = []
    for code, d in sorted(found.items()):
        spec_name = d.pop("spec_name")
        if spec_name.lower().replace("structure", "structures") != catalog[code]["name"].lower():
            report.append(f"  {code}: tên trong đề cương \"{spec_name}\", catalog \"{catalog[code]['name']}\"")
        old = details["courses"].get(code, {})
        if old.get("status") == "official" and not str(old.get("source", "")).startswith("Đề cương"):
            continue   # mục khoa/SON đã tự sửa
        details["courses"][code] = {**d, "status": "official"}

    missing = sorted(set(catalog) - set(found))
    print(f"Nạp {len(found)} môn từ đề cương. Còn {len(missing)} môn trong catalog chưa có đề cương: {', '.join(missing)}")
    print(f"Bỏ qua {len(skipped)} môn không có trong catalog: " + ", ".join(f"{c} ({n})" for c, n in sorted(skipped.items())))
    if report:
        print("Tên môn khác nhau giữa đề cương và catalog (kiểm tra mã môn có bị dùng lại không):")
        print("\n".join(report))
    if not args.dry_run:
        header = details_file.read_text(encoding="utf-8").split("\ndefaults:")[0]
        body = yaml.safe_dump({"defaults": details["defaults"], "courses": details["courses"]},
                              allow_unicode=True, sort_keys=False, width=110)
        details_file.write_text(header + "\n" + body, encoding="utf-8")
        print(f"Đã ghi {details_file}")


if __name__ == "__main__":
    sys.exit(main())
