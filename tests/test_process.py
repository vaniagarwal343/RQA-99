import json

import httpx

from rqa100 import clients, openalex, process

Q = "How does cadmium exposure affect placental nutrient transfer, and what implications does this have for fetal development?"
BODY = "Cadmium accumulates in the placenta and binds metallothionein, reducing zinc transfer to the fetus. " * 10

WORKS = {
    "pmcid:PMC1234567": {"openalex_id": "W1", "type": "review", "title": "Cadmium and the placenta", "abstract": "We review...", "doi": "10.1/rev"},
    "doi:10.1/primary": {"openalex_id": "W2", "type": "article", "title": "Cadmium reduces zinc transfer", "abstract": "We measured...", "doi": "10.1/primary"},
    "arxiv:2501.00001": {"openalex_id": "W3", "type": "preprint", "title": "A preprint", "abstract": "New results.", "doi": None},
    "doi:10.1162/tacl.a.732": {"openalex_id": "W7167499343", "type": "article", "title": "R ESEARCH QA: Evaluating Scholarly Question Answering", "abstract": "", "doi": "10.1162/tacl.a.732"},
}


def fake_openalex(pids):
    for k, v in pids.items():
        if f"{k}:{v}" in WORKS:
            return WORKS[f"{k}:{v}"]
    return None


FETCH = {
    "https://example.org/blog-summary": {"ok": True, "text": "Blog. " + BODY, "title": "What science says about cadmium", "meta": {}},
    "https://example.org/a-review-page": {"ok": True, "text": BODY, "title": "A Review of Cadmium Toxicology", "meta": {}},
    "https://example.org/dataset-dump": {"ok": True, "text": "Question: " + Q.upper() + " Rubric: ...", "title": "dump", "meta": {}},
    "https://example.org/paywalled": {"ok": False, "failure": "http_403", "text": "", "title": None, "meta": {}},
}


def fake_fetch(url):
    return FETCH.get(url, {"ok": True, "text": BODY, "title": "Some page", "meta": {}})


def fake_judge(doc):
    return {"summary": "What science says" in (doc["title"] or ""), "reason": "test"}


CTX = process.Context(
    fetch=fake_fetch, openalex=fake_openalex, survey_judge=fake_judge,
    blocklist_entries=clients.load_blocklist(),
    blocked_keys={"arxiv:2509.00496", "doi:10.48550/arxiv.2509.00496", "doi:10.1162/tacl.a.732", "openalex:W7167499343"},
    blocked_titles={process.norm_title("ResearchQA: Evaluating Scholarly Question Answering")},
)

URLS = [
    "https://arxiv.org/abs/2509.00496v2",                 # 1 leak (URL entry)
    "https://doi.org/10.1162/tacl.a.732",                 # 2 leak (copy of the paper by DOI / OpenAlex work)
    "https://arxiv.org/abs/2501.00001",                   # 3 kept preprint
    "https://arxiv.org/pdf/2501.00001v2",                 # 4 duplicate of 3
    "https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/",        # 5 OpenAlex type review, judge no: kept (D33)
    "https://example.org/a-review-page",                  # 6 title keyword, judge no: kept (D33)
    "https://example.org/dataset-dump",                   # 7 question verbatim
    "https://doi.org/10.1/primary",                       # 8 kept paper
    "https://example.org/blog-summary",                   # 9 survey: judge
    "https://example.org/paywalled",                      # 10 kept but unverifiable
]


def run():
    response = {"results": [{"url": u, "title": f"t{i}", "highlights": [f"api text {i}"]} for i, u in enumerate(URLS, 1)]}
    return process.process_list("exa", Q, response, CTX)


def test_removal_reasons_and_kept_list():
    out = run()
    by_rank = {d["rank"]: d for d in out["docs"]}
    assert [by_rank[r]["removed"] for r in range(1, 11)] == [
        "blocklist_leak", "blocklist_leak", None, "duplicate", None, None, "question_verbatim", None, "survey", None]
    assert out["kept_ranks"] == [3, 5, 6, 8, 10]
    assert out["pre_survey_ranks"] == [3, 5, 6, 8, 9, 10]
    assert out["removed_counts"] == {"blocklist_leak": 2, "duplicate": 1, "survey": 1, "question_verbatim": 1}
    assert by_rank[5]["survey_signals_overruled"] == ["openalex_type"]
    assert by_rank[6]["survey_signals_overruled"] == ["title_keyword"]
    assert by_rank[9]["survey_reasons"] == ["judge_summary"]
    assert by_rank[5]["survey"]["type_hit"] and by_rank[6]["survey"]["title_hit"]   # still recorded
    assert by_rank[10]["fetch_ok"] is False
    assert by_rank[3]["key"] == "openalex:W3" and by_rank[4]["key"] == "openalex:W3"


def test_question_match_normalizes_case_whitespace_punctuation():
    assert process.contains_question("intro... HOW does  cadmium exposure affect placental nutrient transfer; and what "
                                     "implications does this have for fetal development!! more", Q)
    assert not process.contains_question("How does cadmium exposure affect placental transfer?", Q)


def test_survey_title_words():
    hits = ["A systematic review of X", "Meta-analysis of Y", "An overview", "Surveys of Z", "State of the art in W", "Reviews in Q"]
    misses = ["Peer-reviewed evidence on X", "Previewing Y", "Overviewing", "Surveyed farmers report Z"]
    assert all(process.SURVEY_TITLE.search(t) for t in hits)
    assert not any(process.SURVEY_TITLE.search(t) for t in misses)


def test_openalex_abstract_and_lookup(tmp_path):
    assert openalex.abstract_text({"cadmium": [0], "binds": [1], "zinc": [2]}) == "cadmium binds zinc"
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if "pmid" in req.url.path:
            return httpx.Response(404, json={"error": "Not Found"})
        return httpx.Response(200, json={"id": "https://openalex.org/W9", "type": "article", "display_name": "T",
                                         "abstract_inverted_index": {"a": [0]}, "ids": {"doi": "https://doi.org/10.1/X"}})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    w = openalex.lookup({"pmid": "1", "arxiv": "2501.00001"}, client=c, key="k", cache=tmp_path, sleep=lambda s: None)
    assert w["openalex_id"] == "W9" and w["doi"] == "10.1/x"
    assert calls == ["/works/pmid:1", "/works/doi:10.48550/arxiv.2501.00001"]
    openalex.lookup({"pmid": "1", "arxiv": "2501.00001"}, client=c, key="k", cache=tmp_path)
    assert len(calls) == 2  # both answers cached, including the 404


def test_judge_plus_keyword_records_all_reasons():
    ctx = process.Context(**{**CTX.__dict__, "survey_judge": lambda d: {"summary": True, "reason": "review"}})
    out = process.process_list("exa", Q, {"results": [{"url": "https://example.org/a-review-page", "highlights": ["x"]}]}, ctx)
    assert out["docs"][0]["removed"] == "survey" and out["docs"][0]["survey_reasons"] == ["title_keyword", "judge_summary"]


def test_dropped_questions_only_apply_to_main():
    from rqa100 import pipeline
    assert pipeline.dropped("pilot") == set()
    assert pipeline.dropped("main") == {"174539437530235575-s4"}
