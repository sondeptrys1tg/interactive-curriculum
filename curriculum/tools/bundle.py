#!/usr/bin/env python3
"""Gói dữ liệu một ngành (JSON) mà các bên gửi sẵn: build PDF chương trình và so sánh hai phiên bản.

Một gói (curriculum-bundle/1) chứa đủ mọi thứ để in tài liệu một ngành, không cần repo:
    {
      "schema": "curriculum-bundle/1",
      "program": { ... giống data/programs/<ngành>.yaml: program, name, version, rules, terms, electives, relations },
      "courses": [ { "code", "name", "credits", "theory", "lab", "corequisites"?, "counts_toward_total"?,
                     "details": { "description", "objectives", "outcomes", "topics", "prerequisites_text",
                                  "assessment", "reading", "status", "source" } } ]
    }
Mẫu: chạy `export` để xuất gói từ dữ liệu trong repo (bundles/ có sẵn cs-2026.4.json). Schema: schema/bundle.schema.json.

Cách dùng (trong thư mục curriculum/):
    python tools/bundle.py export --program cs --out bundles/cs-2026.4.json      # từ data/ hiện tại
    python tools/bundle.py export --program cs --ref cs-2026.3 --out old.json     # từ một tag/commit
    python tools/bundle.py pdf bundles/cs-2026.5.json --out build/                # kiểm tra + PDF chương trình
    python tools/bundle.py compare bundles/cs-2026.4.json bundles/cs-2026.5.json --out build/
    python tools/bundle.py compare tag:cs-2026.4 bundles/cs-2026.5.json --out build/   # so với bản đã phát hành

compare ghi <ngành>-<cũ>-den-<mới>.html/.json/.md (+ .pdf): thay đổi lộ trình, môn bị kéo theo, tín chỉ từng kỳ,
lỗi mới, sinh viên bị ảnh hưởng (theo subscribers.yaml) và thay đổi đề cương từng môn.
Mã thoát: 0 hợp lệ · 1 gói có lỗi khi kiểm tra (vẫn ghi kết quả để xem) · 2 file sai định dạng.
"""
import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import jsonschema
import yaml

import diff as difftool
import handbook
import impact
import report
import validate as v

SCHEMA = "curriculum-bundle/1"
DETAIL_FIELDS = ["description", "objectives", "outcomes", "topics", "prerequisites_text", "assessment", "reading",
                 "status", "source"]
FIELD_LABEL = {"description": "Mô tả", "objectives": "Mục tiêu", "outcomes": "CLO", "topics": "Nội dung",
               "prerequisites_text": "Điều kiện (đề cương)", "assessment": "Đánh giá", "reading": "Tài liệu",
               "status": "Trạng thái", "source": "Nguồn"}


class BundleError(Exception):
    pass


# ---------- đọc / ghi gói ----------

def referenced(prog, catalog_courses):
    """Mọi mã môn chương trình dùng: lộ trình, tự chọn, quan hệ, môn song hành của các môn đó."""
    codes = set(difftool.term_map(prog))
    for g in prog.get("electives", []):
        codes |= set(g.get("courses", []))
    for r in prog.get("relations", []):
        codes |= {r.get("from"), r.get("to")} - {None}
    for c in list(codes):
        codes |= set(catalog_courses.get(c, {}).get("corequisites", []))
    return codes & set(catalog_courses)


def make_bundle(prog, catalog, details):
    courses = {c["code"]: c for c in catalog["courses"]}
    defaults, info = details.get("defaults", {}), details.get("courses", {})
    items = []
    for code in sorted(referenced(prog, courses)):
        d = {**defaults, **info.get(code, {})}
        items.append({**courses[code], "details": {k: d[k] for k in DETAIL_FIELDS if k in d}})
    return {"schema": SCHEMA, "program": prog, "courses": items}


def from_ref(ref, slug, data):
    prog = impact.git_yaml(ref, data / "programs" / f"{slug}.yaml")
    if not prog:
        raise BundleError(f"Không đọc được {slug}.yaml ở {ref}.")
    catalog = impact.git_yaml(ref, data / "catalog.yaml")
    details = impact.git_yaml(ref, data / "course-details.yaml") or {}
    return make_bundle(prog, catalog, details)


