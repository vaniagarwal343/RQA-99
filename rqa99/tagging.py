"""Rubric-item tagging (checkable / not checkable) with the main judge.

One judge call per question: the judge sees the question and the text of all
its rubric items, never ResearchQA's type labels or citation metadata.
Results are cached per question, keyed by the prompt, model and effort, so a
prompt change can never silently reuse old tags.
"""

from __future__ import annotations

import uuid
import hashlib
import json
from pathlib import Path

from . import claude_cli
from .data import ROOT

PROMPTS = ROOT / "prompts"
SYSTEM = (PROMPTS / "tagging_system.md").read_text()

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "checkable": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["n", "checkable", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

MIN_CHECKABLE = 4


def build_prompt(q: dict) -> str:
    lines = ["Research question:", q["query"], "", "Rubric items:"]
    for i, it in enumerate(q["rubric"], 1):
        lines.append(f"{i}. {it['rubric_item']}")
    lines += ["", f"Label all {len(q['rubric'])} items."]
    return "\n".join(lines)


def prompt_key(model: str = claude_cli.MODEL, effort: str = claude_cli.EFFORT) -> str:
    h = hashlib.sha256()
    for part in (SYSTEM, json.dumps(SCHEMA, sort_keys=True), model, effort):
        h.update(part.encode())
        h.update(b"\0")
    return h.hexdigest()[:16]


def validate(structured: dict, n_items: int) -> list[dict]:
    items = structured.get("items")
    if not isinstance(items, list) or len(items) != n_items:
        raise ValueError(f"expected {n_items} labels, got {len(items) if isinstance(items, list) else items!r}")
    for i, it in enumerate(items, 1):
        if it.get("n") != i:
            raise ValueError(f"label {i} has number {it.get('n')}")
        if not isinstance(it.get("checkable"), bool):
            raise ValueError(f"label {i} checkable is not a boolean")
    return items


def tag_question(q: dict, cache_dir: Path, *, max_bad_outputs: int = 2) -> dict:
    """Tag every rubric item of one question (cached)."""
    key = prompt_key()
    path = cache_dir / f"{q['id']}.{key}.json"
    if path.exists():
        return json.loads(path.read_text())
    prompt = build_prompt(q)
    bad = []
    for _ in range(max_bad_outputs + 1):
        res = claude_cli.call(SYSTEM, prompt, SCHEMA)
        try:
            labels = validate(res.structured, len(q["rubric"]))
            break
        except ValueError as e:
            bad.append(str(e))
    else:
        raise RuntimeError(f"{q['id']}: malformed tagging output {len(bad)} times: {bad}")
    tags = [
        {"n": i, "rubric_item": it["rubric_item"], "checkable": lab["checkable"], "reason": lab["reason"]}
        for i, (it, lab) in enumerate(zip(q["rubric"], labels), 1)
    ]
    rec = {
        "id": q["id"],
        "general_domain": q["general_domain"],
        "prompt_key": key,
        "model": res.model,
        "effort": res.effort,
        "claude_code_version": res.claude_code_version,
        "started_at": res.started_at,
        "latency_s": res.latency_s,
        "cost_usd": res.cost_usd,
        "usage": res.usage,
        "init_check": res.init_check,
        "malformed_retries": bad,
        "n_items": len(tags),
        "n_checkable": sum(t["checkable"] for t in tags),
        "tags": tags,
    }
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")  # unique per writer: identical units may run at once
    tmp.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    tmp.replace(path)
    return rec
