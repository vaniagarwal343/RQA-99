"""Score a judged run and write the output files.

  score_run.py --tag main  --out results
  score_run.py --tag pilot --out data/runs/pilot/report   (pilot never goes to results/)

Writes results.json, table.csv, pairwise.csv, per_domain.csv, per_question.csv,
removals.csv, flags.csv, judgments.jsonl and RESULTS.md (tables only).
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from rqa99 import pipeline, score
from rqa99.data import CONFIG, ROOT

APIS = ["exa", "valyu", "parallel", "linkup", "keenable", "firecrawl"]
FLAG_SHARE = 0.60
SETTINGS_NOTE = ('**Settings note.** All six APIs were called on their normal search endpoint with the raw question. Exa (`category: "publication"`) and Valyu (`included_sources: ["academic"]`) ran with their research filters on. Parallel, Linkup, Keenable and Firecrawl searched the whole web at their defaults. Firecrawl offers a research filter (`categories: ["research"]`) that was not used. Compare Firecrawl with Parallel, Linkup and Keenable, not with Exa and Valyu. Exact requests are in `config/apis.json`.')   # presentation only; changes no score


def reported_cost(api: str, resp) -> tuple[float | None, str]:
    if not isinstance(resp, dict):
        return None, "none"
    if api == "exa":
        return (resp.get("costDollars") or {}).get("total"), "reported"
    if api == "valyu":
        return resp.get("total_deduction_dollars"), "reported"
    if api == "keenable":
        c = ((resp.get("usage") or {}).get("cost") or {}).get("amount")
        return (float(c) if c is not None else None), "reported"
    if api == "firecrawl":
        credits = resp.get("creditsUsed")
        if credits is None:
            return None, "none"
        return credits * FIRECRAWL_USD_PER_CREDIT, "reported_credits_x_documented_rate"
    return None, "documented"


DOCUMENTED = {"parallel": 0.005, "linkup": 0.005}
FIRECRAWL_USD_PER_CREDIT = 19 / 5000   # protocol D37: Hobby plan list price, $19/month for 5,000 credits (pricing effective 2026-09-04)
_STUDY_SIDE = ("credit", "quota", "billing", "payment", "api key", "api_key", "unauthorized", "insufficient")


def study_side(rec: dict) -> bool:
    """A failure caused by the study's own account (protocol D27): fix and re-run, never score 0."""
    if rec.get("status") in (401, 402):
        return True
    text = (rec.get("error") or "").lower()
    return rec.get("status") in (400, 403, 429) and any(w in text for w in _STUDY_SIDE)