def load(spec, data):
    """Đường dẫn file JSON, hoặc tag:<tag> để lấy bản đã phát hành trong git."""
    if spec.startswith("tag:"):
        tag = spec[4:]
        return from_ref(tag, tag.split("-")[0], data)
    try:
        b = json.loads(Path(spec).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise BundleError(f"{spec}: không đọc được JSON ({e}).")
    schema = json.loads((Path(__file__).parent.parent / "schema" / "bundle.schema.json").read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(b), key=lambda e: list(e.path))
    if errors:
        raise BundleError(f"{spec}: sai định dạng gói\n" + "\n".join(
            f"  - {'/'.join(map(str, e.path)) or '(gốc)'}: {e.message}" for e in errors[:20]))
    return b


def unpack(b):
    """Gói → (chương trình, catalog, course-details) đúng như dữ liệu trong repo, để dùng lại các công cụ sẵn có."""
    catalog = {"source": f"Gói {b['program']['program']} {b['program']['version']}",
               "courses": [{k: val for k, val in c.items() if k != "details"} for c in b["courses"]]}
    details = {"defaults": {"status": "draft", "source": "Gói dữ liệu không ghi nguồn"},
               "courses": {c["code"]: c["details"] for c in b["courses"] if c.get("details")}}
    return b["program"], catalog, details


def check(b):
    """Chạy validate.py trên gói (ghi tạm thành thư mục data). Trả về danh sách lỗi và cảnh báo."""
    prog, catalog, _ = unpack(b)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "programs").mkdir()
        (d / "catalog.yaml").write_text(yaml.safe_dump(catalog, allow_unicode=True), encoding="utf-8")
        (d / "programs" / f"{prog['program'].lower()}.yaml").write_text(yaml.safe_dump(prog, allow_unicode=True),
                                                                         encoding="utf-8")
        issues = v.validate(d)
    return [{"level": i.level, "rule": i.rule, "message": i.message} for i in issues]


# ---------- so sánh đề cương ----------

def details_diff(old, new):
    o = {c["code"]: c.get("details", {}) for c in old["courses"]}
    n = {c["code"]: c.get("details", {}) for c in new["courses"]}
    names = {c["code"]: c["name"] for c in old["courses"] + new["courses"]}
    out = []
    for code in sorted(o.keys() | n.keys()):
        fields = [f for f in DETAIL_FIELDS if o.get(code, {}).get(f) != n.get(code, {}).get(f)]
        if fields:
            out.append({"course": code, "name": names[code], "fields": fields,
                        "status": [o.get(code, {}).get("status"), n.get(code, {}).get("status")]})
    return out


def details_html(changes):
    if not changes:
        return "<h2>Đề cương môn</h2><p>Không có môn nào đổi nội dung đề cương.</p>"
    rows = "".join(f"<tr><td><code>{escape(c['course'])}</code> {escape(c['name'])}</td>"
                   f"<td>{escape(', '.join(FIELD_LABEL[f] for f in c['fields']))}</td></tr>" for c in changes)
    return (f"<h2>Đề cương môn</h2><p class=\"meta\">{len(changes)} môn đổi nội dung đề cương (in trong PDF chương trình).</p>"
            f"<div class=\"wrap\"><table><tr><th>Môn</th><th>Mục thay đổi</th></tr>{rows}</table></div>")


def details_md(changes):
    if not changes:
        return "\n### Đề cương môn\n\nKhông có môn nào đổi nội dung đề cương.\n"
    return ("\n### Đề cương môn\n\n| Môn | Mục thay đổi |\n|---|---|\n" +
            "".join(f"| `{c['course']}` {c['name']} | {', '.join(FIELD_LABEL[f] for f in c['fields'])} |\n" for c in changes))


# ---------- lệnh ----------

def cmd_export(args):
    data = Path(args.data)
    if args.ref:
        b = from_ref(args.ref, args.program, data)
    else:
        b = make_bundle(v.load_yaml(data / "programs" / f"{args.program}.yaml"), v.load_yaml(data / "catalog.yaml"),
                        v.load_yaml(data / "course-details.yaml"))
    out = Path(args.out or f"{args.program}-{b['program']['version']}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(b, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Đã xuất {out} ({len(b['courses'])} môn)")
    return 0


def print_issues(issues, label):
    errors = [i for i in issues if i["level"] == "error"]
    for i in issues:
        print(f"  [{'LỖI' if i['level'] == 'error' else 'CẢNH BÁO'}] {i['message']}")
    print(f"{label}: {len(errors)} lỗi, {len(issues) - len(errors)} cảnh báo.")
    return errors


