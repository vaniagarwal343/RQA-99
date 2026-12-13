"""Search API clients: raw HTTP from the templates in config/apis.json.

Every call returns a record with the timestamp, the request (auth header
removed), every attempt, the full raw response, its headers, latency and any
error. Transient failures (network errors, timeouts, 408/409/425/429/5xx) are
retried up to MAX_RETRIES times with exponential backoff; nothing is dropped.
"""

from __future__ import annotations

import copy
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .data import CONFIG
from .keys import load_keys, require

MAX_RETRIES = 3
BACKOFF_S = (5.0, 15.0, 45.0)
TIMEOUT_S = 120.0
TRANSIENT_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524}
_DROP = object()


def load_apis(path: Path | None = None) -> dict:
    apis = json.loads((path or CONFIG / "apis.json").read_text())
    return {k: v for k, v in apis.items() if not k.startswith("_")}


def load_blocklist(path: Path | None = None) -> list[str]:
    return json.loads((path or CONFIG / "blocklist.json").read_text())["entries"]


def accepted_blocklist(spec: dict, entries: list[str]) -> list[str]:
    b = spec["blocklist"]
    if b == "all":
        return list(entries)
    if isinstance(b, list):
        return [e for e in b if e in entries]
    raise ValueError(f"blocklist handling not decided: {b!r}")


def render(template, question: str, blocklist: list[str] | None):
    """Fill a body template. A '{blocklist}' with nothing to send is dropped,
    and so is any object left empty by that."""
    def sub(x):
        if isinstance(x, dict):
            out = {}
            for k, v in x.items():
                r = sub(v)
                if r is _DROP or (isinstance(v, dict) and r == {}):
                    continue
                out[k] = r
            return out
        if isinstance(x, list):
            return [r for r in (sub(i) for i in x) if r is not _DROP]
        if x == "{question}":
            return question
        if x == "{blocklist}":
            return list(blocklist) if blocklist else _DROP
        return x
    return sub(copy.deepcopy(template))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_empty_result(spec: dict, status: int, text: str) -> bool:
    er = spec.get("empty_result")
    return bool(er) and status == er["status"] and er["contains"].lower() in text.lower()


def call(api: str, question: str, *, blocklist: list[str] | None | str = "configured",
         body_override: dict | None = None, apis: dict | None = None, keys: dict | None = None,
         client: httpx.Client | None = None, sleep=time.sleep) -> dict:
    """One search call with retries. blocklist='configured' sends the entries
    this API accepts; None sends no exclusions; a list sends exactly that."""
    apis = apis or load_apis()
    keys = keys or load_keys()
    spec = apis[api]
    if blocklist == "configured":
        blocklist = accepted_blocklist(spec, load_blocklist())
    body = body_override if body_override is not None else render(spec["body"], question, blocklist)
    headers = {spec["auth_header"]: spec["auth_prefix"] + require(keys, spec["key_env"]),
               "Content-Type": "application/json", "User-Agent": "rqa100/0.1"}
    rec = {
        "api": api, "question": question, "started_at": _now(),
        "request": {"method": spec["method"], "url": spec["url"], "body": body},
        "attempts": [], "status": None, "response": None, "response_headers": {},
        "ok": False, "empty_result": False, "error": None, "latency_s": None,
    }
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT_S)
    try:
        for attempt in range(MAX_RETRIES + 1):
            t0 = time.monotonic()
            started = _now()
            try:
                r = client.request(spec["method"], spec["url"], headers=headers, json=body)
                latency = round(time.monotonic() - t0, 3)
                text = r.text
                try:
                    payload = r.json()
                except ValueError:
                    payload = text
                att = {"started_at": started, "status": r.status_code, "latency_s": latency, "error": None}
                rec["attempts"].append(att)
                rec.update(status=r.status_code, response=payload, latency_s=latency,
                           response_headers={k: v for k, v in r.headers.items() if k.lower() != "set-cookie"})
                if 200 <= r.status_code < 300:
                    rec["ok"] = True
                    break
                if _is_empty_result(spec, r.status_code, text):
                    rec["ok"] = True
                    rec["empty_result"] = True
                    break
                att["error"] = f"HTTP {r.status_code}"
                rec["error"] = f"HTTP {r.status_code}: {text[:300]}"
                if r.status_code not in TRANSIENT_STATUS:
                    break
            except (httpx.TransportError, httpx.TimeoutException) as e:
                latency = round(time.monotonic() - t0, 3)
                rec["attempts"].append({"started_at": started, "status": None, "latency_s": latency,
                                        "error": f"{type(e).__name__}: {e}"})
                rec["error"] = f"{type(e).__name__}: {e}"
            if attempt < MAX_RETRIES:
                sleep(BACKOFF_S[attempt] * (1 + 0.2 * random.random()))
    finally:
        if own:
            client.close()
    rec["finished_at"] = _now()
    if rec["ok"]:
        rec["error"] = None
    return rec


def result_items(api: str, response) -> list[dict]:
    """The result list of a raw response, normalized to url/title/text."""
    if not isinstance(response, dict):
        return []
    if api == "firecrawl":
        data = response.get("data")
        items = (data.get("web") if isinstance(data, dict) else data) or []
    else:
        items = response.get("results") or []
    out = []
    for r in items:
        if not isinstance(r, dict):
            continue
        if api == "exa":
            text = r.get("text") or "\n".join(r.get("highlights") or []) or r.get("summary") or ""
            title = r.get("title")
        elif api == "valyu":
            text, title = r.get("content") or "", r.get("title")
        elif api == "parallel":
            text, title = "\n".join(r.get("excerpts") or []), r.get("title")
        elif api == "linkup":
            if r.get("type", "text") != "text":
                continue
            text, title = r.get("content") or "", r.get("name")
        elif api == "keenable":
            text, title = r.get("snippet") or "", r.get("title")
        elif api == "firecrawl":
            text, title = r.get("description") or "", r.get("title")
        else:
            raise ValueError(api)
        out.append({"url": r.get("url"), "title": title, "text": text if isinstance(text, str) else json.dumps(text)})
    return out
