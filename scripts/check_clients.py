"""Live client checks on non-benchmark queries (none of the 58 drawn questions).

- default response shape, result count and returned text per API
- Exa: default vs highlights vs text (does asking for text change the results?)
- blocklist: the ResearchQA paper title with and without exclusions, per API
- Valyu include + exclude together; Linkup and Keenable path entries
- Parallel with a search query over its documented 200-character limit
Raw records go to data/checks/ (not committed).
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

from rqa100 import blocklist, clients
from rqa100.data import ROOT, load_valid

OUT = ROOT / "data" / "checks" / f"clients-{time.strftime('%Y-%m-%d')}.jsonl"
BL = clients.load_blocklist()
VALID = {q["id"]: q["query"] for q in load_valid()}
Q_NEUTRAL = VALID["174539437530671375-s0"]   # IL-6 / long COVID (validation split)
Q_LONG = VALID["174539436220603450-s15"]     # 242 characters (validation split)
Q_TITLE = ("ResearchQA: Evaluating Scholarly Question Answering at Scale Across 75 Fields "
           "with Survey-Mined Questions and Rubrics")


def exa_body(q, contents):
    b = clients.render(clients.load_apis()["exa"]["body"], q, BL)
    if contents:
        b["contents"] = contents
    return b


PLAN = [
    ("exa default", "exa", Q_NEUTRAL, BL, None),
    ("exa highlights", "exa", Q_NEUTRAL, BL, exa_body(Q_NEUTRAL, {"highlights": True})),
    ("exa text", "exa", Q_NEUTRAL, BL, exa_body(Q_NEUTRAL, {"text": True})),
    ("neutral, all 10 exclusions", "valyu", Q_NEUTRAL, BL, None),
    ("neutral, all 10 exclusions", "parallel", Q_NEUTRAL, BL, None),
    ("neutral, all 10 exclusions", "linkup", Q_NEUTRAL, BL, None),
    ("neutral, host exclusion", "keenable", Q_NEUTRAL, ["cylumn.com"], None),
    ("title, no exclusions", "exa", Q_TITLE, None, None),
    ("title, all 10 exclusions", "exa", Q_TITLE, BL, None),
    ("title, no exclusions", "valyu", Q_TITLE, None, None),
    ("title, all 10 exclusions", "valyu", Q_TITLE, BL, None),
    ("title, no exclusions", "parallel", Q_TITLE, None, None),
    ("title, all 10 exclusions", "parallel", Q_TITLE, BL, None),
    ("title, no exclusions", "linkup", Q_TITLE, None, None),
    ("title, all 10 exclusions", "linkup", Q_TITLE, BL, None),
    ("title, no exclusions", "keenable", Q_TITLE, None, None),
    ("title, host exclusion", "keenable", Q_TITLE, ["cylumn.com"], None),
    ("title, one path exclusion", "keenable", Q_TITLE, ["cylumn.com", "arxiv.org/abs/2509.00496"], None),
    ("long query (242 chars)", "parallel", Q_LONG, BL, None),
]


def summarize(label, api, rec):
    items = clients.result_items(api, rec["response"])
    lens = [len(i["text"] or "") for i in items]
    hits = [(i["url"], blocklist.match(i["url"] or "", BL)) for i in items]
    resp = rec["response"] if isinstance(rec["response"], dict) else {}
    extra = {k: resp.get(k) for k in ("warnings", "warning", "costDollars", "total_deduction_dollars", "usage",
                                      "results_by_source", "resolvedSearchType", "searchTime") if resp.get(k) is not None}
    print(f"\n[{api}] {label}: HTTP {rec['status']} ok={rec['ok']} empty={rec['empty_result']} "
          f"attempts={len(rec['attempts'])} latency={rec['latency_s']}s")
    if rec["error"]:
        print("   error:", rec["error"][:300])
    print(f"   results={len(items)} | text chars per result: "
          + (f"min {min(lens)} median {int(statistics.median(lens))} max {max(lens)}" if lens else "-"))
    for u, h in hits:
        print(f"   {'BLOCKLISTED ' + h if h else '-'} | {u}")
    if extra:
        print("   " + json.dumps(extra)[:600])
    return [u for u, _ in hits]


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    apis, urls = clients.load_apis(), {}
    with open(OUT, "a") as f:
        for label, api, q, bl, body in PLAN:
            rec = clients.call(api, q, blocklist=bl, body_override=body, apis=apis)
            rec["label"] = label
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            urls[(api, label)] = summarize(label, api, rec)
            time.sleep(0.5)
    a, b, c = (urls[("exa", k)] for k in ("exa default", "exa highlights", "exa text"))
    print("\nExa result lists identical with/without contents:", a == b == c,
          "| same set:", set(a) == set(b) == set(c))
    print("raw records:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