def cmd_pdf(args):
    b = load(args.bundle, Path(args.data))
    prog, catalog, details = unpack(b)
    errors = print_issues(check(b), Path(args.bundle).name)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    name = f"{prog['program'].lower()}-{prog['version']}"
    html = out / f"{name}.html"
    html.write_text(handbook.render(prog, catalog, details, datetime.now(timezone.utc).strftime("%m/%Y")), encoding="utf-8")
    print(f"Đã viết {html}")
    if not args.no_pdf:
        import pdf as pdftool
        pdftool.to_pdf(pdftool.find_chrome(), html, out / f"{name}.pdf")
        print(f"Đã viết {out / f'{name}.pdf'}")
    return 1 if errors else 0


def cmd_compare(args):
    data = Path(args.data)
    old, new = load(args.old, data), load(args.new, data)
    p_old, c_old, _ = unpack(old)
    p_new, c_new, _ = unpack(new)
    if p_old["program"].lower() != p_new["program"].lower():
        raise BundleError(f"Hai gói khác ngành: {p_old['program']} và {p_new['program']}.")
    slug = p_new["program"].lower()
    subs = v.load_yaml(Path(args.subscribers)) if Path(args.subscribers).exists() else {}
    r = impact.assess(p_old, p_new, c_old, c_new, subs.get("students", []))
    st = r.pop("students")
    r["students"] = {"direct": len(st["direct"]), "indirect": len(st["indirect"])}
    issues = check(new)
    r["validation"] = sorted((i["level"], i["message"]) for i in issues if i["level"] == "error")
    det = details_diff(old, new)
    if det and r["risk"] == "không đổi":
        r["risk"], r["reasons"] = "thấp", [f"{len(det)} môn đổi đề cương"]
    elif det:
        r["reasons"].append(f"{len(det)} môn đổi đề cương")
    r["details_changes"] = det
    r.update({"tag": f"{slug}-{p_new['version']}", "previous_tag": f"{slug}-{p_old['version']}",
              "name": p_new.get("name", p_new["program"]), "first_release": False, "commit": "",
              "date": datetime.now(timezone.utc).strftime("%Y-%m-%d")})

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{slug}-{p_old['version']}-den-{p_new['version']}"
    out_file = lambda ext: out / f"{stem}.{ext}"   # with_suffix sẽ cắt mất ".4" trong số phiên bản
    out_file("json").write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    out_file("md").write_text(report.to_markdown(r) + details_md(det), encoding="utf-8")
    html = out_file("html")
    html.write_text(report.render_report(r, slug, standalone=True, extra=details_html(det)), encoding="utf-8")
    print(f"{p_new['program']} {p_old['version']} → {p_new['version']}: rủi ro {r['risk']}, {len(r['changes'])} thay đổi "
          f"lộ trình, {len(det)} môn đổi đề cương, {len(r['validation'])} lỗi.")
    print(f"Đã viết {html}, .json, .md")
    if not args.no_pdf:
        import pdf as pdftool
        pdftool.to_pdf(pdftool.find_chrome(), html, out_file("pdf"))
        print(f"Đã viết {out_file('pdf')}")
    return 1 if r["validation"] else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="data", help="dữ liệu trong repo (cho export và tag:)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="xuất gói JSON từ dữ liệu trong repo")
    e.add_argument("--program", required=True)
    e.add_argument("--ref", help="tag hoặc commit (mặc định: thư mục data hiện tại)")
    e.add_argument("--out")
    p = sub.add_parser("pdf", help="kiểm tra gói và build PDF chương trình")
    p.add_argument("bundle")
    p.add_argument("--out", default="build")
    p.add_argument("--no-pdf", action="store_true", help="chỉ ghi HTML")
    c = sub.add_parser("compare", help="đánh giá thay đổi giữa hai gói")
    c.add_argument("old", help="file JSON hoặc tag:<tag>")
    c.add_argument("new")
    c.add_argument("--out", default="build")
    c.add_argument("--subscribers", default="subscribers.yaml")
    c.add_argument("--no-pdf", action="store_true")
    args = ap.parse_args()
    try:
        return {"export": cmd_export, "pdf": cmd_pdf, "compare": cmd_compare}[args.cmd](args)
    except BundleError as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
