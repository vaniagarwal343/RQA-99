"""Processing step 3: page fetcher = Serper's scrape endpoint, for every page.

User decision 2026-12-11 (replacing the brief's plain-HTTP fetcher): our plain
fetcher read 59% of real result URLs (NCBI reCAPTCHA / cookie walls, publisher
403s); Serper read 42 of the 45 it missed. Disclose: Serper is a commercial
scraping service that gets past bot checks and does not apply robots.txt;
Serper also sells search (not one of the five vendors under test).

Exactly the returned URL is fetched (Serper follows redirects; no other links),
once, cached on disk. A page that cannot be read is a failure with a reason
("unverifiable"), never an empty document.

RQA-100 D34 (after RQA-50's fetch failures):
- a doi.org / dx.doi.org URL that Serper cannot read is resolved through the
  DOI handle API (the redirect target, as D20 allows) and the landing page is
  scraped instead; both attempts are recorded
- a short page that is a "page not found" page or a bare login wall is a
  failure (not_found_page, login_wall), like a bot check
"""

from __future__ import annotations

import uuid
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .data import ROOT

CACHE = ROOT / "data" / "cache" / "fetch"
SERPER_URL = "https://scrape.serper.dev"
MIN_TEXT_CHARS = 200
RETRIES = 3
BACKOFF_S = (5.0, 15.0, 45.0)
TIMEOUT_S = 120.0
TRANSIENT = {408, 425, 429, 500, 502, 503, 504, 520, 522, 524}
DOI_HOSTS = {"doi.org", "dx.doi.org", "www.doi.org"}
DOI_HANDLE_API = "https://doi.org/api/handles/"
_NOT_FOUND = re.compile(r"\bpage not found\b|\b404 not found\b|\berror 404\b|sorry, (that|this) page|"
                        r"the page you (are looking for|requested|were looking for) (could not|cannot|can't|does not|doesn't)|"
                        r"\bpage (does not|doesn't) exist\b", re.I)
_LOGIN = re.compile(r"^\W*(sign in|log in|login)\b", re.I)
LOGIN_WALL_MAX_CHARS = 1000
_CHALLENGE = re.compile(r"just a moment\.\.\.|checking your browser|cf-browser-verification|attention required! \| cloudflare|"
                        r"cookies must be enabled|enable javascript and cookies to continue|verify you are human|"
                        r"are you a robot|recaptcha|request unsuccessful\. incapsula", re.I)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def cache_path(url: str, cache: Path = CACHE) -> Path:
    return cache / f"{hashlib.sha256(url.encode()).hexdigest()[:32]}.json"


def _meta(md) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if isinstance(md, dict):
        for k, v in md.items():
            vals = v if isinstance(v, list) else [v]
            out[str(k).strip().lower()] = [str(x) for x in vals if x is not None]
    return out


def clean_text(text: str) -> str:
    text = re.sub(r"[ \t\r\f\v ]+", " ", text or "")
    return re.sub(r" *\n\s*", "\n", text).strip()


def doi_of(url: str) -> str | None:
    from urllib.parse import unquote, urlparse
    u = urlparse(url)
    if u.netloc.lower() not in DOI_HOSTS:
        return None
    doi = unquote(u.path.lstrip("/"))
    return doi if doi.startswith("10.") else None


def resolve_doi(doi: str, *, client: httpx.Client) -> str | None:
    """The DOI's registered landing URL (doi.org handle API), or None."""
    try:
        r = client.get(DOI_HANDLE_API + doi, params={"type": "URL"}, timeout=30)
        if r.status_code != 200:
            return None
        vals = r.json().get("values") or []
    except (httpx.HTTPError, ValueError):
        return None
    for v in vals:
        if v.get("type") == "URL":
            return (v.get("data") or {}).get("value")
    return None


