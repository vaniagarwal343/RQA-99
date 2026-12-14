"""API keys from the project's .env, returned as a dict and never placed in
os.environ (so judge subprocesses and logs never see them)."""

from __future__ import annotations

from .data import ROOT


def load_keys(path=None) -> dict[str, str]:
    path = path or ROOT / ".env"
    keys = {}
    for line in open(path):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        keys[k.strip()] = v.strip().strip('"').strip("'")
    return keys


def require(keys: dict[str, str], name: str) -> str:
    v = keys.get(name, "")
    if not v:
        raise RuntimeError(f"{name} is not set in .env")
    return v
