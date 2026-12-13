import importlib.util

import pytest

from rqa100.data import ROOT

_spec = importlib.util.spec_from_file_location("judge_agreement", ROOT / "scripts" / "judge_agreement.py")
ja = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ja)


def unit(key, kind, verdicts, judge="claude", claimed=None):
    claimed = claimed or {}
    return {"qid": "q", "kind": kind, "key": key, "judge": judge, "model": f"{judge}-model",
            "points": [{"n": n, "supported": v, "claimed": claimed.get(n, v)} for n, v in verdicts]}


def units(*us):
    return {(u["qid"], u["kind"], u["key"]): u for u in us}


def test_kappa_known_value():
    pairs = [(True, True)] * 4 + [(True, False)] * 2 + [(False, False)] * 4
    # observed 0.8; expected 0.6*0.4 + 0.4*0.6 = 0.48
    assert ja.kappa(pairs) == pytest.approx(0.32 / 0.52)


def test_kappa_when_neither_judge_varies():
    assert ja.kappa([(True, True)] * 3) == 1.0


def test_points_are_matched_by_item_number_not_list_order():
    m = units(unit("k", "found", [(1, True), (2, False)]))
    s = units(unit("k", "found", [(2, False), (1, True)], judge="codex"))
    assert ja.pairs_for(m, s) == [(True, True), (False, False)]


def test_mismatched_points_or_unit_missing_from_main_judge_raise():
    m = units(unit("k", "found", [(1, True)]))
    with pytest.raises(ValueError):
        ja.pairs_for(m, units(unit("k", "found", [(1, True), (2, True)], judge="codex")))
    with pytest.raises(ValueError):
        ja.pairs_for(m, units(unit("other", "found", [(1, True)], judge="codex")))


def test_agreement_rows_count_only_the_second_judges_units():
    m = units(unit("a", "found", [(1, True), (2, True), (3, False)]),
              unit("h", "handed_over", [(1, False), (2, True), (3, False)]),
              unit("b", "found", [(1, True), (2, True), (3, True)]))  # not in the sample
    s = units(unit("a", "found", [(1, True), (2, False), (3, False)], judge="codex"),
              unit("h", "handed_over", [(1, True), (2, True), (3, False)], judge="codex"))
    rows = {r["subset"]: r for r in ja.agreement_rows(m, s)}
    assert rows["found"] == {"subset": "found", "documents": 1, "point_judgments": 3, "both_yes": 1,
                                  "claude_only_yes": 1, "codex_only_yes": 0, "both_no": 1, "agreement": 0.6667,
                                  "kappa": 0.4, "claude_yes": 2, "codex_yes": 1}
    a = rows["all"]
    assert (a["documents"], a["point_judgments"], a["both_yes"], a["claude_only_yes"], a["codex_only_yes"],
            a["both_no"]) == (2, 6, 2, 1, 1, 2)
    assert (a["agreement"], a["kappa"], a["claude_yes"], a["codex_yes"]) == (0.6667, 0.3333, 3, 3)


def test_quote_match_is_verified_over_claimed():
    j = units(unit("a", "found", [(1, True), (2, False), (3, False)], claimed={2: True}))
    r = ja.quote_row(j, "all")
    assert (r["judge"], r["documents"], r["claimed_yes"], r["quote_verified"], r["quote_match"]) == ("claude", 1, 2, 1, 0.5)


def test_results_section_replaces_an_earlier_copy(tmp_path):
    p = tmp_path / "RESULTS.md"
    p.write_text("| a |\n|---|\n| 1 |\n")
    ja.write_section(p, "| x |\n|---|\n| 2 |\n")
    ja.write_section(p, "| x |\n|---|\n| 3 |\n")
    t = p.read_text()
    assert t == "| a |\n|---|\n| 1 |\n\n" + ja.MARK + "\n| x |\n|---|\n| 3 |\n"
