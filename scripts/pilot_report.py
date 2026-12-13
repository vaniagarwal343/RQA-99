"""STOP 2 report for the pilot. Per-vendor pilot scores are deliberately not
printed (settings get approved blind to vendor outcomes); only pooled numbers."""

from __future__ import annotations

import json
import random
import statistics
from collections import Counter, defaultdict

from rqa100 import blocklist, clients, pipeline
from rqa100.data import CONFIG, load_test

APIS = ["exa", "valyu", "parallel", "linkup", "keenable", "firecrawl"]
SEED = json.loads((CONFIG / "seed.json").read_text())["seed"]
BL = clients.load_blocklist()
TAGS = json.loads((CONFIG / "rubric_tags.json").read_text())
QTEXT = {r["id"]: r["query"] for r in load_test()}


def raw(tag):
    return {(r["qid"], r["api"]): r for r in pipeline.raw_records(tag)}


def urls(api, rec):
    return [i["url"] for i in clients.result_items(api, rec["response"])] if rec.get("ok") else []


def bench(u):
    return blocklist.match(u, BL)


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def main():
    P, N = raw("pilot"), raw("pilot-noblock")
    print("## 1. Results and content per config (pilot, 8 questions)")
    for api in APIS:
        recs = [r for (q, a), r in P.items() if a == api]
        counts = [len(urls(api, r)) for r in recs]
        lens = [len(i["text"] or "") for r in recs for i in clients.result_items(api, r["response"])]
        print(f"- {api}: calls ok {sum(r['ok'] for r in recs)}/{len(recs)} | results per call mean {statistics.fmean(counts):.1f} "
              f"(min {min(counts)}, max {max(counts)}) | text chars per result median {int(statistics.median(lens))}, "
              f"results with no text {sum(l == 0 for l in lens)}")
    print("\n## 2. Blocklist check: 3 pilot questions with vs without exclusions")
    qs3 = sorted({q for q, _ in N})
    for api in APIS:
        w = [len(urls(api, P[(q, api)])) for q in qs3]
        wo = [len(urls(api, N[(q, api)])) for q in qs3]
        bw = sum(bool(bench(u)) for q in qs3 for u in urls(api, P[(q, api)]))
        bwo = sum(bool(bench(u)) for q in qs3 for u in urls(api, N[(q, api)]))
        print(f"- {api}: benchmark pages without exclusions {bwo}, with {bw} | result counts without {wo}, with {w}")
    print("\n## 3. Parallel with vs without exclusions (same 3 questions)")
    for q in qs3:
        a, b = urls("parallel", P[(q, "parallel")]), urls("parallel", N[(q, "parallel")])
        print(f"- {q}: {len(set(a) & set(b))}/10 URLs in both lists, {sum(x == y for x, y in zip(a, b))}/10 at the same rank")
    print("\n## 4. Request-shape notes from the pilot responses")
    for (q, api), r in sorted(P.items()):
        if api == "parallel" and isinstance(r["response"], dict) and r["response"].get("warnings"):
            print(f"- parallel {q}: {r['response']['warnings']}")
    print("- valyu: no exclusions sent (decided); keenable: cylumn.com only (paths rejected with 400, tested 2026-12-11)")
    proc = pipeline.load_processed("pilot")
    print("\n## 5. Paper ids and merged copies")
    docs = [(q, a, d) for (q, a), r in proc.items() if not r.get("failed") for d in r["docs"]]
    src = Counter(d.get("id_source") or "none" for _, _, d in docs)
    oa = sum(1 for _, _, d in docs if d.get("openalex"))
    print(f"- {len(docs)} results: id from URL {src['url']}, from meta tags {src['meta']}, none (web page) {src['none']}; "
          f"resolved in OpenAlex {oa}")
    groups = defaultdict(list)
    for q, a, d in docs:
        groups[(q, a, d["key"])].append(d["url"])
    dup = [(k, v) for k, v in groups.items() if len(v) > 1]
    print(f"- duplicate copies collapsed within lists: {sum(len(v) - 1 for _, v in dup)}")
    for (q, a, key), v in dup[:12]:
        print(f"  {a} {key}: " + " | ".join(u[:70] for u in v))
    cross = defaultdict(set)
    for q, a, d in docs:
        if d.get("is_paper"):
            cross[(q, d["key"])].add(d["url"])
    multi = [(k, v) for k, v in cross.items() if len(v) > 1]
    print(f"- same paper reached through different URLs across configs: {len(multi)} cases, e.g.")
    for (q, key), v in multi[:6]:
        print(f"  {key}: " + " | ".join(sorted(u[:60] for u in v)))
    print("\n## 6. Fetching (Serper)")
    fetched = [d for _, _, d in docs if "fetch" in d]
    fail = Counter(d["fetch"].get("failure") for d in fetched if not d["fetch"].get("ok"))
    print(f"- {len(fetched)} fetches, failed {sum(fail.values())} ({100 * sum(fail.values()) / len(fetched):.1f}%): {dict(fail)}")
    per = {api: [d for q, a, d in docs if a == api and "fetch" in d] for api in APIS}
    print("- failure rate by config: " + ", ".join(f"{api} {sum(not d['fetch'].get('ok') for d in v)}/{len(v)}" for api, v in per.items()))
    cred = [d["fetch"].get("credits") or 0 for d in fetched]
    print(f"- Serper credits per page: mean {statistics.fmean(cred):.1f}")
    print("\n## 7. Removals by reason (all configs pooled, then per config)")
    rem = Counter(d["removed"] for _, _, d in docs if d.get("removed"))
    print("- pooled:", dict(rem))
    for api in APIS:
        print(f"- {api}:", dict(Counter(d['removed'] for q, a, d in docs if a == api and d.get('removed'))))
    print("\n## 8. Survey filter: every dropped result")
    sv = [(q, a, d) for q, a, d in docs if d.get("removed") == "survey"]
    for q, a, d in sv:
        s = d["survey"]
        print(f"- [{a}] {', '.join(d['survey_reasons'])} | type={s['openalex_type']} | {str(s['title'])[:90]} | judge: {s['judge_reason']}")
    print("\n## 8b. 20 kept results (seeded sample) with their survey verdicts")
    kept = [(q, a, d) for q, a, d in docs if not d.get("removed") and d.get("survey")]
    for q, a, d in random.Random(f"{SEED}:stop2-kept").sample(kept, min(20, len(kept))):
        s = d["survey"]
        print(f"- [{a}] type={s['openalex_type']} | {str(s['title'])[:90]} | judge: {s['judge_reason']}")
    print("\n## 9. Judges")
    J = {}
    for name in ("claude", "codex"):
        p = pipeline.RUNS / "pilot" / "judgments" / f"{name}.jsonl"
        J[name] = {(j["qid"], j["kind"], j["key"]): j for j in map(json.loads, open(p))} if p.exists() else {}
    for name, js in J.items():
        pts = [p for j in js.values() for p in j["points"]]
        claimed = sum(p["claimed"] for p in pts)
        ok = sum(p["supported"] for p in pts)
        cost = sum(j["cost_usd"] or 0 for j in js.values())
        lat = [j["latency_s"] for j in js.values()]
        print(f"- {name}: {len(js)} documents, {len(pts)} point judgments | claimed yes {claimed}, quote verified {ok} "
              f"({100 * ok / claimed:.1f}% quote-match) | cost ${cost:.2f} | latency median {statistics.median(lat):.1f}s")
    common = set(J["claude"]) & set(J["codex"])
    for kind in ("found", "handed_over", None):
        pairs = [(a["supported"], b["supported"]) for k in common if kind in (None, k[1])
                 for a, b in zip(J["claude"][k]["points"], J["codex"][k]["points"])]
        if pairs:
            agree = sum(a == b for a, b in pairs) / len(pairs)
            print(f"- agreement claude vs codex ({kind or 'all'}): {100 * agree:.1f}% of {len(pairs)} point judgments, "
                  f"kappa {kappa(pairs):.2f}; claude yes {sum(a for a, _ in pairs)}, codex yes {sum(b for _, b in pairs)}")
    print("\n## 10. 20 judgments to spot-check (seeded; 10 yes, 10 no; claude, with codex's call)")
    items = [(k, i, p) for k, j in J["claude"].items() if k[1] == "found" for i, p in enumerate(j["points"])]
    rng = random.Random(f"{SEED}:stop2-spot")
    yes = [x for x in items if x[2]["supported"]]
    no = [x for x in items if not x[2]["supported"]]
    for k, i, p in rng.sample(yes, min(10, len(yes))) + rng.sample(no, min(10, len(no))):
        q = k[0]
        item = next(t for t in TAGS[q]["tags"] if t["n"] == p["n"])["rubric_item"]
        other = J["codex"].get(k, {}).get("points", [None] * (i + 1))[i]
        print(f"- [{'YES' if p['supported'] else 'no'} | codex {'YES' if other and other['supported'] else 'no' if other else '-'}] "
              f"{k[2]} ({J['claude'][k]['url'][:70]})\n    Q: {QTEXT[q][:120]}\n    point: {item[:180]}"
              + (f"\n    quote: {p['quote'][:300]}" if p["quote"] else ""))
    allfound = [d for _, _, d in docs]
    print(f"\n## 11. Pooled sanity numbers (no per-vendor scores): {len(allfound)} results, "
          f"{len(J['claude'])} judged units")


if __name__ == "__main__":
    main()
