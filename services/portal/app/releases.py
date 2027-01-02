"""Trang Trạng thái phát hành: phiên bản nào đã tới kênh nào, và mất bao lâu từ lúc gửi duyệt.

Cổng web biết lúc gửi và lúc duyệt (bảng requests); Delivery Service biết lúc nhận sự kiện phát hành, lúc gửi từng kênh
và lúc LMS, Pages khớp (GET /releases). Ghép hai bên theo tag <ngành>-<phiên bản>, mỗi lần mở trang, không lưu lại.

    first_submitted ─► submitted ─► approved ─► received ─────► delivered
                       └── duyệt ──┘└ phát hành ┘└─ phân phối ─┘
    └──────────────────────────── tổng ──────────────────────────┘

Bị trả lại rồi gửi lại: "duyệt" tính từ lần gửi cuối, "tổng" tính từ lần gửi đầu.
"""
import csv
import io
from datetime import UTC, datetime
from statistics import median

LIMIT = 50
LABELS = {"email": "Email", "telegram": "Telegram", "teams": "Teams", "discord": "Discord", "zalo": "Zalo",
          "messenger": "Messenger", "lms": "LMS", "pages": "Trang web"}
# Trạng thái chung: (chữ, lớp màu của .badge)
STATES = {"unknown": ("Chưa rõ", ""), "none": ("Chưa phân phối", ""), "error": ("Có lỗi", "rejected"),
          "running": ("Đang phân phối", "submitted"), "done": ("Đã tới đủ kênh", "merged"),
          "superseded": ("Đã có bản mới hơn", ""), "empty": ("Không có kênh nhận", "")}
DURATIONS = ("approve", "publish", "distribute", "total")


def when(value):
    """datetime hoặc chuỗi ISO → datetime có múi giờ. SQLite trả giờ UTC không kèm múi giờ."""
    if not value:
        return None
    t = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def duration(seconds):
    """Số giây → "45 giây", "12 phút", "3 giờ 5 phút", "2 ngày 4 giờ"."""
    if seconds is None:
        return "–"
    s = round(seconds)
    if s < 60:
        return f"{s} giây"
    minutes = round(s / 60)
    if minutes < 60:
        return f"{minutes} phút"
    big, small, names = (*divmod(minutes, 60), ("giờ", "phút")) if minutes < 24 * 60 else \
        (*divmod(round(minutes / 60), 24), ("ngày", "giờ"))
    return f"{big} {names[0]}" + (f" {small} {names[1]}" if small else "")


def between(a, b):
    """Số giây từ a tới b; None khi thiếu một đầu, hoặc b trước a (ví dụ phát hành ngoài cổng web rồi mới có yêu cầu)."""
    if a is None or b is None or b < a:
        return None
    return (b - a).total_seconds()


def channel_cell(c):
    sent = f"{c['sent']}/{c['total']}"
    if c["dead"]:
        return {"kind": "rejected", "text": f"Lỗi {c['dead']}/{c['total']}", "at": when(c["last_sent_at"]), "state": "error"}
    if c["waiting"]:
        return {"kind": "submitted", "text": f"Đang gửi {sent}", "at": when(c["last_sent_at"]), "state": "running"}
    return {"kind": "merged", "text": f"Đã gửi {sent}", "at": when(c["last_sent_at"]), "state": "done",
            "arrived": True}


def target_cell(t):
    kind, text, state = {
        "in_sync": ("merged", "Đã cập nhật", "done"),
        "replaced": ("", "Đã có bản mới hơn", "done"),
        "skipped": ("", "Bỏ qua, đã có bản mới hơn", "superseded"),
        "failing": ("rejected", "Lỗi, đang thử lại", "error"),
        "waiting": ("submitted", "Chờ bản mới", "running"),
    }.get(t["status"], ("submitted", "Đang cập nhật", "running"))
    arrived = t["synced_at"] is not None   # đã khớp ít nhất một lần; đích sập sau đó không xóa mốc này
    if arrived and state == "error":
        text = "Đã tới, nay đang lỗi"
    return {"kind": kind, "text": text, "at": when(t["synced_at"]), "state": state, "arrived": arrived,
            "title": t.get("last_error") or ""}


