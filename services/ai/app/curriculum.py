"""Chương trình đã phát hành, đọc từ JSON mà publish đưa lên GitHub Pages (hoặc một thư mục có cùng file).

AI chỉ trả lời theo bản **đã phát hành**, không theo bản nháp đang chờ duyệt.
Nguồn:
  CURRICULUM_DIR  thư mục có catalog.json và <ngành>.json (kết quả tools/export.py), dùng khi thử và trong CI
  CURRICULUM_URL  gốc trang Pages, mặc định https://sondeptrys1tg.github.io/interactive-curriculum
"""
import json
import os
import re
import threading
import time
from pathlib import Path

import httpx

PROGRAMS = ("cs", "ce", "ne", "ds")
CODE = re.compile(r"\b[A-Z]{2}\d{3}[A-Z]{2}\b")
REL = {"prerequisite": "tiên quyết", "previous": "học trước", "corequisite": "song hành"}
TTL = 600


class Unavailable(Exception):
    """Không đọc được dữ liệu chương trình."""


class Store:
    def __init__(self, directory=None, url=None, ttl=TTL):
        self.directory = Path(directory) if directory else None
        self.url = (url or "").rstrip("/")
        self.ttl = ttl
        self._cache, self._at = None, 0.0
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls):
        return cls(os.getenv("CURRICULUM_DIR") or None,
                   os.getenv("CURRICULUM_URL", "https://sondeptrys1tg.github.io/interactive-curriculum"))

    def _read(self, name):
        if self.directory:
            path = self.directory / name
            return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        r = httpx.get(f"{self.url}/{name}", timeout=10, follow_redirects=True)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def load(self):
        """{"catalog": {mã: môn}, "programs": {cs: {...}}}, có cache vài phút."""
        with self._lock:
            if self._cache and time.monotonic() - self._at < self.ttl:
                return self._cache
            try:
                cat = self._read("catalog.json")
                progs = {p: d for p in PROGRAMS if (d := self._read(f"{p}.json"))}
            except (httpx.HTTPError, OSError, ValueError) as e:
                if self._cache:
                    return self._cache          # nguồn lỗi tạm thời: dùng bản đã có
                raise Unavailable(f"Không đọc được dữ liệu chương trình: {e}") from e
            if not cat or not progs:
                raise Unavailable("Chưa có dữ liệu chương trình đã phát hành.")
            self._cache = {"catalog": {c["code"]: c for c in cat["courses"]}, "programs": progs}
            self._at = time.monotonic()
            return self._cache


def _code(item):
    return item.get("code") if isinstance(item, dict) else item


def relations(data, slug):
    """Danh sách (từ, tới, loại) của một ngành, gồm cả cặp lý thuyết + lab trong danh mục."""
    prog = data["programs"][slug]
    rels = [(r["from"], r["to"], r["type"]) for r in prog.get("relations", [])]
    for code, c in data["catalog"].items():
        for ref in c.get("corequisites", []):
            rels.append((ref, code, "corequisite"))
    return rels


def where(data, slug, code):
    for t in data["programs"][slug]["terms"]:
        if code in (_code(i) for i in t["courses"]):
            return t
    return None


def is_elective(data, slug, code):
    return any(code in (_code(i) for i in g.get("courses", [])) for g in data["programs"][slug].get("electives", []))


def context(data, slugs):
    """Dữ liệu chương trình dạng chữ gọn để đưa cho mô hình (ổn định theo thứ tự, để prompt caching trúng)."""
    cat, out = data["catalog"], []
    for slug in slugs:
        p = data["programs"][slug]
        rules = p.get("rules", {})
        out.append(f"# Ngành {p['program']} ({p.get('name', '')}), phiên bản {p['version']}")
        out.append(f"Quy định: kỳ chính {rules.get('min_credits_per_term')}-{rules.get('max_credits_per_term')} tín chỉ, "
                   f"kỳ hè tối đa {rules.get('max_credits_summer')}, tổng {rules.get('total_credits')} tín chỉ.")
        thesis = rules.get("thesis") or {}
        if thesis:
            out.append(f"Luận văn {thesis.get('course')}: cần tích lũy ít nhất {thesis.get('min_accumulated_credits')} tín chỉ.")
        for t in p["terms"]:
            items = []
            for i in t["courses"]:
                code = _code(i)
                if code:
                    items.append(f"{code} {cat.get(code, {}).get('name', '?')} ({cat.get(code, {}).get('credits', '?')} TC)")
                else:
                    items.append(f"[{i.get('label', 'Tự chọn')}, {i.get('credits')} TC]")
            kind = ", kỳ hè" if t.get("kind") == "summer" else ""
            out.append(f"Kỳ {t['term']} ({t.get('label', '')}{kind}): " + "; ".join(items))
        for g in p.get("electives", []):
            codes = [_code(i) for i in g.get("courses", [])]
            if codes:
                out.append(f"Nhóm tự chọn {g['group']}: " + "; ".join(f"{c} {cat.get(c, {}).get('name', '?')}" for c in codes))
            elif g.get("note"):
                out.append(f"Nhóm tự chọn {g['group']}: {g['note']}")
        out.append("Quan hệ: " + "; ".join(f"{a} -> {b} ({REL.get(t, t)})" for a, b, t in relations(data, slug)))
        out.append("")
    return "\n".join(out)


def facts(data, slug, code):
    """Câu trả lời không cần AI cho một mã môn trong một ngành."""
    cat = data["catalog"]
    name = cat.get(code, {}).get("name")
    if not name:
        return None
    p = data["programs"][slug]
    t = where(data, slug, code)
    head = f"{code} {name} ({cat[code]['credits']} TC)"
    if t:
        line = f"Ngành {p['program']} {p['version']}: {head} ở kỳ {t['term']} ({t.get('label', '')})."
    elif is_elective(data, slug, code):
        line = f"Ngành {p['program']} {p['version']}: {head} là môn tự chọn."
    else:
        return None
    rels = relations(data, slug)
    before = [f"{a} ({REL.get(k, k)})" for a, b, k in rels if b == code]
    after = [f"{b} ({REL.get(k, k)})" for a, b, k in rels if a == code]
    if before:
        line += f" Cần trước: {', '.join(before)}."
    if after:
        line += f" Là điều kiện của: {', '.join(after)}."
    return line
