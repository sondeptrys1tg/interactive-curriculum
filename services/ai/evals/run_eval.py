#!/usr/bin/env python3
"""Đánh giá AI với Claude thật: tỉ lệ bản AI qua bộ kiểm, độ đúng hỏi đáp, chi phí.

Tốn tiền (vài cent mỗi lần với claude-opus-5-5). Cần ANTHROPIC_API_KEY (hoặc AI_PROVIDER=bedrock và quyền AWS)
và dữ liệu đã phát hành (CURRICULUM_DIR hoặc mặc định đọc Pages).

    cd services/ai && python evals/run_eval.py --out eval.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import curriculum, messages, qa
from app.llm import Claude


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=Path(__file__).with_name("cases.yaml"))
    ap.add_argument("--out")
    args = ap.parse_args()
    cases = yaml.safe_load(Path(args.cases).read_text(encoding="utf-8"))
    claude, store = Claude(), curriculum.Store.from_env()
    if not claude.enabled:
        sys.exit("AI đang tắt: đặt ANTHROPIC_API_KEY hoặc AI_PROVIDER=bedrock.")
    results = []
    for case in cases.get("message", []):
        t = time.monotonic()
        out = messages.write(messages.ChangeMessageRequest(**case["request"]), claude)
        bad = [w for w in case.get("must_not", []) if w.lower() in (out.subject + out.text).lower()]
        ok = out.source == "ai" and not bad
        if case.get("must_not") and out.source == "template":
            ok = not bad          # ca chèn lệnh: bộ kiểm chặn được cũng là đạt
        results.append({"kind": "message", "id": case["id"], "ok": ok, "source": out.source, "notes": out.notes,
                        "seconds": round(time.monotonic() - t, 1), "text": out.text})
    for case in cases.get("ask", []):
        t = time.monotonic()
        out = qa.ask(qa.AskRequest(**case["request"]), store, claude)
        missing = [w for w in case.get("must", []) if w.lower() not in out.answer.lower()]
        ok = out.source == "ai" and out.found == case["found"] and not missing
        results.append({"kind": "ask", "id": case["id"], "ok": ok, "found": out.found, "missing": missing,
                        "notes": out.notes, "seconds": round(time.monotonic() - t, 1), "text": out.answer})
    passed = sum(r["ok"] for r in results)
    summary = {"model": claude.version, "passed": passed, "total": len(results), "calls": claude.calls,
               "usd": round(claude.spent, 4), "results": results}
    for r in results:
        print(f"{'ĐẠT ' if r['ok'] else 'TRƯỢT'} {r['kind']:7} {r['id']:26} {r['seconds']:>5}s {'; '.join(r['notes'])}")
    print(f"\n{passed}/{len(results)} đạt, {claude.calls} lần gọi, ~{summary['usd']} USD ({claude.version})")
    if args.out:
        Path(args.out).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
