"""Glue for processing and judging a run: the shared processing context (with
single-flight locks so parallel workers never fetch or judge the same thing
twice) and the per-question document sets the judges work on."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import httpx

from . import blocklist, clients, fetch, judge, openalex, process
from .data import CONFIG, ROOT
from .keys import load_keys

RUNS = ROOT / "data" / "runs"


class _SingleFlight:
    def __init__(self):
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def lock(self, key: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(key, threading.Lock())


def make_context(*, survey_judge: str = "claude") -> process.Context:
    keys = load_keys()
    client = httpx.Client(timeout=120)
    sf = _SingleFlight()
    bl = json.loads((CONFIG / "blocklist.json").read_text())

    def do_fetch(url: str) -> dict:
        with sf.lock("fetch:" + url):
            return fetch.fetch(url, client=client, key=keys["SERPER_API_KEY"])

    def do_openalex(pids: dict) -> dict | None:
        with sf.lock("oa:" + json.dumps(pids, sort_keys=True)):
            return openalex.lookup(pids, client=client, key=keys["OPENALEX_API_KEY"])

    def do_survey(doc: dict) -> dict:
        k = "survey:" + hashlib.sha256(json.dumps([doc["title"], doc["abstract"]]).encode()).hexdigest()
        with sf.lock(k):
            return judge.survey(doc["title"], doc["abstract"], judge=survey_judge)

    po = bl["processing_only"]
    blocked = {f"arxiv:{a}" for a in po["arxiv_ids"]} | {f"doi:{d}" for d in po["dois"]}
    for a in po["arxiv_ids"]:
        w = do_openalex({"arxiv": a})
        if w:
            blocked.add(f"openalex:{w['openalex_id']}")
    for d in po["dois"]:
        w = do_openalex({"doi": d})
        if w:
            blocked.add(f"openalex:{w['openalex_id']}")
    return process.Context(fetch=do_fetch, openalex=do_openalex, survey_judge=do_survey,
                           blocklist_entries=bl["entries"], blocked_keys=blocked,
                           blocked_titles={process.norm_title(t) for t in po["titles"]})


def raw_records(tag: str):
    for path in sorted((RUNS / tag).glob("*/*.json")):
        yield json.loads(path.read_text())


def processed_path(tag: str, qid: str, api: str) -> Path:
    return RUNS / tag / "processed" / qid / f"{api}.json"


def dropped(tag: str) -> set[str]:
    """Main-run questions dropped for every API (amendment 2): never judged or scored."""
    if tag != "main":
        return set()
    return {x["id"] for x in json.loads((CONFIG / "dropped_main.json").read_text())["questions"]}


def load_processed(tag: str) -> dict[tuple[str, str], dict]:
    out = {}
    skip = dropped(tag)
    for path in sorted((RUNS / tag / "processed").glob("*/*.json")):
        rec = json.loads(path.read_text())
        if rec["qid"] in skip:
            continue
        out[(rec["qid"], rec["api"])] = rec
    return out


def text_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:24]


def judgment_units(processed: dict[tuple[str, str], dict]) -> dict[str, list[dict]]:
    """Per question: the distinct documents to judge.
    kind 'found': every pre-survey document whose fetch succeeded, once per
    paper key across configs (covers FOUND and SURVEYS_KEPT).
    kind 'handed_over': the API's own text of every kept document, once per
    distinct text."""
    units: dict[str, dict[tuple, dict]] = {}
    for (qid, api), rec in processed.items():
        if rec.get("failed"):
            continue
        u = units.setdefault(qid, {})
        by_rank = {d["rank"]: d for d in rec["docs"]}
        for r in rec["pre_survey_ranks"]:
            d = by_rank[r]
            if d.get("fetch_ok"):
                u.setdefault(("found", d["key"]), {"kind": "found", "key": d["key"], "url": d["url"],
                                                   "text": d["fetch"]["text"]})
        for r in rec["kept_ranks"]:
            d = by_rank[r]
            if (d.get("api_text") or "").strip():
                h = text_hash(d["api_text"])
                u.setdefault(("handed_over", h), {"kind": "handed_over", "key": h, "url": d["url"], "text": d["api_text"]})
    return {q: list(v.values()) for q, v in units.items()}