def fetch(url: str, *, client: httpx.Client, key: str, cache: Path = CACHE, sleep=time.sleep) -> dict:
    """Fetch one URL through Serper (cached); a failed DOI link falls back to its landing page."""
    rec = _fetch_one(url, client=client, key=key, cache=cache, sleep=sleep)
    doi = doi_of(url)
    if rec["ok"] or not doi:
        return rec
    landing = resolve_doi(doi, client=client)
    if not landing or landing == url:
        return rec | {"doi_fallback": {"doi": doi, "landing_url": landing, "ok": False}}
    alt = _fetch_one(landing, client=client, key=key, cache=cache, sleep=sleep)
    fb = {"doi": doi, "landing_url": landing, "ok": alt["ok"], "first_failure": rec["failure"]}
    if alt["ok"]:
        return alt | {"url": url, "fetched_url": landing, "doi_fallback": fb}
    return rec | {"doi_fallback": fb | {"landing_failure": alt["failure"]}}


def _fetch_one(url: str, *, client: httpx.Client, key: str, cache: Path = CACHE, sleep=time.sleep) -> dict:
    path = cache_path(url, cache)
    if path.exists():
        return json.loads(path.read_text())
    rec = {"url": url, "fetcher": "serper-scrape", "fetched_at": _now(), "ok": False, "failure": None,
           "status": None, "credits": None, "title": None, "meta": {}, "jsonld": None, "text": "", "attempts": []}
    payload = None
    for attempt in range(RETRIES + 1):
        t0 = time.monotonic()
        try:
            r = client.post(SERPER_URL, headers={"X-API-KEY": key, "Content-Type": "application/json"},
                            json={"url": url}, timeout=TIMEOUT_S)
            rec["status"] = r.status_code
            rec["attempts"].append({"status": r.status_code, "latency_s": round(time.monotonic() - t0, 3)})
            try:
                payload = r.json()
            except ValueError:
                payload = {"raw": r.text[:500]}
            if r.status_code in TRANSIENT and attempt < RETRIES:
                sleep(BACKOFF_S[attempt])
                continue
            break
        except httpx.HTTPError as e:
            rec["attempts"].append({"error": f"{type(e).__name__}: {e}"[:200], "latency_s": round(time.monotonic() - t0, 3)})
            if attempt < RETRIES:
                sleep(BACKOFF_S[attempt])
                continue
            rec["failure"] = "network_error"
            return _save(path, rec)
    if rec["status"] != 200 or not isinstance(payload, dict):
        code = payload.get("statusCode") if isinstance(payload, dict) else None
        rec["failure"] = f"http_{code or rec['status']}"
        rec["error_body"] = payload
        return _save(path, rec)
    rec["credits"] = payload.get("credits")
    rec["meta"] = _meta(payload.get("metadata"))
    rec["jsonld"] = payload.get("jsonld")
    rec["text"] = clean_text(payload.get("text") or "")
    m = rec["meta"]
    rec["title"] = ((m.get("citation_title") or m.get("dc.title") or m.get("og:title") or m.get("title") or [None])[0]
                    or (rec["text"].split("\n", 1)[0][:300] if rec["text"] else None))
    head = rec["text"][:3000]
    if len(rec["text"]) < 3000 and _CHALLENGE.search(head):
        rec["failure"] = "blocked_challenge"
    elif len(rec["text"]) < 3000 and _NOT_FOUND.search(head):
        rec["failure"] = "not_found_page"
    elif len(rec["text"]) < LOGIN_WALL_MAX_CHARS and _LOGIN.search(head):
        rec["failure"] = "login_wall"
    elif len(rec["text"]) < MIN_TEXT_CHARS:
        rec["failure"] = "too_little_text"
    else:
        rec["ok"] = True
    return _save(path, rec)


def _save(path: Path, rec: dict) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")  # unique per writer: identical units may run at once
    tmp.write_text(json.dumps(rec, ensure_ascii=False))
    tmp.replace(path)
    return rec
