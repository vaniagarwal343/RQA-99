import json

import httpx
import pytest

from rqa100 import blocklist, clients

APIS = clients.load_apis()
KEYS = {spec["key_env"]: "test-key" for spec in APIS.values()}
BL = clients.load_blocklist()


def test_render_fills_question_and_blocklist():
    b = clients.render(APIS["parallel"]["body"], "Q?", ["a.com/x"])
    assert b == {"objective": "Q?", "search_queries": ["Q?"],
                 "advanced_settings": {"source_policy": {"exclude_domains": ["a.com/x"]}}}


def test_render_drops_exclusions_when_none():
    assert clients.render(APIS["parallel"]["body"], "Q?", None) == {"objective": "Q?", "search_queries": ["Q?"]}
    assert "excludeDomains" not in clients.render(APIS["exa"]["body"], "Q?", None)
    assert clients.render(APIS["keenable"]["body"], "Q?", []) == {"query": "Q?"}


def test_accepted_blocklist():
    assert clients.accepted_blocklist(APIS["exa"], BL) == BL
    assert clients.accepted_blocklist(APIS["keenable"], BL) == ["cylumn.com"]
    with pytest.raises(ValueError):
        clients.accepted_blocklist({"blocklist": "pending live check"}, BL)


def _client(responses):
    seq = iter(responses)

    def handler(request):
        status, body = next(seq)
        return httpx.Response(status, json=body) if isinstance(body, dict) else httpx.Response(status, text=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_retries_transient_then_succeeds_and_hides_key():
    c = _client([(503, "busy"), (429, "slow down"), (200, {"results": [{"url": "https://x.org"}]})])
    rec = clients.call("exa", "Q?", blocklist=None, apis=APIS, keys=KEYS, client=c, sleep=lambda s: None)
    assert rec["ok"] and rec["status"] == 200 and len(rec["attempts"]) == 3
    assert [a["status"] for a in rec["attempts"]] == [503, 429, 200]
    assert "test-key" not in json.dumps(rec)


def test_gives_up_after_retries_and_records_failure():
    c = _client([(502, "bad gateway")] * 4)
    rec = clients.call("exa", "Q?", blocklist=None, apis=APIS, keys=KEYS, client=c, sleep=lambda s: None)
    assert not rec["ok"] and len(rec["attempts"]) == 4 and rec["error"].startswith("HTTP 502")


def test_non_transient_error_is_not_retried():
    c = _client([(400, {"error": "invalid_filter"})])
    rec = clients.call("keenable", "Q?", blocklist=None, apis=APIS, keys=KEYS, client=c, sleep=lambda s: None)
    assert not rec["ok"] and len(rec["attempts"]) == 1 and "invalid_filter" in rec["error"]


def test_linkup_no_result_is_an_empty_result_not_an_error():
    c = _client([(400, {"statusCode": 400, "error": {"code": "SEARCH_QUERY_NO_RESULT", "message": "The query did not yield any result"}})])
    spec = dict(APIS)
    spec["linkup"] = dict(APIS["linkup"], empty_result={"status": 400, "contains": "SEARCH_QUERY_NO_RESULT"})
    rec = clients.call("linkup", "Q?", blocklist=None, apis=spec, keys=KEYS, client=c, sleep=lambda s: None)
    assert rec["ok"] and rec["empty_result"] and rec["error"] is None


@pytest.mark.parametrize("url,hit", [
    ("https://arxiv.org/abs/2509.00496", "arxiv.org/abs/2509.00496"),
    ("https://arxiv.org/abs/2509.00496v2", "arxiv.org/abs/2509.00496"),
    ("http://www.arxiv.org/pdf/2509.00496v1.pdf", "arxiv.org/pdf/2509.00496"),
    ("https://export.arxiv.org/abs/2509.00496", "arXiv:2509.00496"),
    ("https://doi.org/10.48550/arxiv.2509.00496", "arXiv:2509.00496"),
    ("https://paperswithcode.co/paper/2509.00496", "arXiv:2509.00496"),
    ("https://example.org/12509.00496", None),
    ("https://researchqa.cylumn.com/leaderboard", "cylumn.com"),
    ("https://github.com/realliyifei/ResearchQA/tree/main/data", "github.com/realliyifei/ResearchQA"),
    ("https://huggingface.co/datasets/realliyifei/ResearchQA/viewer", "huggingface.co/datasets/realliyifei/ResearchQA"),
    ("https://www.alphaxiv.org/abs/2509.00496", "alphaxiv.org/abs/2509.00496"),
    ("https://aclanthology.org/2026.tacl-1.62/", "aclanthology.org/2026.tacl-1.62"),
    ("https://aclanthology.org/2026.tacl-1.62.pdf", "aclanthology.org/2026.tacl-1.62"),
    ("https://arxiv.org/abs/2509.004961", None),
    ("https://arxiv.org/abs/2509.00495", None),
    ("https://github.com/realliyifei/other-repo", None),
    ("https://notcylumn.com/x", None),
    ("https://huggingface.co/datasets/realliyifei/ResearchQA-other", None),
])
def test_blocklist_match(url, hit):
    assert blocklist.match(url, BL) == hit


def test_firecrawl_request_and_results():
    assert clients.render(APIS["firecrawl"]["body"], "Q?", clients.accepted_blocklist(APIS["firecrawl"], BL)) == {"query": "Q?"}
    resp = {"success": True, "creditsUsed": 2, "data": {"web": [
        {"url": "https://a.org/x", "title": "A", "description": "alpha", "position": 1},
        {"url": "https://b.org/y", "title": "B", "position": 2}]}}
    assert clients.result_items("firecrawl", resp) == [
        {"url": "https://a.org/x", "title": "A", "text": "alpha"},
        {"url": "https://b.org/y", "title": "B", "text": ""}]
    assert clients.result_items("firecrawl", {"success": False, "error": "x"}) == []


def test_firecrawl_live_check_shape():
    from rqa100.data import ROOT
    p = ROOT / "data" / "checks" / "firecrawl-2026-12-13.json"
    if not p.exists():
        pytest.skip("live check file not present")
    items = clients.result_items("firecrawl", json.loads(p.read_text()))
    assert len(items) == 10 and all(i["url"] and i["text"] for i in items)
