"""Draw the RQA-100 questions, excluding RQA-50's 58 (tags each walked question on demand).

Writes config/questions.json and config/rubric_tags.json. Re-running reuses
the tag cache (data/cache/tags), so the draw is reproducible from it.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from rqa100 import claude_cli, draw, tagging
from rqa100.data import CONFIG, ROOT, load_test

CACHE = ROOT / "data" / "cache" / "tags"


def main() -> int:
    seed = json.loads((CONFIG / "seed.json").read_text())["seed"]
    dataset = json.loads((CONFIG / "dataset.json").read_text())
    records = load_test()
    by_id = {r["id"]: r for r in records}
    excluded = set(json.loads((CONFIG / "excluded_rqa50.json").read_text())["ids"])
    skip = {x["id"]: x["reason"] for x in json.loads((CONFIG / "skipped_questions.json").read_text())["questions"]}
    p = draw.plan(records, seed, exclude=excluded)
    tag_records: dict[str, dict] = {}

    def run_domain(d: str) -> tuple[str, dict]:
        def n_checkable(qid: str) -> int:
            rec = tagging.tag_question(by_id[qid], CACHE)
            tag_records[qid] = rec
            print(f"  tagged {d[:22]:22s} {qid} {rec['n_checkable']}/{rec['n_items']}", flush=True)
            return rec["n_checkable"]
        return d, draw.walk_domain(p["orders"][d], p["main_quota"][d], p["pilot_quota"][d], n_checkable, skip)

    with ThreadPoolExecutor(len(p["domains"])) as ex:
        walks = dict(ex.map(run_domain, p["domains"]))

    main = [{"id": x["id"], "general_domain": d, "position": x["position"], "n_checkable": x["n_checkable"]}
            for d in p["domains"] for x in walks[d]["main"]]
    pilot = [{"id": x["id"], "general_domain": d, "position": x["position"], "n_checkable": x["n_checkable"]}
             for d in p["domains"] for x in walks[d]["pilot"]]
    out = {
        "created": datetime.now(timezone.utc).isoformat(),
        "seed": seed,
        "excluded": {"file": "config/excluded_rqa50.json", "n": len(excluded)},
        "skipped": {"file": "config/skipped_questions.json", "ids": sorted(skip)},
        "dataset": {k: dataset[k] for k in ("source", "revision", "split", "sha256")},
        "rule": {"min_checkable": draw.MIN_CHECKABLE, "main_total": draw.MAIN_TOTAL, "pilot_total": draw.PILOT_TOTAL},
        "tagger": {"model": claude_cli.MODEL, "effort": claude_cli.EFFORT, "prompt_key": tagging.prompt_key(),
                   "prompt": "prompts/tagging_system.md"},
        "domain_sizes": {d: len(p["orders"][d]) for d in p["domains"]},
        "main_quota": p["main_quota"],
        "pilot_quota": p["pilot_quota"],
        "extra_main_domains": p["extra_main_domains"],
        "extra_pilot_domains": p["extra_pilot_domains"],
        "per_domain": {d: {k: walks[d][k] for k in ("walked", "main_shortfall", "pilot_shortfall")}
                       | {"rejected": walks[d]["rejected"]} for d in p["domains"]},
        "main": main,
        "pilot": pilot,
    }
    (CONFIG / "questions.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    tags_out = {qid: {k: v for k, v in rec.items()} | {"query": by_id[qid]["query"]}
                for qid, rec in sorted(tag_records.items())}
    (CONFIG / "rubric_tags.json").write_text(json.dumps(tags_out, indent=1, ensure_ascii=False) + "\n")
    print(f"main {len(main)} | pilot {len(pilot)} | walked {sum(w['walked'] for w in walks.values())} | "
          f"rejected {sum(len(w['rejected']) for w in walks.values())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
