#!/usr/bin/env python3
"""File Excel cho người không biết code: khai báo cả một chương trình bằng bảng tính, như IaC.

Excel là nơi khai báo (giống file Terraform); CI chuyển nó thành gói JSON curriculum-bundle/1, kiểm tra,
build PDF và comment báo cáo so sánh lên PR (giống `plan`); merge là `apply`.

Các sheet (mỗi sheet một bảng, dòng 1 là tiêu đề):
    Hướng dẫn      cách điền
    Chương trình   Mục | Giá trị: mã ngành, tên, phiên bản, quy định tín chỉ, luận văn
    Kỳ học         Kỳ | Nhãn | Kỳ hè | Miễn tối thiểu
    Lộ trình       Kỳ | Mã môn | Ô tự chọn | Nhãn ô | Tín chỉ ô   (mỗi dòng một môn hoặc một ô tự chọn)
    Tự chọn        Nhóm | Loại | Cho phép thay bằng tự do | Ghi chú | Mã môn   (mỗi dòng một môn trong nhóm)
    Môn học        Mã môn | Tên môn | Tín chỉ | Lý thuyết | Thực hành | Song hành với | Tính vào tổng
    Quan hệ        Môn trước | Môn sau | Loại | Nguồn | Đã đối chiếu
    Đề cương       Mã môn | Mô tả | Mục tiêu | CLO | Nội dung | Điều kiện (đề cương) | Đánh giá | Tài liệu | Trạng thái | Nguồn
Ô có nhiều mục (CLO, Nội dung, Tài liệu, Song hành với) ghi mỗi mục một dòng (Alt+Enter) hoặc cách nhau dấu ;.

Cách dùng (trong thư mục curriculum/):
    python tools/excel.py export --program cs --out cs-2026.4.xlsx          # mẫu từ dữ liệu trong repo
    python tools/excel.py export --bundle bundles/cs-2026.4.json --out x.xlsx
    python tools/excel.py to-json bundles/cs-2026.5.xlsx --out cs-2026.5.json
Mã thoát của to-json: 0 thành công · 2 file có lỗi (in theo sheet và dòng).
"""
import argparse
import json
import re
import sys
import warnings
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

import bundle as bundletool
import validate as v

# File đã mở và lưu lại bằng Excel ghi dropdown kiểu mở rộng (x14), openpyxl không đọc được phần đó và in cảnh báo.
# Dropdown chỉ để nhập cho tiện, dữ liệu trong ô vẫn đọc đủ, nên bỏ cảnh báo để người dùng không tưởng file hỏng.
warnings.filterwarnings("ignore", message="Data Validation extension is not supported", module="openpyxl")

YES, NO = "Có", "Không"
REL = {"prerequisite": "Tiên quyết", "previous": "Học trước", "corequisite": "Song hành"}
STATUS = {"official": "Chính thức", "draft": "Bản nháp"}
KIND = {"list": "Danh sách", "free": "Tự do"}
PROGRAM_FIELDS = [   # (nhãn, đường dẫn trong program, kiểu)
    ("Mã ngành", ("program",), str),
    ("Tên ngành", ("name",), str),
    ("Phiên bản", ("version",), str),
    ("Nguồn", ("source",), str),
    ("Tín chỉ tối thiểu mỗi kỳ chính", ("rules", "min_credits_per_term"), int),
    ("Tín chỉ tối đa mỗi kỳ chính", ("rules", "max_credits_per_term"), int),
    ("Tín chỉ tối đa kỳ hè", ("rules", "max_credits_summer"), int),
    ("Tổng tín chỉ tốt nghiệp", ("rules", "total_credits"), int),
    ("Môn luận văn", ("rules", "thesis", "course"), str),
    ("Tín chỉ tích lũy trước luận văn", ("rules", "thesis", "min_accumulated_credits"), int),
    ("Điều kiện khác của luận văn", ("rules", "thesis", "other"), list),
]
DETAIL_COLS = [("description", "Mô tả", str), ("objectives", "Mục tiêu", str), ("outcomes", "CLO", list),
               ("topics", "Nội dung", list), ("prerequisites_text", "Điều kiện (đề cương)", str),
               ("assessment", "Đánh giá", str), ("reading", "Tài liệu", list)]
