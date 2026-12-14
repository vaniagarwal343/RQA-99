"""Support judge (FOUND, HANDED_OVER, SURVEYS_KEPT) and survey judge.

Support: the judge gets the question, the question's checkable rubric points
and one document's text, and returns per point supported yes/no plus an exact
quote. A yes counts only if the quote is found in the text the judge saw
(whitespace normalized). Long documents are split into chunks; a point is
supported if any chunk supports it with a verified quote. Every call is
cached on disk, keyed by judge, model, prompt and inputs.
"""

from __future__ import annotations

import uuid
import hashlib
import json
import re
from pathlib import Path

from . import claude_cli, codex_cli
from .data import ROOT

PROMPTS = ROOT / "prompts"
SUPPORT_SYSTEM = (PROMPTS / "support_system.md").read_text()
SURVEY_SYSTEM = (PROMPTS / "survey_system.md").read_text()
CACHE = ROOT / "data" / "cache" / "judgments"
CHUNK_CHARS = 200_000
OVERLAP_CHARS = 2_000

SUPPORT_SCHEMA = {
    "type": "object",
    "properties": {"points": {"type": "array", "items": {
        "type": "object",
        "properties": {"n": {"type": "integer"}, "supported": {"type": "boolean"}, "quote": {"type": "string"}},
        "required": ["n", "supported", "quote"], "additionalProperties": False}}},
    "required": ["points"], "additionalProperties": False,
}
SURVEY_SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["summary", "reason"], "additionalProperties": False,
}
JUDGES = {
    "claude": {"call": claude_cli.call, "model": claude_cli.MODEL, "effort": claude_cli.EFFORT},
    "codex": {"call": codex_cli.call, "model": codex_cli.MODEL, "effort": codex_cli.EFFORT},
}


def ws(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def quote_found(quote: str, text: str) -> bool:
    q = ws(quote)
    return bool(q) and q in ws(text)


def chunks(text: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    size = size or CHUNK_CHARS
    overlap = OVERLAP_CHARS if overlap is None else overlap
    if len(text) <= size:
        return [text]
    out, start = [], 0
    while start < len(text):
        out.append(text[start:start + size])
        if start + size >= len(text):
            break
        start += size - overlap
    return out


def _hash(*parts) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(json.dumps(p, sort_keys=True, ensure_ascii=False).encode())
        h.update(b"\0")
    return h.hexdigest()[:32]


def support_prompt(question: str, points: list[str], text: str, part: tuple[int, int] | None) -> str:
    lines = ["Research question:", question, "", "Rubric points:"]
    lines += [f"{i}. {p}" for i, p in enumerate(points, 1)]
    label = f" (part {part[0]} of {part[1]})" if part and part[1] > 1 else ""
    lines += ["", f"Document text{label}:", "<<<", text, ">>>"]
    return "\n".join(lines)


def _validate(structured: dict, n: int) -> list[dict]:
    pts = structured.get("points") if isinstance(structured, dict) else None
    if not isinstance(pts, list) or len(pts) != n:
        raise ValueError(f"expected {n} points, got {len(pts) if isinstance(pts, list) else pts!r}")
    for i, p in enumerate(pts, 1):
        if p.get("n") != i or not isinstance(p.get("supported"), bool) or not isinstance(p.get("quote"), str):
            raise ValueError(f"bad point {i}: {p}")
    return pts


def _cached(path: Path, fn):
    if path.exists():
        return json.loads(path.read_text())
    rec = fn()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")  # unique per writer: identical units may run at once
    tmp.write_text(json.dumps(rec, ensure_ascii=False))
    tmp.replace(path)
    return rec


def support(question: str, points: list[str], text: str, *, judge: str = "claude", cache: Path = CACHE,
            max_bad_outputs: int = 2) -> dict:
    """Judge one document text against the question's checkable points."""
    j = JUDGES[judge]
    key = _hash("support", judge, j["model"], j["effort"], SUPPORT_SYSTEM, SUPPORT_SCHEMA, question, points, text,
                CHUNK_CHARS, OVERLAP_CHARS)

    def run():
        parts = chunks(text)
        per_point = [{"supported": False, "quote": "", "claimed": False, "quote_mismatch": False, "chunk": None}
                     for _ in points]
        calls = []
        for ci, part in enumerate(parts, 1):
            prompt = support_prompt(question, points, part, (ci, len(parts)))
            bad = []
            for _ in range(max_bad_outputs + 1):
                res = j["call"](SUPPORT_SYSTEM, prompt, SUPPORT_SCHEMA)
                try:
                    pts = _validate(res.structured, len(points))
                    break
                except ValueError as e:
                    bad.append(str(e))
            else:
                raise RuntimeError(f"malformed support output {len(bad)} times: {bad}")
            calls.append({"chunk": ci, "latency_s": res.latency_s, "usage": res.usage,
                          "cost_usd": getattr(res, "cost_usd", None), "malformed": bad,
                          "rate_limit": getattr(res, "rate_limit", None), "raw_points": pts})
            for i, p in enumerate(pts):
                if not p["supported"]:
                    continue
                pp = per_point[i]
                pp["claimed"] = True
                if pp["supported"]:
                    continue
                if quote_found(p["quote"], part):
                    pp.update(supported=True, quote=p["quote"], chunk=ci, quote_mismatch=False)
                elif not pp["quote"]:
                    pp.update(quote=p["quote"], quote_mismatch=True, chunk=ci)
        return {"judge": judge, "model": j["model"], "effort": j["effort"], "n_chunks": len(parts),
                "text_chars": len(text), "points": per_point, "calls": calls}

    return _cached(cache / judge / f"support-{key}.json", run)


def survey(title: str | None, abstract: str | None, *, judge: str = "claude", cache: Path = CACHE) -> dict:
    """Does this document mainly summarize prior work rather than report new results?"""
    j = JUDGES[judge]
    title, abstract = (title or "").strip(), (abstract or "").strip()
    key = _hash("survey", judge, j["model"], j["effort"], SURVEY_SYSTEM, SURVEY_SCHEMA, title, abstract)

    def run():
        prompt = f"Title: {title or '(none)'}\n\nAbstract or opening text:\n<<<\n{abstract or '(none)'}\n>>>"
        for _ in range(3):
            res = j["call"](SURVEY_SYSTEM, prompt, SURVEY_SCHEMA)
            s = res.structured or {}
            if isinstance(s.get("summary"), bool):
                return {"judge": judge, "model": j["model"], "summary": s["summary"], "reason": s.get("reason", ""),
                        "latency_s": res.latency_s, "usage": res.usage, "cost_usd": getattr(res, "cost_usd", None)}
        raise RuntimeError("malformed survey output 3 times")

    return _cached(cache / judge / f"survey-{key}.json", run)
