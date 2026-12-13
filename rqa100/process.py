"""Processing steps 1-6 for one result list (one question x one config).

1. paper id per URL (URL, else the fetched page's citation meta tags); the
   OpenAlex work id is the paper key when found; duplicates of the same paper
   (or the same normalized URL) within the list collapse to the first
2. blocklist leaks dropped: URL entries, and any copy of the ResearchQA paper
   (its arXiv id, DOIs, OpenAlex work, or exact title)
3. every remaining URL fetched once (Serper; cached); failures = unverifiable
4. documents whose fetched text or API text contains the question verbatim
   (case, whitespace, punctuation normalized) dropped
5. survey/review check (a copy of the list before this step is kept for
   SURVEYS_KEPT): removed when the survey judge says it mainly summarizes
   prior work. The OpenAlex type (review/reference-entry) and a survey word
   in the title are recorded but never remove a document on their own
   (RQA-100 D33: in RQA-50 all 20 removals on those alone were original
   research, e.g. analyses of "Demographic and Health Survey" data)
6. no backfill; every removal kept with its reason
The heavy lifting (fetch, OpenAlex, survey judge) comes in through `ctx`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from . import blocklist, clients, ids

SURVEY_TITLE = re.compile(r"\b(surveys?|reviews?|overviews?|meta-?analys[ie]s|meta analys[ie]s|state[- ]of[- ]the[- ]art)\b", re.I)
SURVEY_TYPES = {"review", "reference-entry"}
ABSTRACT_META = ("citation_abstract", "dc.description", "og:description", "description", "twitter:description")


def norm_title(t: str | None) -> str:
    return re.sub(r"[^0-9a-z]+", "", (t or "").casefold())


def norm_verbatim(s: str | None) -> str:
    s = re.sub(r"[^\w\s]|_", " ", (s or "").casefold())
    return re.sub(r"\s+", " ", s).strip()


def contains_question(text: str | None, question: str) -> bool:
    q = norm_verbatim(question)
    return bool(q) and q in norm_verbatim(text)


@dataclass
class Context:
    fetch: Callable[[str], dict]                  # url -> fetch record (cached)
    openalex: Callable[[dict], dict | None]       # ids -> OpenAlex summary or None
    survey_judge: Callable[[dict], dict]          # doc -> {"summary": bool, "reason": str, ...}
    blocklist_entries: list[str]
    blocked_keys: set[str]                        # e.g. "arxiv:2509.00496", "doi:...", "openalex:W..."
    blocked_titles: set[str]                      # normalized titles


def paper_key(pids: dict, work: dict | None) -> str | None:
    if work and work.get("openalex_id"):
        return f"openalex:{work['openalex_id']}"
    for k in ("doi", "arxiv", "pmid", "pmcid"):
        if pids.get(k):
            return f"{k}:{pids[k]}"     # unresolved DOI: longest reading, so different papers never merge
    return None


def _all_keys(pids: dict, work: dict | None) -> set[str]:
    keys = {f"{k}:{v}" for k, v in pids.items() if v and k != "doi_candidates"}
    if work:
        keys.add(f"openalex:{work['openalex_id']}")
        keys |= {f"{k}:{work[k]}" for k in ("doi", "pmid", "pmcid") if work.get(k)}
    return keys


def doc_title(d: dict) -> str | None:
    w, f = d.get("openalex"), d.get("fetch") or {}
    return (w or {}).get("title") or f.get("title") or d.get("api_title")


def doc_abstract(d: dict) -> tuple[str, str]:
    """(abstract, source) for the survey judge."""
    w, f = d.get("openalex") or {}, d.get("fetch") or {}
    if w.get("abstract"):
        return w["abstract"], "openalex"
    for k in ABSTRACT_META:
        v = (f.get("meta") or {}).get(k)
        if v and len(v[0]) >= 100:
            return v[0], f"meta:{k}"
    if f.get("ok") and f.get("text"):
        return f["text"][:2000], "fetched_text_start"
    return (d.get("api_text") or "")[:2000], "api_text_start"


def process_list(api: str, question: str, response, ctx: Context) -> dict:
    docs = [{"rank": i, "url": it["url"], "api_title": it["title"], "api_text": it["text"], "removed": None}
            for i, it in enumerate(clients.result_items(api, response), 1) if it.get("url")]
    # step 1: paper ids, keys, duplicates
    seen: set[str] = set()
    for d in docs:
        pids = ids.ids_from_url(d["url"])
        d["id_source"] = "url" if pids else None
        if not pids and not blocklist.match(d["url"], ctx.blocklist_entries):
            d["fetch"] = ctx.fetch(d["url"])
            pids = ids.ids_from_meta(d["fetch"].get("meta") or {})
            d["id_source"] = "meta" if pids else None
        d["ids"] = pids
        d["openalex"] = ctx.openalex(pids) if pids else None
        if d["openalex"] and d["openalex"].get("doi") and "doi" in pids:
            pids["doi"] = d["openalex"]["doi"]          # the DOI reading OpenAlex recognized
        d["is_paper"] = bool(pids)
        d["key"] = paper_key(pids, d["openalex"]) or f"url:{ids.normalize_url(d['url'])}"
        if d["key"] in seen:
            d["removed"] = "duplicate"
        seen.add(d["key"])
    live = lambda: [d for d in docs if not d["removed"]]
    # step 2: blocklist leaks
    for d in live():
        hit = blocklist.match(d["url"], ctx.blocklist_entries)
        if not hit and d["ids"]:
            both = _all_keys(d["ids"], d["openalex"]) & ctx.blocked_keys
            hit = sorted(both)[0] if both else None
        if not hit:
            titles = {norm_title(t) for t in (d.get("api_title"), doc_title(d)) if t}
            hit = "title" if titles & ctx.blocked_titles else None
        if hit:
            d["removed"], d["leak_match"] = "blocklist_leak", hit
    # step 3: fetch every remaining URL
    for d in live():
        if "fetch" not in d:
            d["fetch"] = ctx.fetch(d["url"])
        d["fetch_ok"] = bool(d["fetch"].get("ok"))
    # step 4: question verbatim
    for d in live():
        where = [w for w, t in (("fetched", d["fetch"].get("text") if d["fetch_ok"] else ""), ("api", d["api_text"]))
                 if contains_question(t, question)]
        if where:
            d["removed"], d["verbatim_in"] = "question_verbatim", where
    pre_survey = [d["rank"] for d in live()]
    # step 5: survey / review check (all three checks recorded)
    for d in live():
        w = d.get("openalex") or {}
        title = doc_title(d)
        abstract, src = doc_abstract(d)
        verdict = ctx.survey_judge({"key": d["key"], "title": title, "abstract": abstract, "abstract_source": src})
        d["survey"] = {
            "openalex_type": w.get("type"), "type_hit": w.get("type") in SURVEY_TYPES,
            "title": title, "title_hit": bool(SURVEY_TITLE.search(title or "")),
            "judge_summary": bool(verdict.get("summary")), "judge_reason": verdict.get("reason"),
            "abstract_source": src,
        }
        reasons = [r for r, hit in (("openalex_type", d["survey"]["type_hit"]), ("title_keyword", d["survey"]["title_hit"]),
                                    ("judge_summary", d["survey"]["judge_summary"])) if hit]
        if d["survey"]["judge_summary"]:
            d["removed"], d["survey_reasons"] = "survey", reasons
        elif reasons:
            d["survey_signals_overruled"] = reasons
    kept = [d["rank"] for d in live()]
    # step 6: counts (no backfill)
    counts: dict[str, int] = {}
    for d in docs:
        if d["removed"]:
            counts[d["removed"]] = counts.get(d["removed"], 0) + 1
    return {"api": api, "question": question, "docs": docs, "returned": len(docs),
            "pre_survey_ranks": pre_survey, "kept_ranks": kept, "removed_counts": counts}