def fetch_study_side(processed: dict) -> list[str]:
    """Page fetches that failed because the study's fetcher account ran out (amendment 3): fix and re-run, never score."""
    out = []
    for rec in processed.values():
        for d in rec.get("docs", []):
            f = d.get("fetch") or {}
            if not f.get("ok") and study_side({"status": f.get("status"), "error": json.dumps(f.get("error_body") or "")}):
                out.append(d["url"])
    return out


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("")
        return
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--first", type=int, default=None, help="only the first N questions in run order (STOP 3)")
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    seed = json.loads((CONFIG / "seed.json").read_text())["seed"]
    meta = json.loads((pipeline.RUNS / args.tag / "run_meta.json").read_text())
    qset = json.loads((CONFIG / "questions.json").read_text())[meta["set"]]
    domain = {x["id"]: x["general_domain"] for x in qset}
    gone = pipeline.dropped(args.tag)   # amendment 2
    qids = [q for q in meta["questions"] if q not in gone][: args.first or None]
    raw_all = list(pipeline.raw_records(args.tag))
    ours = [r for r in raw_all if not r["ok"] and study_side(r)]
    if ours:
        sys.exit("unfixed failures on the study's side (key, credits, quota): re-run these first: "
                 + ", ".join(f"{r['qid']}/{r['api']} ({r['error'][:60]})" for r in ours))
    tags = json.loads((CONFIG / "rubric_tags.json").read_text())
    n_items = {q: sum(t["checkable"] for t in tags[q]["tags"]) for q in qids}
    processed = pipeline.load_processed(args.tag)
    short = fetch_study_side(processed)   # amendment 3
    if short:
        sys.exit(f"{len(short)} page fetches failed on the study's side (fetcher credits): clear them and re-process first, e.g. "
                 + ", ".join(short[:5]))
    raw = {(r["qid"], r["api"]): r for r in raw_all}

    jpath = pipeline.RUNS / args.tag / "judgments" / "claude.jsonl"
    judgments = [json.loads(l) for l in open(jpath)]
    found, handed = defaultdict(dict), defaultdict(dict)
    for j in judgments:
        sup = {p["n"] for p in j["points"] if p["supported"]}
        (found if j["kind"] == "found" else handed)[j["qid"]][j["key"]] = sup

    per_q, flags, removals = [], [], []
    by_api = {a: defaultdict(list) for a in APIS}
    for q in qids:
        for api in APIS:
            rec = processed.get((q, api), {"failed": True, "error": "missing"})
            s = score.question_scores(rec, n_items[q], found[q], handed[q], pipeline.text_hash)
            r = raw.get((q, api), {})
            docs = rec.get("docs", [])
            counts = rec.get("removed_counts", {})
            after_step2 = [d for d in docs if d.get("removed") not in ("duplicate", "blocklist_leak")]
            cost, src = reported_cost(api, r.get("response"))
            if cost is None and api in DOCUMENTED:
                cost, src = DOCUMENTED[api], "documented"
            row = {"qid": q, "domain": domain[q], "api": api, "n_items": n_items[q], "failed": s["failed"],
                   "FOUND": round(s["FOUND"], 4), "HANDED_OVER": round(s["HANDED_OVER"], 4),
                   "SURVEYS_KEPT": round(s["SURVEYS_KEPT"], 4), "returned": rec.get("returned", 0),
                   "kept": len(rec.get("kept_ranks", [])),
                   "distinct_papers": len({d["key"] for d in docs if d.get("is_paper") and d.get("removed") != "duplicate"}),
                   "removed_duplicate": counts.get("duplicate", 0), "removed_blocklist_leak": counts.get("blocklist_leak", 0),
                   "removed_question_verbatim": counts.get("question_verbatim", 0), "removed_survey": counts.get("survey", 0),
                   "fetch_failed": sum(1 for d in after_step2 if "fetch" in d and not d["fetch"].get("ok")),
                   "fetch_attempted": sum(1 for d in after_step2 if "fetch" in d),
                   "chars_per_result": round(statistics.fmean([len(d.get("api_text") or "") for d in docs]), 1) if docs else 0,
                   "latency_s": r.get("latency_s"), "cost_usd": cost, "cost_source": src,
                   "credits": (r.get("response") or {}).get("creditsUsed") if api == "firecrawl" and isinstance(r.get("response"), dict) else None}
            per_q.append(row)
            for k in ("FOUND", "HANDED_OVER", "SURVEYS_KEPT"):
                by_api[api][k].append(s[k])
            for d in docs:
                if d.get("removed"):
                    removals.append({"qid": q, "api": api, "rank": d["rank"], "url": d["url"], "reason": d["removed"],
                                     "detail": json.dumps({k: d.get(k) for k in ("leak_match", "verbatim_in", "survey_reasons")
                                                           if d.get(k)} | ({"judge_reason": d["survey"]["judge_reason"],
                                                                            "title": d["survey"]["title"]} if d.get("survey") else {}))})
            for key, items in s["supporting"].items():
                if n_items[q] and len(items) / n_items[q] > FLAG_SHARE:
                    d = next(d for d in docs if d["key"] == key)
                    flags.append({"qid": q, "api": api, "key": key, "url": d["url"], "items_supported": len(items),
                                  "n_items": n_items[q], "share": round(len(items) / n_items[q], 3)})

    table, results = [], {"tag": args.tag, "set": meta["set"], "n_questions": len(qids), "dropped_questions": sorted(gone), "configs": {}}
    for api in APIS:
        rows = [r for r in per_q if r["api"] == api]
        entry = {}
        for k in ("FOUND", "HANDED_OVER", "SURVEYS_KEPT"):
            m, lo, hi = score.bootstrap_ci(by_api[api][k], f"{seed}:bootstrap:{api}:{k}")
            entry[k] = {"mean": round(m, 4), "ci_low": round(lo, 4), "ci_high": round(hi, 4)}
        fa = sum(r["fetch_attempted"] for r in rows)
        lat = [r["latency_s"] for r in rows if r["latency_s"] is not None]
        costs = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
        entry.update({
            "failed_calls": sum(r["failed"] for r in rows),
            "results_returned_mean": round(statistics.fmean(r["returned"] for r in rows), 2),
            "kept_mean": round(statistics.fmean(r["kept"] for r in rows), 2),
            "removed_per_list_mean": {k: round(statistics.fmean(r[f"removed_{k}"] for r in rows), 3)
                                      for k in ("duplicate", "blocklist_leak", "question_verbatim", "survey")},
            "distinct_papers_mean": round(statistics.fmean(r["distinct_papers"] for r in rows), 2),
            "chars_per_result_mean": round(statistics.fmean(r["chars_per_result"] for r in rows), 1),
            "latency_s_mean": round(statistics.fmean(lat), 3) if lat else None,
            "latency_s_median": round(statistics.median(lat), 3) if lat else None,
            "cost_per_call_usd": round(statistics.fmean(costs), 5) if costs else None,
            "cost_source": rows[0]["cost_source"] if rows else None,
            "credits_per_call_mean": (round(statistics.fmean(cr), 3)
                                      if (cr := [r["credits"] for r in rows if r["credits"] is not None]) else None),
            "fetch_failure_rate": round(sum(r["fetch_failed"] for r in rows) / fa, 4) if fa else None,
            "share_questions_benchmark_page": round(statistics.fmean(
                (r["removed_blocklist_leak"] + r["removed_question_verbatim"]) > 0 for r in rows), 3),
            "share_questions_survey": round(statistics.fmean(r["removed_survey"] > 0 for r in rows), 3),
        })
        results["configs"][api] = entry
        table.append({"config": api} | {f"{k}_{s}": entry[k][s] for k in ("FOUND", "HANDED_OVER", "SURVEYS_KEPT")
                                        for s in ("mean", "ci_low", "ci_high")}
                     | {k: v for k, v in entry.items() if k not in ("FOUND", "HANDED_OVER", "SURVEYS_KEPT", "removed_per_list_mean")}
                     | {f"removed_{k}_per_list": v for k, v in entry["removed_per_list_mean"].items()})
    pw = score.pairwise({api: by_api[api]["FOUND"] for api in APIS}, f"{seed}:pairwise")
    per_domain = []
    for api in APIS:
        for dname in sorted(set(domain[q] for q in qids)):
            vals = [r["FOUND"] for r in per_q if r["api"] == api and r["domain"] == dname]
            per_domain.append({"config": api, "domain": dname, "n_questions": len(vals),
                               "FOUND_mean": round(statistics.fmean(vals), 4) if vals else None})
    (out / "results.json").write_text(json.dumps(results | {"pairwise_FOUND": pw}, indent=1))
    write_csv(out / "table.csv", table)
    write_csv(out / "pairwise.csv", [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in pw])
    write_csv(out / "per_domain.csv", per_domain)
    write_csv(out / "per_question.csv", per_q)
    write_csv(out / "removals.csv", removals)
    write_csv(out / "flags.csv", flags)
    with open(out / "judgments.jsonl", "w") as f:
        for name in ("claude.jsonl", "codex.jsonl", "codex-sample.jsonl"):
            p = pipeline.RUNS / args.tag / "judgments" / name
            if p.exists():
                for line in open(p):
                    j = json.loads(line)
                    for pt in j["points"]:
                        f.write(json.dumps({"qid": j["qid"], "kind": j["kind"], "doc": j["key"], "url": j["url"],
                                            "judge": j["judge"], "model": j["model"], "item": pt["n"],
                                            "supported": pt["supported"], "quote": pt["quote"],
                                            "claimed": pt["claimed"], "quote_mismatch": pt["quote_mismatch"]},
                                           ensure_ascii=False) + "\n")
    md = [SETTINGS_NOTE, "", "| config | FOUND | 95% CI | HANDED_OVER | 95% CI | SURVEYS_KEPT | 95% CI |", "|---|---:|---|---:|---|---:|---|"]
    for api in APIS:
        e = results["configs"][api]
        md.append(f"| {api} | " + " | ".join(f"{e[k]['mean']:.3f} | {e[k]['ci_low']:.3f}–{e[k]['ci_high']:.3f}"
                                             for k in ("FOUND", "HANDED_OVER", "SURVEYS_KEPT")) + " |")
    md += ["", "| a | b | FOUND diff | 95% CI | verdict |", "|---|---|---:|---|---|"]
    md += [f"| {r['a']} | {r['b']} | {r['diff_mean']:+.3f} | {r['ci_low']:+.3f}–{r['ci_high']:+.3f} | {r['verdict']} |" for r in pw]
    (out / "RESULTS.md").write_text("\n".join(md) + "\n")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
