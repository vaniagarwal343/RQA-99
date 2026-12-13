"""STOP 1 report: per-domain counts, a seeded sample of 30 tagged items, every
not-checkable item, and any domain that could not fill its quota."""

from __future__ import annotations

import json
import random
from collections import Counter

from rqa100.data import CONFIG


def main() -> None:
    q = json.loads((CONFIG / "questions.json").read_text())
    tags = json.loads((CONFIG / "rubric_tags.json").read_text())
    role = {x["id"]: "main" for x in q["main"]} | {x["id"]: "pilot" for x in q["pilot"]}

    print("## Per-domain counts")
    print("| domain | test-split size | main quota | main | pilot quota | pilot | walked | rejected |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    main_c = Counter(x["general_domain"] for x in q["main"])
    pilot_c = Counter(x["general_domain"] for x in q["pilot"])
    for d in sorted(q["main_quota"]):
        pd = q["per_domain"][d]
        print(f"| {d} | {q['domain_sizes'][d]} | {q['main_quota'][d]} | {main_c[d]} | {q['pilot_quota'][d]} | "
              f"{pilot_c[d]} | {pd['walked']} | {len(pd['rejected'])} |")
    print(f"| **total** | {sum(q['domain_sizes'].values())} | {sum(q['main_quota'].values())} | {len(q['main'])} | "
          f"{sum(q['pilot_quota'].values())} | {len(q['pilot'])} | {sum(v['walked'] for v in q['per_domain'].values())} | "
          f"{sum(len(v['rejected']) for v in q['per_domain'].values())} |")
    print(f"\nextra main question -> {q['extra_main_domains']}; extra pilot question -> {q['extra_pilot_domains']}")
    short = {d: v for d, v in q["per_domain"].items() if v["main_shortfall"] or v["pilot_shortfall"]}
    print("domains that could not fill a quota:", short or "none")

    items = [(qid, t) for qid, rec in tags.items() for t in rec["tags"]]
    n_c = sum(t["checkable"] for _, t in items)
    print(f"\n## Tagging totals\nquestions tagged {len(tags)} | items {len(items)} | checkable {n_c} | not checkable {len(items) - n_c}")
    per_q = Counter(rec["n_checkable"] for rec in tags.values())
    print("checkable items per question:", dict(sorted(per_q.items())))
    cost = sum(rec.get("cost_usd") or 0 for rec in tags.values())
    lat = sorted(rec["latency_s"] for rec in tags.values())
    print(f"tagging calls: cost ${cost:.2f} (API-equivalent, CLI-reported) | latency median {lat[len(lat)//2]:.1f}s max {lat[-1]:.1f}s"
          f" | malformed retries {sum(len(rec['malformed_retries']) for rec in tags.values())}")

    rng = random.Random(f"{q['seed']}:stop1-sample")
    sample = rng.sample(items, 30)
    print("\n## 30 random tagged items (seeded)")
    for i, (qid, t) in enumerate(sample, 1):
        print(f"{i:2d}. [{'checkable' if t['checkable'] else 'NOT checkable'}] ({role[qid]}, {tags[qid]['general_domain']}) {t['rubric_item']}")
        print(f"    reason: {t['reason']}")

    print("\n## Every not-checkable item")
    for qid, t in items:
        if not t["checkable"]:
            print(f"- ({role[qid]}, {tags[qid]['general_domain']}, {qid}) {t['rubric_item']}\n    reason: {t['reason']}")


if __name__ == "__main__":
    main()
