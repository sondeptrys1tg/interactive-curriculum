#!/usr/bin/env python3
"""Đo phần S (app/hardening.py) trước/sau, không cần stack. Chạy từ services/delivery/:

    python experiments/security/measure.py [--out ket-qua.md]

1. Cửa sổ dùng lại (replay): một sự kiện bị bắt được, gửi lại sau Δ giây, dịch vụ có nhận chữ ký không?
   v1: luôn nhận (chỉ còn chống trùng theo id sự kiện). v2: chỉ nhận khi |Δ| ≤ SIGNATURE_TOLERANCE_SECONDS.
2. Chép bản mã sang dòng khác: bí mật kênh của khoa cntt chép sang dòng của khoa dtvt (hoặc kênh khác) có mở được không?
   Fernet: mở được. AEAD có AAD: bị chặn. Kèm tỉ lệ chặn khi lật ngẫu nhiên một bit của bản mã
   (cả hai cách đều có thẻ xác thực nên phải là 100%).
3. Chi phí: micro giây cho mỗi lần ký/kiểm và mã hóa/giải mã, để chứng minh tăng bảo mật không làm chậm đáng kể.

Hàm nào SON chưa viết thì cột "sau" ghi "chưa có code".
"""
import argparse
import base64
import os
import random
import sys
import timeit
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from cryptography.fernet import Fernet

from app import hardening
from app.crypto import Box, KeyError_, aad_for
from app.security import sign, verify

BODY = b'{"specversion":"1.0","id":"cs-2026.9","type":"curriculum.released","data":{"tag":"cs-2026.9"}}'
SECRET, T, TOL = "khoa-hmac", 1_767_000_000, 300
DELTAS = [0, 60, 299, 301, 3600, 86_400, 30 * 86_400]
CONF = {"bot_token": "123456:ABC-thu", "chat_id": "-100123"}
NA = "chưa có code"


def have(fn, *args):
    try:
        fn(*args)
        return True
    except NotImplementedError:
        return False


def replay():
    v2 = have(hardening.sign_v2, SECRET, BODY, T)
    header = hardening.sign_v2(SECRET, BODY, T) if v2 else None
    rows = ["| Gửi lại sau | v1 (hiện tại) | v2 (có thời điểm) |", "|---|---|---|"]
    for d in DELTAS:
        old = "nhận" if verify(SECRET, BODY, sign(SECRET, BODY)) else "từ chối"
        new = ("nhận" if hardening.verify_v2([SECRET], BODY, header, T + d, TOL) else "từ chối") if v2 else NA
        rows.append(f"| {human(d)} | {old} | {new} |")
    return rows


def human(s):
    for unit, n in (("ngày", 86_400), ("giờ", 3600), ("phút", 60)):
        if s >= n and s % n == 0:
            return f"{s // n} {unit}"
    return f"{s} giây"


def swap(flips=1000, seed=20261225):
    fkey = Fernet.generate_key().decode()
    akey = base64.urlsafe_b64encode(os.urandom(32)).decode()
    rnd = random.Random(seed)
    rows = ["| Thử | Fernet (hiện tại) | AES-256-GCM + AAD (sau) |", "|---|---|---|"]
    boxes = {"Fernet": Box(fkey)}
    if have(hardening.aead_seal, b"\0" * 32, b"x", b"a"):
        boxes["AEAD"] = Box(fkey, akey)
    res = {}
    for name, box in boxes.items():
        token = box.seal(CONF, aad_for("cntt", "telegram"))
        r = {}
        for label, aad in (("chép sang khoa khác", aad_for("dtvt", "telegram")),
                           ("chép sang kênh khác", aad_for("cntt", "email"))):
            try:
                box.open(token, aad)
                r[label] = "MỞ ĐƯỢC"
            except KeyError_:
                r[label] = "bị chặn"
        prefix = "v2." if token.startswith("v2.") else ""
        raw = base64.urlsafe_b64decode(token[len(prefix):])
        blocked = 0
        for _ in range(flips):
            b = bytearray(raw)
            b[rnd.randrange(len(b))] ^= 1 << rnd.randrange(8)
            try:
                box.open(prefix + base64.urlsafe_b64encode(bytes(b)).decode(), aad_for("cntt", "telegram"))
            except KeyError_:
                blocked += 1
        r[f"lật 1 bit ngẫu nhiên của bản mã ({flips} lần)"] = f"chặn {blocked / flips:.1%}"
        res[name] = r
    for label in res["Fernet"]:
        rows.append(f"| {label} | {res['Fernet'][label]} | {res.get('AEAD', {}).get(label, NA)} |")
    return rows


def cost(n=20_000):
    def us(stmt):
        return f"{min(timeit.repeat(stmt, number=n, repeat=3)) / n * 1e6:.1f} µs"
    rows = ["| Thao tác | Hiện tại | Sau |", "|---|---|---|"]
    sig = sign(SECRET, BODY)
    rows.append(f"| Kiểm chữ ký sự kiện | {us(lambda: verify(SECRET, BODY, sig))} | "
                + (us(lambda: hardening.verify_v2([SECRET], BODY, h2, T, TOL))
                   if have(hardening.sign_v2, SECRET, BODY, T) and (h2 := hardening.sign_v2(SECRET, BODY, T))
                   else NA) + " |")
    fkey = Fernet.generate_key().decode()
    fb, tok = Box(fkey), Box(fkey).seal(CONF)
    aad = aad_for("cntt", "telegram")
    if have(hardening.aead_seal, b"\0" * 32, b"x", b"a"):
        ab = Box(fkey, base64.urlsafe_b64encode(os.urandom(32)).decode())
        atok = ab.seal(CONF, aad)
        seal_after, open_after = us(lambda: ab.seal(CONF, aad)), us(lambda: ab.open(atok, aad))
    else:
        seal_after = open_after = NA
    rows.append(f"| Mã hóa bí mật kênh | {us(lambda: fb.seal(CONF))} | {seal_after} |")
    rows.append(f"| Giải mã bí mật kênh | {us(lambda: fb.open(tok))} | {open_after} |")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out")
    args = ap.parse_args()
    md = "\n".join([f"### 1. Dùng lại sự kiện bị bắt (tolerance {TOL} giây)", "", *replay(), "",
                    "### 2. Chép bản mã bí mật kênh của khoa cntt, kênh telegram", "", *swap(), "",
                    "### 3. Chi phí mỗi thao tác (máy này)", "", *cost()])
    print(md)
    if args.out:
        Path(args.out).write_text(md + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
