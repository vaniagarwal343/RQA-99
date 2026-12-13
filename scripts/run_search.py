"""Call the six configs on a question set.

For each question, all six APIs are called back to back (within a minute or
two) in a seeded random order. Every call's full record (timestamp, request,
raw response, headers, latency, attempts, errors) is saved to
data/runs/<tag>/<qid>/<api>.json. Existing records are kept (resume); failures
are recorded, never dropped.

  run_search.py --set pilot --tag pilot
  run_search.py --set pilot --tag pilot-noblock --no-blocklist --n 3   (blocklist check)
  run_search.py --set main --tag main --retry-failed   (amendment 1: one same-day re-run of failed calls)
"""

from __future__ import annotations

import uuid
import argparse
import json
import random
import sys
import time

import httpx

from rqa100 import clients
from rqa100.data import CONFIG, ROOT, load_test
from rqa100.keys import load_keys

APIS = ["exa", "valyu", "parallel", "linkup", "keenable", "firecrawl"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["pilot", "main"], required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--no-blocklist", action="store_true")
    ap.add_argument("--n", type=int, default=None, help="seeded subset of n questions")
    ap.add_argument("--retry-failed", action="store_true",
                    help="amendment 1: call once more every recorded call that failed; the first attempt is kept in <qid>/first_attempts/")
    args = ap.parse_args()

    seed = json.loads((CONFIG / "seed.json").read_text())["seed"]
    qs = json.loads((CONFIG / "questions.json").read_text())[args.set]
    qids = [x["id"] for x in qs]
    if args.n:
        qids = sorted(random.Random(f"{seed}:subset:{args.tag}").sample(qids, args.n), key=qids.index)
    if args.set == "main":
        random.Random(f"{seed}:question-order:main").shuffle(qids)   # protocol D29: STOP 3's first 10 are a random mix
    text = {r["id"]: r["query"] for r in load_test()}
    apis, keys = clients.load_apis(), load_keys()
    out_dir = ROOT / "data" / "runs" / args.tag
    meta = {"tag": args.tag, "set": args.set, "blocklist": not args.no_blocklist, "questions": qids,
            "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "api_config": apis}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run_meta.json").write_text(json.dumps(meta, indent=1))
    with httpx.Client(timeout=clients.TIMEOUT_S) as client:
        for qid in qids:
            order = APIS[:]
            random.Random(f"{seed}:call-order:{args.tag}:{qid}").shuffle(order)
            for api in order:
                path = out_dir / qid / f"{api}.json"
                retry_of = None
                if path.exists():
                    if not args.retry_failed:
                        continue
                    old = json.loads(path.read_text())
                    if old.get("ok"):
                        continue
                    kept = out_dir / qid / "first_attempts" / f"{api}.json"
                    if kept.exists():
                        continue   # already retried once (amendment 1: one re-run only)
                    kept.parent.mkdir(parents=True, exist_ok=True)
                    kept.write_text(json.dumps(old, ensure_ascii=False))
                    retry_of = str(kept.relative_to(out_dir))
                    (out_dir / "processed" / qid / f"{api}.json").unlink(missing_ok=True)
                elif args.retry_failed:
                    continue
                rec = clients.call(api, text[qid], blocklist=None if args.no_blocklist else "configured",
                                   apis=apis, keys=keys, client=client)
                rec.update(qid=qid, tag=args.tag, call_order=order)
                if retry_of:
                    rec["retry_of"] = retry_of
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")  # unique per writer: identical units may run at once
                tmp.write_text(json.dumps(rec, ensure_ascii=False))
                tmp.replace(path)
                n = len(clients.result_items(api, rec["response"])) if rec["ok"] else 0
                print(f"{qid} {api:9s} HTTP {rec['status']} ok={rec['ok']} results={n} {rec['latency_s']}s"
                      + (f" ERROR {rec['error'][:120]}" if rec["error"] else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