def build(requests, sent, known=True):
    """Ghép yêu cầu đã duyệt (có phát hành) với số liệu của Delivery Service. Bản mới nhất trước, tối đa LIMIT.

    known=False: không đọc được Delivery Service, nên không kết luận là "chưa phân phối"."""
    rows = {}
    for r in requests:
        if r["release"]:
            tag = f"{r['program']}-{r['release']['version']}"
            rows[tag] = {"tag": tag, "program": r["program"], "version": r["release"]["version"], "request": r["id"],
                         "first_submitted": when(r["first_submitted_at"]), "submitted": when(r["submitted_at"]),
                         "approved": when(r["approved_at"]), "received": None, "cells": {}, "digest": 0}
    for d in sent:
        row = rows.setdefault(d["tag"], {"tag": d["tag"], "program": d["program"], "version": d["version"], "request": None,
                                         "first_submitted": None, "submitted": None, "approved": None})
        row.update(received=when(d["received_at"]), digest=d["digest"],
                   cells={**{c["channel"]: channel_cell(c) for c in d["channels"]},
                          **{t["target"]: target_cell(t) for t in d["targets"]}})
    for row in rows.values():
        states = {c["state"] for c in row["cells"].values()}
        if row["received"] is None:
            row["state"] = "none" if known else "unknown"
        else:
            row["state"] = next((s for s in ("error", "running", "superseded", "done") if s in states), "empty")
        # Mốc "tới kênh cuối" tính theo việc đã tới, không theo trạng thái lúc này: LMS nhận xong rồi hôm sau mới sập thì
        # thời gian phân phối của bản đó vẫn giữ nguyên.
        arrived = row["cells"] and all(c.get("arrived") for c in row["cells"].values())
        row["delivered"] = max(c["at"] for c in row["cells"].values()) if arrived else None
        row["label"], row["kind"] = STATES[row["state"]]
        row["approve"] = between(row["submitted"], row["approved"])
        row["publish"] = between(row["approved"], row["received"])
        row["distribute"] = between(row["received"], row["delivered"])
        row["total"] = between(row["first_submitted"], row["delivered"])
    oldest = datetime.min.replace(tzinfo=UTC)
    return sorted(rows.values(), key=lambda r: r["received"] or r["approved"] or oldest, reverse=True)[:LIMIT]


def columns(rows):
    """Chỉ hiện cột của kênh, hệ thống đích đã có ít nhất một bản phát hành đi qua."""
    used = {k for r in rows for k in r["cells"]}
    return [k for k in LABELS if k in used] + sorted(used - LABELS.keys())


def summary(rows):
    """Trung vị từng chặng (kèm số bản tính được) và số bản đang có lỗi."""
    out = {"errors": sum(r["state"] == "error" for r in rows), "running": any(r["state"] == "running" for r in rows)}
    for k in DURATIONS:
        values = [r[k] for r in rows if r[k] is not None]
        out[k] = {"median": median(values) if values else None, "n": len(values)}
    return out


def to_csv(rows):
    """Một dòng mỗi bản phát hành: thời điểm ISO (UTC), số giây từng chặng, trạng thái và thời điểm từng kênh."""
    cols, buf = columns(rows), io.StringIO()
    w = csv.writer(buf)
    stamps = ("first_submitted", "submitted", "approved", "received", "delivered")
    w.writerow(["tag", "program", "version", "request", "state", *(f"{s}_at" for s in stamps),
                *(f"{d}_seconds" for d in DURATIONS), *(f"{c}_{x}" for c in cols for x in ("state", "at"))])

    def iso(t):
        return t.astimezone(UTC).isoformat(timespec="seconds") if t else ""
    for r in rows:
        cells = []
        for c in cols:
            cell = r["cells"].get(c)
            cells += [cell["text"], iso(cell["at"])] if cell else ["", ""]
        w.writerow([r["tag"], r["program"], r["version"], r["request"] or "", r["state"], *(iso(r[s]) for s in stamps),
                    *("" if r[d] is None else round(r[d], 1) for d in DURATIONS), *cells])
    return "\ufeff" + buf.getvalue()   # BOM để Excel đọc đúng tiếng Việt
