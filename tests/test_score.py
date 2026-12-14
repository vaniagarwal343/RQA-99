from rqa100 import score


def th(t):
    return f"h:{t}"


def rec(docs, kept, pre):
    return {"docs": docs, "kept_ranks": kept, "pre_survey_ranks": pre}


def test_question_scores_union_over_documents():
    docs = [
        {"rank": 1, "key": "k1", "fetch_ok": True, "api_text": "a"},
        {"rank": 2, "key": "k2", "fetch_ok": True, "api_text": "b"},
        {"rank": 3, "key": "k3", "fetch_ok": False, "api_text": "c"},   # unverifiable: no FOUND credit
        {"rank": 4, "key": "k4", "fetch_ok": True, "api_text": ""},     # survey-removed
    ]
    found = {"k1": {1, 2}, "k2": {2, 3}, "k3": {4}, "k4": {5, 6}}
    handed = {"h:a": {1}, "h:c": {4}}
    s = score.question_scores(rec(docs, [1, 2, 3], [1, 2, 3, 4]), 8, found, handed, th)
    assert s["FOUND"] == 3 / 8            # items 1,2,3
    assert s["HANDED_OVER"] == 2 / 8      # items 1 (doc1 text) and 4 (doc3 text)
    assert s["SURVEYS_KEPT"] == 5 / 8     # adds items 5,6 from the survey-removed doc
    assert s["supporting"] == {"k1": {1, 2}, "k2": {2, 3}}


def test_failed_call_scores_zero():
    s = score.question_scores({"failed": True}, 8, {}, {}, th)
    assert s["failed"] and s["FOUND"] == 0.0


def test_bootstrap_is_deterministic_and_brackets_mean():
    vals = [0.1, 0.5, 0.9, 0.4, 0.6, 0.3, 0.7, 0.2]
    m, lo, hi = score.bootstrap_ci(vals, "s", draws=2000)
    assert lo <= m <= hi and score.bootstrap_ci(vals, "s", draws=2000) == (m, lo, hi)
    assert score.bootstrap_ci([0.5] * 5, "s", draws=100) == (0.5, 0.5, 0.5)


def test_pairwise_verdicts():
    a = [0.9, 0.8, 0.85, 0.95, 0.9, 0.88, 0.92, 0.87]
    b = [0.1, 0.2, 0.15, 0.05, 0.1, 0.12, 0.08, 0.13]
    c = [0.9, 0.8, 0.86, 0.94, 0.9, 0.89, 0.91, 0.87]
    rows = {(r["a"], r["b"]): r for r in score.pairwise({"a": a, "b": b, "c": c}, "s", draws=2000)}
    assert rows[("a", "b")]["verdict"] == "a higher"
    assert rows[("b", "c")]["verdict"] == "c higher"
    assert rows[("a", "c")]["verdict"] == "tie"


def test_judge_settings_match_frozen_record():
    import json
    from rqa100 import claude_cli, codex_cli, judge
    from rqa100.data import CONFIG
    j = json.loads((CONFIG / "judges.json").read_text())
    assert (claude_cli.MODEL, claude_cli.EFFORT) == (j["main"]["model"], j["main"]["effort"])
    assert (codex_cli.MODEL, codex_cli.EFFORT) == (j["second"]["model"], j["second"]["effort"])
    assert (judge.CHUNK_CHARS, judge.OVERLAP_CHARS) == (j["chunking"]["chunk_chars"], j["chunking"]["overlap_chars"])


def test_study_side_failures_are_recognized():
    import importlib.util
    from rqa100.data import ROOT
    spec = importlib.util.spec_from_file_location("score_run", ROOT / "scripts" / "score_run.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    assert m.study_side({"status": 401, "error": "HTTP 401: bad key"})
    assert m.study_side({"status": 429, "error": "HTTP 429: monthly credits exhausted"})
    assert not m.study_side({"status": 503, "error": "HTTP 503: service unavailable"})
    assert not m.study_side({"status": 429, "error": "HTTP 429: too many requests"})
    assert not m.study_side({"status": None, "error": "ReadTimeout"})


def test_fetch_out_of_credits_blocks_scoring():
    import importlib.util
    from rqa100.data import ROOT
    spec = importlib.util.spec_from_file_location("score_run", ROOT / "scripts" / "score_run.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    bad = {"url": "u1", "fetch": {"ok": False, "status": 400, "error_body": {"message": "Not enough credits", "statusCode": 400}}}
    pdf = {"url": "u2", "fetch": {"ok": False, "status": 400, "error_body": {"message": "Text extraction from PDF is not fully supported yet."}}}
    ok = {"url": "u3", "fetch": {"ok": True, "status": 200}}
    assert m.fetch_study_side({("q", "a"): {"docs": [bad, pdf, ok]}}) == ["u1"]
