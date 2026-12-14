"""OpenAlex lookups: merged work ids, type, title and abstract (disk cache).

Tried in order: DOI, PubMed id, PMC id, arXiv id (as its DataCite DOI
10.48550/arxiv.<id>). OpenAlex merges preprint and published versions into one
work in many cases, so the work id is the canonical paper key when found.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import httpx

from .data import ROOT

CACHE = ROOT / "data" / "cache" / "openalex"
BASE = "https://api.openalex.org/works/"
TRANSIENT = {408, 429, 500, 502, 503, 504}


def identifiers(ids: dict[str, str]) -> list[str]:
    out = []
    for d in ids.get("doi_candidates") or ([ids["doi"]] if ids.get("doi") else []):
        out.append(f"doi:{d}")
    if ids.get("pmid"):
        out.append(f"pmid:{ids['pmid']}")
    if ids.get("pmcid"):
        out.append(f"pmcid:{ids['pmcid']}")
    if ids.get("arxiv"):
        out.append(f"doi:10.48550/arxiv.{ids['arxiv']}")
    return out


def abstract_text(inverted: dict | None) -> str:
    if not inverted:
        return ""
    pos = {}
    for word, places in inverted.items():
        for p in places:
            pos[p] = word
    return " ".join(pos[i] for i in sorted(pos))


def summarize(w: dict) -> dict:
    ids = w.get("ids") or {}
    return {
        "openalex_id": (w.get("id") or "").rsplit("/", 1)[-1],
        "type": w.get("type"),
        "title": w.get("display_name") or w.get("title"),
        "abstract": abstract_text(w.get("abstract_inverted_index")),
        "year": w.get("publication_year"),
        "doi": (ids.get("doi") or "").replace("https://doi.org/", "").lower() or None,
        "pmid": (ids.get("pmid") or "").rsplit("/", 1)[-1] or None,
        "pmcid": (ids.get("pmcid") or "").rsplit("/", 1)[-1] or None,
    }


def _get(ident: str, *, client: httpx.Client, key: str, cache: Path, sleep=time.sleep) -> dict | None:
    path = cache / f"{hashlib.sha256(ident.encode()).hexdigest()[:32]}.json"
    if path.exists():
        return json.loads(path.read_text())["work"]
    work, status = None, None
    for attempt in range(4):
        try:
            r = client.get(BASE + ident, params={"api_key": key}, timeout=30)
            status = r.status_code
            if status == 200:
                work = summarize(r.json())
                break
            if status == 404:
                break
            if status not in TRANSIENT:
                raise RuntimeError(f"OpenAlex {ident}: HTTP {status} {r.text[:200]}")
        except httpx.HTTPError:
            status = None
        if attempt < 3:
            sleep(2 * 3 ** attempt)
    else:
        raise RuntimeError(f"OpenAlex {ident}: failed after retries (last status {status})")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"ident": ident, "status": status, "work": work}))
    return work


def lookup(ids: dict[str, str], *, client: httpx.Client, key: str, cache: Path = CACHE, sleep=time.sleep) -> dict | None:
    """The first OpenAlex work found for any of the ids, or None."""
    for ident in identifiers(ids):
        w = _get(ident, client=client, key=key, cache=cache, sleep=sleep)
        if w:
            return w
    return None
