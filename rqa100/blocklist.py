"""Blocklist matching on returned URLs (processing step 2 and the checks).

Host-only entries match the host and every subdomain. Path entries match the
same host+path, or a longer path that continues after a '/', '?', '#', '.',
or a 'v' (arXiv versions such as 2509.00496v2). Matching ignores scheme,
'www.' and case, so it errs toward catching benchmark pages. Any URL that
carries the ResearchQA arXiv id (any host, any version) is also caught.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

BENCHMARK_ARXIV_ID = "2509.00496"
_ARXIV_RE = re.compile(r"(?<!\d)2509\.00496(?:v\d+)?(?!\d)")


def norm(url: str) -> tuple[str, str]:
    s = urlsplit(url.strip())
    host = (s.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host, (host + s.path).lower().rstrip("/")


def match(url: str, entries: list[str]) -> str | None:
    """The blocklist entry a URL hits, or None."""
    host, hp = norm(url)
    for entry in entries:
        e = entry.lower().strip().rstrip("/")
        if e.startswith(("http://", "https://")):
            e = norm(e)[1]
        if "/" not in e:
            if host == e or host.endswith("." + e):
                return entry
        elif hp == e or (hp.startswith(e) and hp[len(e)] in "/?#.v"):
            return entry
    if _ARXIV_RE.search(url):
        return f"arXiv:{BENCHMARK_ARXIV_ID}"
    return None
