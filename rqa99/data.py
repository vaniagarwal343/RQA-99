"""ResearchQA loading, pinned to the revision and checksum in config/dataset.json."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _records(path: Path) -> list[dict]:
    rows = pq.read_table(path).to_pylist()
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "general_domain": r["general_domain"],
            "subdomain": r["subdomain"],
            "field": r["field"],
            "query": r["query"],
            "date": str(r["date"])[:10] if r["date"] is not None else None,
            "rubric": [
                {"rubric_item": it["rubric_item"], "rqa_type": list(it["type"] or []),
                 "citation_metadata": it["citation_metadata"]}
                for it in r["rubric"]
            ],
        })
    return out


def load_test() -> list[dict]:
    """The pinned test split; refuses to load if the checksum differs."""
    meta = json.loads((CONFIG / "dataset.json").read_text())
    path = ROOT / meta["local_path"]
    got = sha256_file(path)
    if got != meta["sha256"]:
        raise RuntimeError(f"test split checksum {got} != pinned {meta['sha256']}")
    recs = _records(path)
    if len(recs) != meta["rows"]:
        raise RuntimeError(f"test split has {len(recs)} rows, pinned {meta['rows']}")
    return recs


def load_valid() -> list[dict]:
    """Validation split: used only to develop and test prompts, never scored."""
    return _records(ROOT / "data" / "raw" / "valid-00000-of-00001.parquet")
