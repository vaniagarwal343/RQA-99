"""Seeded question draw.

1. Each general_domain's question IDs are sorted, then shuffled with one
   random.Random(seed) stream, domains taken in sorted order. Questions
   used by RQA-50 are then removed from each order (same seed as RQA-50, so
   the walk continues past them).
2. Main quota: 100 split as evenly as possible across domains; the remainder
   goes to domains drawn from the same stream. Pilot quota: 8, same rule.
3. Each domain is walked in its shuffled order. A question is tagged, and
   accepted only if it has at least MIN_CHECKABLE checkable items. Accepted
   questions fill the main quota first, then the pilot quota.
"""

from __future__ import annotations

import random
from collections.abc import Callable

MAIN_TOTAL = 100
PILOT_TOTAL = 8
MIN_CHECKABLE = 4


def plan(records: list[dict], seed: int, exclude: frozenset[str] | set[str] = frozenset()) -> dict:
    domains = sorted({r["general_domain"] for r in records})
    rng = random.Random(seed)
    orders = {}
    for d in domains:
        ids = sorted(r["id"] for r in records if r["general_domain"] == d)
        rng.shuffle(ids)
        orders[d] = [i for i in ids if i not in exclude]
    base, rem = divmod(MAIN_TOTAL, len(domains))
    extra_main = sorted(rng.sample(domains, rem))
    pbase, prem = divmod(PILOT_TOTAL, len(domains))
    extra_pilot = sorted(rng.sample(domains, prem))
    return {
        "domains": domains,
        "orders": orders,
        "main_quota": {d: base + (d in extra_main) for d in domains},
        "pilot_quota": {d: pbase + (d in extra_pilot) for d in domains},
        "extra_main_domains": extra_main,
        "extra_pilot_domains": extra_pilot,
    }


def walk_domain(order: list[str], main_quota: int, pilot_quota: int,
                n_checkable: Callable[[str], int], skip: dict[str, str] | None = None) -> dict:
    """Walk one domain's order; n_checkable(qid) tags the question on demand.

    skip maps question ids to a reason: each is rejected where the walk meets
    it, without being tagged (protocol D39).
    """
    skip = skip or {}
    main, pilot, rejected = [], [], []
    for pos, qid in enumerate(order):
        if len(main) >= main_quota and len(pilot) >= pilot_quota:
            break
        if qid in skip:
            rejected.append({"id": qid, "position": pos, "n_checkable": None, "skipped": skip[qid]})
            continue
        k = n_checkable(qid)
        if k >= MIN_CHECKABLE:
            (main if len(main) < main_quota else pilot).append({"id": qid, "position": pos, "n_checkable": k})
        else:
            rejected.append({"id": qid, "position": pos, "n_checkable": k})
    return {
        "main": main,
        "pilot": pilot,
        "rejected": rejected,
        "walked": len(main) + len(pilot) + len(rejected),
        "main_shortfall": main_quota - len(main),
        "pilot_shortfall": pilot_quota - len(pilot),
    }
