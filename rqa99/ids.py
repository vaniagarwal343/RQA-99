"""Processing step 1 (part 1): paper ids from URLs.

Recognizes arXiv ids (new and old style, any version, abs/pdf/html, mirrors
that put the id in the path, DataCite arXiv DOIs), DOIs (doi.org links and
DOIs embedded in publisher URLs), PubMed ids and PMC ids. Pages without an id
in the URL get one from their citation_* meta tags after fetching (fetch.py),
or stay plain web pages.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, unquote, urlsplit

_ARXIV_NEW = r"(\d{4}\.\d{4,5})(?:v\d+)?"
_ARXIV_OLD = r"([a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?"
_ARXIV_HOSTS = ("arxiv.org", "export.arxiv.org", "alphaxiv.org", "arxiv.gg", "ar5iv.labs.arxiv.org", "ar5iv.org")
_ARXIV_PATH = re.compile(rf"^/(?:abs|pdf|html|format|overview)/(?:{_ARXIV_NEW}|{_ARXIV_OLD})(?:\.pdf)?/?$", re.I)
_DATACITE_ARXIV = re.compile(rf"^10\.48550/arxiv\.(?:{_ARXIV_NEW}|{_ARXIV_OLD})$", re.I)
_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>#?]+)", re.I)
_PMC = re.compile(r"\b(PMC\d{1,9})\b", re.I)
# DOI tails that are page furniture rather than part of the DOI
_DOI_TAIL = re.compile(r"(/(?:full|abstract|pdf|epdf|html|fulltext|meta|figures|references|suppl|citedby|"
                       r"pdfdirect|reader|summary|full-text|full\.pdf|abs))+$", re.I)
_NATURE_ARTICLE = re.compile(r"^/articles/(s\d{5}-\d{3}-\d{5}-[0-9a-z]|[a-z]+\d{4,}[a-z0-9]*)$", re.I)


def _clean_doi(doi: str) -> str:
    doi = unquote(doi).strip().rstrip(".,;)")
    doi = _DOI_TAIL.sub("", doi)
    if doi.lower().endswith(".pdf"):
        doi = doi[:-4]
    return doi.lower()


def arxiv_from_doi(doi: str) -> str | None:
    m = _DATACITE_ARXIV.match(doi)
    return (m.group(1) or m.group(2)) if m else None


def ids_from_url(url: str) -> dict[str, str]:
    """Paper ids visible in a URL: keys among arxiv, doi, pmid, pmcid."""
    out: dict[str, str] = {}
    try:
        s = urlsplit(url.strip())
    except ValueError:
        return out
    host = (s.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    path = unquote(s.path)

    if host in _ARXIV_HOSTS or host.endswith(".arxiv.org"):
        m = _ARXIV_PATH.match(path)
        if m:
            out["arxiv"] = (m.group(1) or m.group(2)).lower()
            return out
    if host in ("pubmed.ncbi.nlm.nih.gov",):
        seg = path.strip("/").split("/")[0] if path.strip("/") else ""
        if seg.isdigit():
            out["pmid"] = seg
        elif _PMC.fullmatch(seg or ""):
            out["pmcid"] = seg.upper()          # Valyu writes PMC ids on the PubMed host
        return out
    if host in ("ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov", "europepmc.org"):
        m = _PMC.search(path)
        if m:
            out["pmcid"] = m.group(1).upper()
            return out
        m = re.search(r"/(?:pubmed|abstract/MED|article/MED)/(\d{4,9})\b", path, re.I)
        if m:
            out["pmid"] = m.group(1)
            return out
    if host in ("doi.org", "dx.doi.org"):
        doi = _clean_doi(path.lstrip("/"))
        if doi.startswith("10."):
            a = arxiv_from_doi(doi)
            out.update({"arxiv": a} if a else {"doi": doi})
        return out
    if host == "nature.com" or host.endswith(".nature.com"):
        m = _NATURE_ARTICLE.match(path.rstrip("/"))
        if m:
            out["doi"] = f"10.1038/{m.group(1).lower()}"
            return out
    # DOI in a query parameter (e.g. PLOS ?id=10.1371/...)
    for vals in parse_qs(s.query).values():
        for v in vals:
            m = _DOI.search(unquote(v))
            if m:
                out["doi"] = _clean_doi(m.group(1))
                return out
    # DOI embedded in the path (publisher sites: /doi/10..., /article/10..., /content/10...)
    cands = doi_candidates_from_path(path)
    if cands:
        a = arxiv_from_doi(cands[-1])
        if a:
            out["arxiv"] = a
        else:
            out["doi"] = cands[0]
            if len(cands) > 1:
                out["doi_candidates"] = cands
    return out


_BIORXIV = re.compile(r"10\.1101/(?:\d{4}\.\d{2}\.\d{2}\.\d{6}|\d{6})", re.I)


def doi_candidates_from_path(path: str) -> list[str]:
    """DOI readings of a publisher path, longest first. Publisher URLs often
    continue after the DOI (/137441/slug), while some DOIs themselves contain
    slashes (10.1149/1945-7111/ab9929, 10.1155/2022/9047554), so every reading
    is kept; OpenAlex decides which one is a real work (openalex.lookup).
    bioRxiv/medRxiv ids drop their version and view suffixes."""
    m = _DOI.search(path)
    if not m:
        return []
    raw = unquote(m.group(1))
    b = _BIORXIV.match(raw)
    if b:
        return [b.group(0).lower()]
    raw = _clean_doi(raw).rstrip("/")
    prefix, _, suffix = raw.partition("/")
    segs = [x for x in suffix.split("/") if x]
    return [f"{prefix}/{'/'.join(segs[:k])}" for k in range(len(segs), 0, -1)]


_META = {
    "citation_doi": "doi", "dc.identifier": "doi", "prism.doi": "doi", "bepress_citation_doi": "doi",
    "citation_arxiv_id": "arxiv", "citation_pmid": "pmid",
}


def ids_from_meta(meta: dict[str, list[str]]) -> dict[str, str]:
    """Paper ids from a page's meta tags (lowercased names -> values)."""
    out: dict[str, str] = {}
    for name, key in _META.items():
        for v in meta.get(name, []):
            v = v.strip()
            if not v or key in out:
                continue
            if key == "doi":
                m = _DOI.search(v)
                if m:
                    doi = _clean_doi(m.group(1))
                    a = arxiv_from_doi(doi)
                    if a:
                        out.setdefault("arxiv", a)
                    else:
                        out["doi"] = doi
            elif key == "arxiv":
                m = re.search(rf"{_ARXIV_NEW}|{_ARXIV_OLD}", v)
                if m:
                    out["arxiv"] = (m.group(1) or m.group(2)).lower()
            elif key == "pmid" and v.isdigit():
                out["pmid"] = v
    return out


def normalize_url(url: str) -> str:
    """Key for non-paper pages: scheme, 'www.', fragment and trailing slash dropped."""
    s = urlsplit(url.strip())
    host = (s.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    q = f"?{s.query}" if s.query else ""
    return f"{host}{s.path.rstrip('/')}{q}"
