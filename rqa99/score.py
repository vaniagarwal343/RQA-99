"""Scores, bootstrap intervals and per-config metrics.

FOUND (headline), per question: checkable items supported by at least one kept
document whose fetch succeeded, divided by checkable items. HANDED_OVER: the
same on the text the API itself returned for kept results. SURVEYS_KEPT:
FOUND computed on the list before the survey/review step. A failed API call
(after retries) scores 0 for that question and is reported.
Means over questions with a 95% bootstrap interval (questions resampled,
10,000 draws, fixed seed); pairwise FOUND differences with a paired bootstrap.
"""

from __future__ import annotations

import random
import statistics
from itertools import combinations

N_DRAWS = 10_000


def question_scores(rec: dict, n_items: int, found: dict, handed: dict, text_hash) -> dict:
    """Per-question scores for one config. found: key -> set of supported item
    numbers; handed: text hash -> set of supported item numbers."""
    if rec.get("failed"):
        return {"failed": True, "FOUND": 0.0, "HANDED_OVER": 0.0, "SURVEYS_KEPT": 0.0, "supporting": {}}
    by_rank = {d["rank"]: d for d in rec["docs"]}
    kept = [by_rank[r] for r in rec["kept_ranks"]]
    pre = [by_rank[r] for r in rec["pre_survey_ranks"]]
    f_items, h_items, s_items, supporting = set(), set(), set(), {}
    for d in kept:
        if d.get("fetch_ok"):
            got = found.get(d["key"], set())
            f_items |= got
            supporting[d["key"]] = got
        if (d.get("api_text") or "").strip():
            h_items |= handed.get(text_hash(d["api_text"]), set())
    for d in pre:
        if d.get("fetch_ok"):
            s_items |= found.get(d["key"], set())
    return {"failed": False, "FOUND": len(f_items) / n_items, "HANDED_OVER": len(h_items) / n_items,
            "SURVEYS_KEPT": len(s_items) / n_items, "supporting": supporting}


def bootstrap_ci(values: list[float], seed: str, draws: int = N_DRAWS) -> tuple[float, float, float]:
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(draws))
    return statistics.fmean(values), means[int(0.025 * draws)], means[int(0.975 * draws) - 1]


def paired_bootstrap(a: list[float], b: list[float], seed: str, draws: int = N_DRAWS) -> tuple[float, float, float]:
    assert len(a) == len(b)
    d = [x - y for x, y in zip(a, b)]
    return bootstrap_ci(d, seed, draws)


def pairwise(scores: dict[str, list[float]], seed: str, draws: int = N_DRAWS) -> list[dict]:
    rows = []
    for x, y in combinations(sorted(scores), 2):
        mean, lo, hi = paired_bootstrap(scores[x], scores[y], f"{seed}:pair:{x}:{y}", draws)
        verdict = f"{x} higher" if lo > 0 else (f"{y} higher" if hi < 0 else "tie")
        rows.append({"a": x, "b": y, "diff_mean": mean, "ci_low": lo, "ci_high": hi, "verdict": verdict})
    return rows