SHEETS = {
    "Kỳ học": ["Kỳ", "Nhãn", "Kỳ hè", "Miễn tối thiểu"],
    "Lộ trình": ["Kỳ", "Mã môn", "Ô tự chọn", "Nhãn ô", "Tín chỉ ô"],
    "Tự chọn": ["Nhóm", "Loại", "Cho phép thay bằng tự do", "Ghi chú", "Mã môn"],
    "Môn học": ["Mã môn", "Tên môn", "Tín chỉ", "Lý thuyết", "Thực hành", "Song hành với", "Tính vào tổng"],
    "Quan hệ": ["Môn trước", "Môn sau", "Loại", "Nguồn", "Đã đối chiếu"],
    "Đề cương": ["Mã môn"] + [label for _, label, _ in DETAIL_COLS] + ["Trạng thái", "Nguồn"],
}
GUIDE = """Khai báo chương trình đào tạo bằng file này rồi upload vào thư mục curriculum/bundles trên GitHub
(Add file → Upload files → tạo Pull Request). Hệ thống tự kiểm tra, build PDF và so sánh với phiên bản trước.

Quy tắc:
• Mỗi sheet là một bảng, dòng 1 là tiêu đề, không đổi tên sheet hay tiêu đề cột.
• Tên file: <ngành>-<phiên bản>.xlsx, ví dụ cs-2026.5.xlsx. Nhớ sửa "Phiên bản" trong sheet Chương trình cho khớp.
• Ô có nhiều mục (CLO, Nội dung, Tài liệu, Song hành với, Điều kiện khác): mỗi mục một dòng (Alt+Enter) hoặc cách nhau bằng dấu ;
• Các cột có danh sách chọn (Có/Không, loại quan hệ, trạng thái, mã môn) nên chọn từ danh sách để tránh gõ sai.
• Thêm môn mới: thêm dòng ở sheet Môn học trước, rồi mới dùng mã đó ở Lộ trình, Quan hệ, Đề cương.

Các sheet:
• Chương trình: thông tin chung và quy định tín chỉ.
• Kỳ học: danh sách kỳ theo thứ tự. Kỳ hè = Có nếu là kỳ hè. Miễn tối thiểu: ghi lý do nếu kỳ đó không cần đủ tín chỉ tối thiểu.
• Lộ trình: mỗi dòng một môn trong một kỳ. Ô tự chọn: ghi tên nhóm (ví dụ major) cùng Nhãn ô và Tín chỉ ô, để trống Mã môn.
• Tự chọn: mỗi dòng một môn trong nhóm. Thông tin nhóm (Loại, Ghi chú...) chỉ cần ghi ở dòng đầu của nhóm.
• Môn học: danh mục môn. Tính vào tổng = Không cho môn không tính tín chỉ tốt nghiệp (ví dụ Giáo dục thể chất).
• Quan hệ: Môn trước phải học/đạt trước Môn sau (Tiên quyết = phải đạt, Học trước = đã học, Song hành = cùng kỳ hoặc trước).
• Đề cương: nội dung in vào PDF cho từng môn. Trạng thái = Bản nháp thì PDF ghi rõ "Bản nháp".
"""

HEAD_FILL = PatternFill("solid", fgColor="DDE7F3")


class SheetErrors(Exception):
    pass


# ---------- ghi Excel ----------

def multi(items):
    return "\n".join(items) if items else None


def yes_no(value):
    return None if value is None else (YES if value else NO)


