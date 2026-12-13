"""Judge agreement and quote-match for a judged run. Reporting only (added in
RQA-50 as its amendment 2; part of RQA-100's code from the start): reads the
judgments already made and changes no judgment or score.

  judge_agreement.py --tag main --out results

Pairs every point the second judge judged (codex-sample.jsonl on the main run,
codex.jsonl on the pilot) with the main judge's verdict on the same point of
the same unit (question, kind, document), matched by item number. Agreement is
on the final verdict (supported = claimed with a verified quote); kappa is
Cohen's. Quote-match: verified yes / claimed yes. Writes judge_agreement.csv
and judge_quote_match.csv and adds both tables to RESULTS.md when it exists;
run it after score_run.py, which rewrites RESULTS.md.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from rqa100 import pipeline
from rqa100.data import ROOT

MAIN = "claude.jsonl"
SECOND = ("codex.jsonl", "codex-sample.jsonl")
MARK = "<!-- judge_agreement.py -->"


def load(path: Path) -> dict:
    out = {}
    for j in map(json.loads, open(path)):
        k = (j["qid"], j["kind"], j["key"])
        if k in out:
            raise ValueError(f"unit judged twice in {path.name}: {k}")
        out[k] = j
    return out


def kappa(pairs: list[tuple[bool, bool]]) -> float:
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def pairs_for(main: dict, second: dict, kind: str | None = None) -> list[tuple[bool, bool]]:
    """(main, second) verdicts for every point the second judge judged."""
    out = []
    for k, s in sorted(second.items()):
        if kind not in (None, k[1]):
            continue
        if k not in main:
            raise ValueError(f"unit judged by the second judge only: {k}")
        m = {p["n"]: p["supported"] for p in main[k]["points"]}
        o = {p["n"]: p["supported"] for p in s["points"]}
        if m.keys() != o.keys():
            raise ValueError(f"judges judged different points for {k}")
        out += [(m[n], o[n]) for n in sorted(m)]
    return out


def agreement_rows(main: dict, second: dict) -> list[dict]:
    rows = []
    for kind in ("found", "handed_over", None):
        pairs = pairs_for(main, second, kind)
        if not pairs:
            continue
        both = sum(a and b for a, b in pairs)
        main_only = sum(a and not b for a, b in pairs)
        second_only = sum(b and not a for a, b in pairs)
        neither = len(pairs) - both - main_only - second_only
        rows.append({"subset": kind or "all", "documents": sum(kind in (None, k[1]) for k in second),
                     "point_judgments": len(pairs), "both_yes": both, "claude_only_yes": main_only,
                     "codex_only_yes": second_only, "both_no": neither,
                     "agreement": round((both + neither) / len(pairs), 4), "kappa": round(kappa(pairs), 4),
                     "claude_yes": both + main_only, "codex_yes": both + second_only})
    return rows


def quote_row(judged: dict, scope: str) -> dict:
    pts = [p for j in judged.values() for p in j["points"]]
    claimed = sum(p["claimed"] for p in pts)
    verified = sum(p["supported"] for p in pts)
    return {"judge": "+".join(sorted({j["judge"] for j in judged.values()})),
            "model": "+".join(sorted({j["model"] for j in judged.values()})), "scope": scope,
            "documents": len(judged), "point_judgments": len(pts), "claimed_yes": claimed,
            "quote_verified": verified, "quote_match": round(verified / claimed, 4) if claimed else None}


def tables(agree: list[dict], quotes: list[dict]) -> str:
    md = ["| subset | documents | point judgments | agreement | kappa | claude yes | codex yes |",
          "|---|---:|---:|---:|---:|---:|---:|"]
    md += [f"| {r['subset']} | {r['documents']} | {r['point_judgments']} | {r['agreement']:.3f} | {r['kappa']:.3f} "
           f"| {r['claude_yes']} | {r['codex_yes']} |" for r in agree]
    md += ["", "| judge | model | scope | documents | claimed yes | quote verified | quote-match |",
           "|---|---|---|---:|---:|---:|---:|"]
    md += [f"| {r['judge']} | {r['model']} | {r['scope']} | {r['documents']} | {r['claimed_yes']} "
           f"| {r['quote_verified']} | {r['quote_match']:.3f} |" for r in quotes]
    return "\n".join(md) + "\n"


def write_section(path: Path, section: str) -> None:
    """Put the tables after the scorer's tables, replacing an earlier copy."""
    head = path.read_text().split(MARK)[0].rstrip("\n")
    path.write_text((head + "\n\n" if head else "") + MARK + "\n" + section)


def write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    jdir = pipeline.RUNS / args.tag / "judgments"
    names = [n for n in SECOND if (jdir / n).exists()]
    if len(names) != 1:
        sys.exit(f"expected one second-judge file in {jdir}, found {names or 'none'}")
    main_j, second = load(jdir / MAIN), load(jdir / names[0])
    sampled = names[0].endswith("-sample.jsonl")
    agree = agreement_rows(main_j, second)
    quotes = [quote_row(main_j, "all")]
    if sampled:
        quotes.append(quote_row({k: main_j[k] for k in second}, "sample"))
    quotes.append(quote_row(second, "sample" if sampled else "all"))
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "judge_agreement.csv", agree)
    write_csv(out / "judge_quote_match.csv", quotes)
    if (out / "RESULTS.md").exists():
        write_section(out / "RESULTS.md", tables(agree, quotes))
    else:
        print(f"no RESULTS.md in {out}: tables not added")
    for r in agree + quotes:
        print(r)
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
