"""Processing steps 1-6 for every result list of a run (parallel, cached)."""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from rqa100 import pipeline, process


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    ctx = pipeline.make_context()
    recs = list(pipeline.raw_records(args.tag))

    def run(rec):
        path = pipeline.processed_path(args.tag, rec["qid"], rec["api"])
        if path.exists():
            return rec["qid"], rec["api"], "cached"
        if not rec["ok"]:
            out = {"failed": True, "error": rec["error"]}
        else:
            out = process.process_list(rec["api"], rec["question"], rec["response"], ctx)
        out.update(qid=rec["qid"], api=rec["api"], tag=args.tag)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False))
        return rec["qid"], rec["api"], out.get("removed_counts", "FAILED")

    with ThreadPoolExecutor(args.workers) as ex:
        for qid, api, info in ex.map(run, recs):
            print(qid, api, info, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