def table(wb, name, rows, widths=None):
    ws = wb.create_sheet(name)
    ws.append(SHEETS[name])
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True), HEAD_FILL
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "A2"
    for i, w in enumerate(widths or [], start=1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w
    return ws


def dropdown(ws, col, values=None, formula=None):
    dv = DataValidation(type="list", formula1=formula or '"' + ",".join(values) + '"', allow_blank=True)
    dv.error, dv.errorTitle, dv.showErrorMessage = "Chọn một giá trị trong danh sách.", "Giá trị không hợp lệ", True
    ws.add_data_validation(dv)
    dv.add(f"{col}2:{col}1000")


def to_workbook(b):
    prog = b["program"]
    wb = Workbook()
    guide = wb.active
    guide.title = "Hướng dẫn"
    for line in GUIDE.splitlines():
        guide.append([line])
    guide["A1"].font = Font(bold=True)
    guide.column_dimensions["A"].width = 120

    ws = wb.create_sheet("Chương trình")
    ws.append(["Mục", "Giá trị"])
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True), HEAD_FILL
    for label, path, kind in PROGRAM_FIELDS:
        value = prog
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        ws.append([label, multi(value) if kind is list else value])
        if label == "Phiên bản":
            ws.cell(ws.max_row, 2).number_format = "@"   # giữ 2026.10, không thành số 2026.1
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 34, 70

    table(wb, "Kỳ học", [[t["term"], t.get("label"), YES if t.get("kind") == "summer" else NO, t.get("min_exempt")]
                         for t in prog["terms"]], [6, 22, 8, 70])
    rows = []
    for t in prog["terms"]:
        for c in t["courses"]:
            rows.append([t["term"], c, None, None, None] if isinstance(c, str)
                        else [t["term"], None, c["slot"], c.get("label"), c.get("credits")])
    ws = table(wb, "Lộ trình", rows, [6, 12, 12, 22, 10])
    dropdown(ws, "B", formula="'Môn học'!$A$2:$A$1000")

    rows = []
    for g in prog.get("electives", []):
        head = [g["group"], KIND.get(g["kind"], g["kind"]), yes_no(g.get("allow_free_elective")), g.get("note")]
        courses = g.get("courses") or [None]
        rows.append(head + [courses[0]])
        rows += [[g["group"], None, None, None, c] for c in courses[1:]]
    ws = table(wb, "Tự chọn", rows, [10, 12, 22, 40, 12])
    dropdown(ws, "B", list(KIND.values()))
    dropdown(ws, "C", [YES, NO])
    dropdown(ws, "E", formula="'Môn học'!$A$2:$A$1000")

    ws = table(wb, "Môn học", [[c["code"], c["name"], c["credits"], c.get("theory"), c.get("lab"),
                                multi(c.get("corequisites")), yes_no(c.get("counts_toward_total"))]
                               for c in b["courses"]], [12, 44, 8, 10, 10, 14, 13])
    dropdown(ws, "G", [YES, NO])

    ws = table(wb, "Quan hệ", [[r["from"], r["to"], REL.get(r["type"], r["type"]), r.get("source"),
                                yes_no(r.get("verified"))] for r in prog.get("relations", [])], [12, 12, 12, 30, 12])
    dropdown(ws, "A", formula="'Môn học'!$A$2:$A$1000")
    dropdown(ws, "B", formula="'Môn học'!$A$2:$A$1000")
    dropdown(ws, "C", list(REL.values()))
    dropdown(ws, "E", [YES, NO])

    rows = []
    for c in b["courses"]:
        d = c.get("details") or {}
        if d:
            rows.append([c["code"]] + [multi(d.get(k)) if kind is list else d.get(k) for k, _, kind in DETAIL_COLS]
                        + [STATUS.get(d.get("status"), d.get("status")), d.get("source")])
    ws = table(wb, "Đề cương", rows, [12, 50, 50, 50, 40, 30, 30, 40, 12, 40])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    dropdown(ws, "A", formula="'Môn học'!$A$2:$A$1000")
    dropdown(ws, "I", list(STATUS.values()))
    return wb


# ---------- đọc Excel ----------

def text(value):
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    s = str(value).strip()
    return s or None


def split_items(value):
    s = text(value)
    if not s:
        return []
    # Nhiều dòng thì mỗi dòng một mục (giữ nguyên dấu ; trong mục); một dòng thì tách theo dấu ;
    parts = s.split("\n") if "\n" in s else s.split(";")
    return [p.strip() for p in parts if p.strip()]


class Reader:
    def __init__(self, wb):
        self.wb, self.errors = wb, []

    def err(self, sheet, row, msg):
        self.errors.append(f"Sheet '{sheet}', dòng {row}: {msg}")

    def rows(self, name):
        if name not in self.wb.sheetnames:
            self.errors.append(f"Thiếu sheet '{name}'.")
            return []
        ws = self.wb[name]
        header = [text(c.value) for c in ws[1]]
        want = SHEETS[name]
        if header[:len(want)] != want:
            self.errors.append(f"Sheet '{name}': tiêu đề cột phải là {' | '.join(want)}.")
            return []
        out = []
        for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            row = list(row[:len(want)]) + [None] * (len(want) - len(row))
            if any(text(x) for x in row):
                out.append((i, dict(zip(want, row))))
        return out

    def integer(self, sheet, row, label, value, required=True):
        s = text(value)
        if s is None:
            if required:
                self.err(sheet, row, f"thiếu {label}.")
            return None
        try:
            return int(float(s))
        except ValueError:
            self.err(sheet, row, f"{label} phải là số, đang là '{s}'.")
            return None

    def choice(self, sheet, row, label, value, mapping, required=True):
        s = text(value)
        if s is None:
            if required:
                self.err(sheet, row, f"thiếu {label}.")
            return None
        rev = {vv.lower(): k for k, vv in mapping.items()} | {k.lower(): k for k in mapping}
        if s.lower() not in rev:
            self.err(sheet, row, f"{label} '{s}' không hợp lệ, chọn một trong: {', '.join(mapping.values())}.")
            return None
        return rev[s.lower()]

    def flag(self, sheet, row, label, value):
        s = text(value)
        if s is None:
            return None
        return self.choice(sheet, row, label, s, {"yes": YES, "no": NO}) == "yes"


