"""Support judgments for a processed run.

  judge_run.py --tag pilot --judge claude
  judge_run.py --tag pilot --judge codex              (second judge, every unit)
  judge_run.py --tag main --judge codex --sample 0.1  (second judge, seeded 10%)

Units: every fetched pre-survey document once per question (FOUND and
SURVEYS_KEPT) and every kept result's API text once per question
(HANDED_OVER). Writes data/runs/<tag>/judgments/<judge>.jsonl.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from rqa100 import judge, pipeline
from rqa100.data import CONFIG, load_test


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--judge", choices=["claude", "codex"], required=True)
    ap.add_argument("--sample", type=float, default=1.0)
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--first", type=int, default=None, help="only the first N questions in run order (STOP 3)")
    args = ap.parse_args()
    seed = json.loads((CONFIG / "seed.json").read_text())["seed"]
    tags = json.loads((CONFIG / "rubric_tags.json").read_text())
    question = {r["id"]: r["query"] for r in load_test()}
    units = pipeline.judgment_units(pipeline.load_processed(args.tag))
    if args.first:
        order = json.loads((pipeline.RUNS / args.tag / "run_meta.json").read_text())["questions"][:args.first]
        units = {q: v for q, v in units.items() if q in set(order)}
    flat = [(qid, u) for qid in sorted(units) for u in sorted(units[qid], key=lambda u: (u["kind"], u["key"]))]
    if args.sample < 1.0:
        k = round(len(flat) * args.sample)
        flat = sorted(random.Random(f"{seed}:second-judge-sample:{args.tag}").sample(flat, k),
                      key=lambda x: (x[0], x[1]["kind"], x[1]["key"]))
    print(f"{len(flat)} units to judge with {args.judge}", flush=True)

    def run(item):
        qid, u = item
        pts = [t for t in tags[qid]["tags"] if t["checkable"]]
        r = judge.support(question[qid], [t["rubric_item"] for t in pts], u["text"], judge=args.judge)
        return {"qid": qid, "kind": u["kind"], "key": u["key"], "url": u["url"], "judge": args.judge,
                "model": r["model"], "effort": r["effort"], "n_chunks": r["n_chunks"], "text_chars": r["text_chars"],
                "points": [dict(n=t["n"], **{k: p[k] for k in ("supported", "quote", "claimed", "quote_mismatch")})
                           for t, p in zip(pts, r["points"])],
                "latency_s": round(sum(c["latency_s"] for c in r["calls"]), 3),
                "cost_usd": round(sum((c.get("cost_usd") or 0) for c in r["calls"]), 6),
                "rate_limit": (r["calls"][-1].get("rate_limit") if r["calls"] else None)}

    out = pipeline.RUNS / args.tag / "judgments" / f"{args.judge}{'' if args.sample >= 1 else '-sample'}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    workers = args.workers or (6 if args.judge == "claude" else 3)
    done = 0
    with ThreadPoolExecutor(workers) as ex, open(out, "w") as f:
        for rec in ex.map(run, flat):
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done += 1
            if done % 25 == 0:
                print(f"  {done}/{len(flat)}", flush=True)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
