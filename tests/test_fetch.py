import json

import httpx

from rqa100 import fetch

LONG = "Abstract\n" + "Interleukin-6 levels were elevated in long COVID patients. " * 20


def _client(responses, calls=None):
    seq = iter(responses)

    def handler(request):
        if calls is not None:
            calls.append(json.loads(request.content))
        status, body = next(seq)
        return httpx.Response(status, json=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_success_reads_text_title_and_meta(tmp_path):
    calls = []
    c = _client([(200, {"text": "  " + LONG, "metadata": {"citation_title": "IL-6 in long COVID", "citation_doi": "10.1/x"},
                        "credits": 6})], calls)
    r = fetch.fetch("https://example.org/a", client=c, key="k", cache=tmp_path)
    assert r["ok"] and r["failure"] is None and r["credits"] == 6
    assert r["title"] == "IL-6 in long COVID" and r["meta"]["citation_doi"] == ["10.1/x"]
    assert r["text"].startswith("Abstract\nInterleukin-6")
    assert calls == [{"url": "https://example.org/a"}]


def test_cache_hit_makes_no_request(tmp_path):
    c = _client([(200, {"text": LONG})])
    fetch.fetch("https://example.org/a", client=c, key="k", cache=tmp_path)
    boom = httpx.Client(transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(AssertionError("network"))))
    assert fetch.fetch("https://example.org/a", client=boom, key="k", cache=tmp_path)["ok"]


def test_dead_link_is_a_failure(tmp_path):
    c = _client([(404, {"message": "Not found", "statusCode": 404})])
    r = fetch.fetch("https://example.org/gone", client=c, key="k", cache=tmp_path)
    assert not r["ok"] and r["failure"] == "http_404"


def test_challenge_and_short_pages_are_failures(tmp_path):
    c = _client([(200, {"text": "Checking your browser before accessing pmc.ncbi.nlm.nih.gov ... reCAPTCHA"}),
                 (200, {"text": "Tiny page"})])
    assert fetch.fetch("https://e.org/1", client=c, key="k", cache=tmp_path)["failure"] == "blocked_challenge"
    assert fetch.fetch("https://e.org/2", client=c, key="k", cache=tmp_path)["failure"] == "too_little_text"


def test_transient_errors_are_retried(tmp_path):
    c = _client([(503, {"message": "busy"}), (429, {"message": "slow"}), (200, {"text": LONG})])
    r = fetch.fetch("https://e.org/3", client=c, key="k", cache=tmp_path, sleep=lambda s: None)
    assert r["ok"] and [a["status"] for a in r["attempts"]] == [503, 429, 200]


def test_title_falls_back_to_first_line(tmp_path):
    c = _client([(200, {"text": "My Paper Title\n" + LONG})])
    assert fetch.fetch("https://e.org/4", client=c, key="k", cache=tmp_path)["title"] == "My Paper Title"
