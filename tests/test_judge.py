from types import SimpleNamespace

from rqa100 import judge

DOC = "Cadmium (Cd) accumulates in the human placenta,\nwhere it induces metallothionein. Zinc transfer to the fetus falls."


def fake_call(answers):
    seq = iter(answers)

    def call(system, prompt, schema):
        return SimpleNamespace(structured=next(seq), latency_s=0.1, usage={}, cost_usd=0.0, rate_limit=None)
    return call


def test_quote_check_normalizes_whitespace_only():
    assert judge.quote_found("accumulates in the human placenta, where it induces", DOC)
    assert not judge.quote_found("accumulates in the placenta", DOC)          # edited quote
    assert not judge.quote_found("Cadmium (Cd) accumulates ... metallothionein", DOC)
    assert not judge.quote_found("", DOC)
    assert not judge.quote_found("cadmium (cd) accumulates", DOC)             # case matters


def test_support_counts_only_verified_quotes(tmp_path, monkeypatch):
    answers = [{"points": [
        {"n": 1, "supported": True, "quote": "Cadmium (Cd) accumulates in the human placenta, where it induces metallothionein."},
        {"n": 2, "supported": True, "quote": "Cadmium damages placental blood vessels."},   # not in the text
        {"n": 3, "supported": False, "quote": ""}]}]
    monkeypatch.setitem(judge.JUDGES, "claude", dict(judge.JUDGES["claude"], call=fake_call(answers)))
    r = judge.support("Q?", ["p1", "p2", "p3"], DOC, cache=tmp_path)
    assert [p["supported"] for p in r["points"]] == [True, False, False]
    assert [p["quote_mismatch"] for p in r["points"]] == [False, True, False]
    assert [p["claimed"] for p in r["points"]] == [True, True, False]


def test_support_chunks_long_documents_and_any_chunk_supports(tmp_path, monkeypatch):
    monkeypatch.setattr(judge, "CHUNK_CHARS", 60)
    monkeypatch.setattr(judge, "OVERLAP_CHARS", 10)
    text = "A" * 50 + " The key finding is here. " + "B" * 80
    parts = judge.chunks(text, 60, 10)
    assert len(parts) == 3 and all(len(p) <= 60 for p in parts)
    answers = [{"points": [{"n": 1, "supported": False, "quote": ""}]}] * (len(parts) - 1)
    answers.insert(1, {"points": [{"n": 1, "supported": True, "quote": "The key finding is here."}]})
    monkeypatch.setitem(judge.JUDGES, "claude", dict(judge.JUDGES["claude"], call=fake_call(answers)))
    r = judge.support("Q?", ["p1"], text, cache=tmp_path)
    assert r["n_chunks"] == 3 and r["points"][0]["supported"] and r["points"][0]["chunk"] == 2


def test_support_retries_malformed_and_caches(tmp_path, monkeypatch):
    calls = []

    def call(system, prompt, schema):
        calls.append(1)
        good = {"points": [{"n": 1, "supported": False, "quote": ""}]}
        return SimpleNamespace(structured=good if len(calls) > 1 else {"points": []}, latency_s=0, usage={},
                               cost_usd=0, rate_limit=None)
    monkeypatch.setitem(judge.JUDGES, "claude", dict(judge.JUDGES["claude"], call=call))
    judge.support("Q?", ["p1"], DOC, cache=tmp_path)
    judge.support("Q?", ["p1"], DOC, cache=tmp_path)
    assert len(calls) == 2


def test_prompt_marks_parts_only_when_split():
    assert "(part 2 of 3)" in judge.support_prompt("Q", ["a"], "t", (2, 3))
    assert "(part" not in judge.support_prompt("Q", ["a"], "t", (1, 1))