def from_workbook(wb):
    rd = Reader(wb)
    prog = {}
    if "Chương trình" not in wb.sheetnames:
        raise SheetErrors(["Thiếu sheet 'Chương trình'."])
    fields = {text(r[0].value): (i, r[1].value) for i, r in enumerate(wb["Chương trình"].iter_rows(min_row=2), start=2)
              if text(r[0].value)}
    for label, path, kind in PROGRAM_FIELDS:
        row, value = fields.get(label, (None, None))
        if row is None:
            rd.errors.append(f"Sheet 'Chương trình': thiếu dòng '{label}'.")
            continue
        if kind is int:
            value = rd.integer("Chương trình", row, label, value, required=path[-1] != "min_accumulated_credits")
        elif kind is list:
            value = split_items(value) or None
        else:
            value = text(value)
            if label == "Phiên bản" and value and not re.fullmatch(r"\d{4}\.\d+", value):
                rd.err("Chương trình", row, f"Phiên bản '{value}' phải có dạng 2026.5 (định dạng ô là Text).")
        if value is None:
            if label in ("Mã ngành", "Tên ngành", "Phiên bản"):
                rd.err("Chương trình", row, f"thiếu {label}.")
            continue
        node = prog
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = value

    courses, codes = [], set()
    for i, r in rd.rows("Môn học"):
        code = (text(r["Mã môn"]) or "").upper()
        if not re.fullmatch(r"[A-Z]{2}\d{3}IU", code):
            rd.err("Môn học", i, f"mã môn '{code}' phải có dạng IT013IU.")
            continue
        if code in codes:
            rd.err("Môn học", i, f"mã môn {code} bị khai báo hai lần.")
        codes.add(code)
        c = {"code": code, "name": text(r["Tên môn"]), "credits": rd.integer("Môn học", i, "Tín chỉ", r["Tín chỉ"])}
        if not c["name"]:
            rd.err("Môn học", i, "thiếu Tên môn.")
        for key, label in (("theory", "Lý thuyết"), ("lab", "Thực hành")):
            n = rd.integer("Môn học", i, label, r[label], required=False)
            if n is not None:
                c[key] = n
        if split_items(r["Song hành với"]):
            c["corequisites"] = [x.upper() for x in split_items(r["Song hành với"])]
        counts = rd.flag("Môn học", i, "Tính vào tổng", r["Tính vào tổng"])
        if counts is not None:
            c["counts_toward_total"] = counts
        courses.append(c)

    def known(sheet, row, code, label="Mã môn"):
        code = (text(code) or "").upper()
        if code not in codes:
            rd.err(sheet, row, f"{label} '{code}' không có trong sheet Môn học.")
        return code

    terms = {}
    for i, r in rd.rows("Kỳ học"):
        n = rd.integer("Kỳ học", i, "Kỳ", r["Kỳ"])
        if n is None:
            continue
        t = {"term": n, "label": text(r["Nhãn"])}
        if rd.flag("Kỳ học", i, "Kỳ hè", r["Kỳ hè"]):
            t["kind"] = "summer"
        if text(r["Miễn tối thiểu"]):
            t["min_exempt"] = text(r["Miễn tối thiểu"])
        t["courses"] = []
        terms[n] = {k: val for k, val in t.items() if val is not None}
    for i, r in rd.rows("Lộ trình"):
        n = rd.integer("Lộ trình", i, "Kỳ", r["Kỳ"])
        if n is None:
            continue
        if n not in terms:
            rd.err("Lộ trình", i, f"kỳ {n} chưa có trong sheet Kỳ học.")
            continue
        if text(r["Mã môn"]):
            terms[n]["courses"].append(known("Lộ trình", i, r["Mã môn"]))
        elif text(r["Ô tự chọn"]):
            slot = {"slot": text(r["Ô tự chọn"]), "label": text(r["Nhãn ô"]),
                    "credits": rd.integer("Lộ trình", i, "Tín chỉ ô", r["Tín chỉ ô"])}
            terms[n]["courses"].append({k: val for k, val in slot.items() if val is not None})
        else:
            rd.err("Lộ trình", i, "cần Mã môn hoặc Ô tự chọn.")
    # Giữ thứ tự field như file YAML gốc (term, label, kind, min_exempt, courses)
    prog["terms"] = [{k: t[k] for k in ("term", "label", "kind", "min_exempt", "courses") if k in t} for t in terms.values()]

    groups = {}
    for i, r in rd.rows("Tự chọn"):
        name = text(r["Nhóm"])
        if not name:
            rd.err("Tự chọn", i, "thiếu Nhóm.")
            continue
        g = groups.get(name)
        if g is None:
            g = groups[name] = {"group": name, "kind": rd.choice("Tự chọn", i, "Loại", r["Loại"], KIND)}
            allow = rd.flag("Tự chọn", i, "Cho phép thay bằng tự do", r["Cho phép thay bằng tự do"])
            if allow is not None:
                g["allow_free_elective"] = allow
            g["courses"] = []
            if text(r["Ghi chú"]):
                g["note"] = text(r["Ghi chú"])
        if text(r["Mã môn"]):
            g["courses"].append(known("Tự chọn", i, r["Mã môn"]))
    electives = []
    for g in groups.values():
        out = {k: g[k] for k in ("group", "kind", "allow_free_elective") if k in g}
        if g["courses"]:
            out["courses"] = g["courses"]
        if "note" in g:
            out["note"] = g["note"]
        electives.append(out)
    prog["electives"] = electives

    relations = []
    for i, r in rd.rows("Quan hệ"):
        rel = {"from": known("Quan hệ", i, r["Môn trước"], "Môn trước"), "to": known("Quan hệ", i, r["Môn sau"], "Môn sau"),
               "type": rd.choice("Quan hệ", i, "Loại", r["Loại"], REL)}
        if text(r["Nguồn"]):
            rel["source"] = text(r["Nguồn"])
        verified = rd.flag("Quan hệ", i, "Đã đối chiếu", r["Đã đối chiếu"])
        if verified is not None:
            rel["verified"] = verified
        relations.append(rel)
    prog["relations"] = relations

    details = {}
    for i, r in rd.rows("Đề cương"):
        code = known("Đề cương", i, r["Mã môn"])
        d = {}
        for key, label, kind in DETAIL_COLS:
            value = split_items(r[label]) if kind is list else text(r[label])
            if value:
                d[key] = value
        status = rd.choice("Đề cương", i, "Trạng thái", r["Trạng thái"], STATUS, required=False)
        if status:
            d["status"] = status
        if text(r["Nguồn"]):
            d["source"] = text(r["Nguồn"])
        details[code] = d

    if rd.errors:
        raise SheetErrors(rd.errors)
    order = ["program", "name", "version", "source", "rules", "terms", "electives", "relations"]
    prog = {k: prog[k] for k in order if k in prog}
    for c in courses:
        if c["code"] in details:
            c["details"] = details[c["code"]]
    return {"schema": bundletool.SCHEMA, "program": prog, "courses": courses}


# ---------- lệnh ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="xuất file Excel mẫu (từ dữ liệu repo hoặc từ một gói JSON)")
    e.add_argument("--program")
    e.add_argument("--bundle")
    e.add_argument("--out", required=True)
    t = sub.add_parser("to-json", help="chuyển file Excel thành gói JSON")
    t.add_argument("xlsx")
    t.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.cmd == "export":
        if args.bundle:
            b = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
        elif args.program:
            data = Path(args.data)
            b = bundletool.make_bundle(v.load_yaml(data / "programs" / f"{args.program}.yaml"),
                                       v.load_yaml(data / "catalog.yaml"), v.load_yaml(data / "course-details.yaml"))
        else:
            ap.error("cần --program hoặc --bundle")
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        to_workbook(b).save(args.out)
        print(f"Đã xuất {args.out}")
        return 0

    try:
        b = from_workbook(load_workbook(args.xlsx, data_only=True))
    except SheetErrors as e:
        print(f"{args.xlsx}: {len(e.args[0])} lỗi", file=sys.stderr)
        print("\n".join(f"  - {m}" for m in e.args[0]), file=sys.stderr)
        return 2
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(b, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Đã chuyển {args.xlsx} → {args.out} ({len(b['courses'])} môn)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
