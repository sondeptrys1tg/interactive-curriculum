#!/usr/bin/env python3
"""Sinh dữ liệu thử tải: N người nhận giả (mặc định 10.000) và 4 sự kiện phát hành (cs, ce, ne, ds) dựa trên
chương trình thật trong curriculum/data/programs. Cố định seed nên mỗi lần chạy ra đúng cùng một tập dữ liệu.

Tỉ lệ (theo buổi họp 30/11: 10.000 người, nhiều khoa, kênh Việt Nam):
    90% sinh viên chia đều 4 ngành; kế hoạch học = các môn từ kỳ bắt đầu ngẫu nhiên (1..8) tới hết, như sinh viên
        đang ở các khóa khác nhau; 10% chọn nhận mọi lần phát hành của ngành mình
     6% giảng viên: 2-4 môn chuyên ngành; 20% theo dõi cả ngành của mình
     4% người theo dõi (trưởng khoa, phòng đào tạo...): 60% theo dõi 1-2 ngành, 40% theo dõi 3 môn
    Kênh: email 100%, Zalo 30%, Messenger 20%, Telegram 10%. 15% chọn bản tin tuần thay vì nhận ngay.
Email đều ở miền example.test (RFC 2606), không gửi ra ngoài được.

    python tests/load/seed.py --recipients 10000 --out people.json     # xem thử dữ liệu
"""
import argparse
import json
import random
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[4]
PROGRAMS = ("cs", "ce", "ne", "ds")
GENERAL = ("PE", "EN", "PT", "MA", "PH")   # môn chung (thể chất, tiếng Anh, chính trị, toán, lý): không dùng làm môn đổi


def load_programs(root=REPO):
    out = {}
    for p in PROGRAMS:
        data = yaml.safe_load((root / "curriculum" / "data" / "programs" / f"{p}.yaml").read_text(encoding="utf-8"))
        out[p] = {"version": str(data["version"]),
                  "terms": {t["term"]: [c for c in t.get("courses", []) if isinstance(c, str)] for t in data["terms"]}}
    return out


def major(courses):
    return [c for c in courses if not c.startswith(GENERAL)]


def people(n=10_000, seed=2026, programs=None):
    """{students, teachers, followers} cùng dạng body của POST /subscribers/import."""
    programs = programs or load_programs()
    rnd = random.Random(seed)
    n_teachers, n_followers = round(n * 0.06), round(n * 0.04)
    n_students = n - n_teachers - n_followers
    out = {"students": [], "teachers": [], "followers": []}

    def contact(pid, i):
        p = {"id": pid, "name": f"Người thử {pid}", "email": f"{pid.lower()}@load.example.test", "channels": ["email"]}
        if rnd.random() < 0.30:
            p["zalo_user_id"], p["channels"] = f"z{i}", p["channels"] + ["zalo"]
        if rnd.random() < 0.20:
            p["messenger_psid"], p["channels"] = f"m{i}", p["channels"] + ["messenger"]
        if rnd.random() < 0.10:
            p["telegram_chat_id"], p["channels"] = str(700_000 + i), p["channels"] + ["telegram"]
        if rnd.random() < 0.15:
            p["frequency"] = "weekly"
        return p

    i = 0
    for k in range(n_students):
        i += 1
        prog = PROGRAMS[k % len(PROGRAMS)]
        terms = programs[prog]["terms"]
        start = rnd.randint(1, 8)
        p = contact(f"L{i:05d}", i)
        p.update(program=prog.upper(), plan=[c for t in sorted(terms) if t >= start for c in terms[t]])
        if rnd.random() < 0.10:
            p["mode"] = "all"
        out["students"].append(p)
    for _ in range(n_teachers):
        i += 1
        prog = rnd.choice(PROGRAMS)
        pool = sorted({c for cs in programs[prog]["terms"].values() for c in major(cs)})
        p = contact(f"G{i:05d}", i)
        p["courses"] = rnd.sample(pool, rnd.randint(2, 4))
        if rnd.random() < 0.20:
            p.update(mode="all", programs=[prog])
        out["teachers"].append(p)
    for _ in range(n_followers):
        i += 1
        p = contact(f"T{i:05d}", i)
        if rnd.random() < 0.60:
            p.update(mode="all", programs=rnd.sample(PROGRAMS, rnd.randint(1, 2)))
        else:
            prog = rnd.choice(PROGRAMS)
            pool = sorted({c for t in (3, 4, 5, 6) for c in major(programs[prog]["terms"].get(t, []))})
            p["courses"] = rnd.sample(pool, min(3, len(pool)))
        out["followers"].append(p)
    return out


def event_data(program, version, programs=None, site="https://example.test"):
    """Phần data của sự kiện phát hành: đổi chỗ môn chuyên ngành đầu tiên của kỳ 3 và kỳ 4 (giống bản demo
    cs-2026.2 đổi IT013IU/IT089IU), kéo theo môn chuyên ngành đầu tiên của kỳ 6."""
    programs = programs or load_programs()
    terms = programs[program]["terms"]
    a, b, pulled = major(terms[3])[0], major(terms[4])[0], major(terms[6])[0]
    tag = f"{program}-{version}"
    changes = {"program": program.upper(), "from_version": programs[program]["version"], "to_version": version,
               "changes": [{"type": "moved", "course": a, "from_term": 3, "to_term": 4},
                           {"type": "moved", "course": b, "from_term": 4, "to_term": 3}],
               "affected_courses": [a, b]}
    report = {"downstream_courses": [{"course": pulled, "term": 6}], "details_changes": [], "tag": tag}
    return {"program": program, "version": version, "tag": tag, "changes": changes, "report": report,
            "links": {"site": f"{site}/{program}.html", "article": f"{site}/tin-tuc/{tag}.html"}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recipients", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", default="-")
    args = ap.parse_args()
    data = people(args.recipients, args.seed)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    if args.out == "-":
        print({k: len(v) for k, v in data.items()})
    else:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
