import pytest

from rqa100 import tagging


def test_prompt_shows_only_question_and_item_text():
    q = {"id": "x", "query": "Q?", "rubric": [
        {"rubric_item": "Item one?", "rqa_type": ["Citation"], "citation_metadata": {"url": "https://example.org/p"}},
        {"rubric_item": "Item two?", "rqa_type": ["Other"], "citation_metadata": None},
    ]}
    p = tagging.build_prompt(q)
    assert "1. Item one?" in p and "2. Item two?" in p and "Q?" in p
    assert "Citation" not in p and "Other" not in p and "example.org" not in p


def test_validate_accepts_complete_ordered_labels():
    out = {"items": [{"n": 1, "checkable": True, "reason": "a"}, {"n": 2, "checkable": False, "reason": "b"}]}
    assert len(tagging.validate(out, 2)) == 2


@pytest.mark.parametrize("out", [
    {"items": [{"n": 1, "checkable": True, "reason": "a"}]},                                            # too few
    {"items": [{"n": 2, "checkable": True, "reason": "a"}, {"n": 1, "checkable": True, "reason": "b"}]},  # misordered
    {"items": [{"n": 1, "checkable": "yes", "reason": "a"}, {"n": 2, "checkable": True, "reason": "b"}]},  # not bool
    {"labels": []},
])
def test_validate_rejects_malformed(out):
    with pytest.raises(ValueError):
        tagging.validate(out, 2)


def test_prompt_key_changes_with_model():
    assert tagging.prompt_key("m1", "high") != tagging.prompt_key("m2", "high")
