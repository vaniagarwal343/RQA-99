from rqa100 import draw


def _records(counts: dict[str, int]) -> list[dict]:
    return [{"id": f"{d}-{i:03d}", "general_domain": d} for d, n in counts.items() for i in range(n)]


COUNTS = {"A": 40, "B": 30, "C": 12, "D": 9, "E": 20, "F": 15, "G": 10}


def test_quotas_sum_and_are_even():
    p = draw.plan(_records(COUNTS), seed=1)
    assert sum(p["main_quota"].values()) == draw.MAIN_TOTAL == 100
    assert sum(p["pilot_quota"].values()) == draw.PILOT_TOTAL
    assert set(p["main_quota"].values()) <= {14, 15}
    assert len(p["extra_main_domains"]) == 2


def test_plan_is_deterministic_and_seed_sensitive():
    recs = _records(COUNTS)
    assert draw.plan(recs, 7) == draw.plan(list(reversed(recs)), 7)  # input order irrelevant
    assert draw.plan(recs, 7)["orders"] != draw.plan(recs, 8)["orders"]


def test_orders_are_permutations():
    p = draw.plan(_records(COUNTS), seed=3)
    for d, n in COUNTS.items():
        assert sorted(p["orders"][d]) == sorted(f"{d}-{i:03d}" for i in range(n))


def test_walk_fills_main_then_pilot_and_skips_rejects():
    order = [f"q{i}" for i in range(12)]
    checkable = {"q0": 5, "q1": 3, "q2": 4, "q3": 0, "q4": 8, "q5": 6, "q6": 7, "q7": 7}
    calls = []

    def nc(qid):
        calls.append(qid)
        return checkable.get(qid, 8)

    w = draw.walk_domain(order, main_quota=3, pilot_quota=2, n_checkable=nc)
    assert [x["id"] for x in w["main"]] == ["q0", "q2", "q4"]
    assert [x["id"] for x in w["pilot"]] == ["q5", "q6"]
    assert [x["id"] for x in w["rejected"]] == ["q1", "q3"]
    assert calls == ["q0", "q1", "q2", "q3", "q4", "q5", "q6"]  # stops once both quotas are met
    assert w["main_shortfall"] == 0 and w["pilot_shortfall"] == 0


def test_walk_reports_shortfall():
    w = draw.walk_domain(["a", "b", "c"], main_quota=3, pilot_quota=1, n_checkable=lambda q: 2 if q == "b" else 9)
    assert [x["id"] for x in w["main"]] == ["a", "c"]
    assert w["main_shortfall"] == 1 and w["pilot_shortfall"] == 1


def test_exclusion_removes_ids_and_keeps_the_rest_of_the_order():
    recs = _records(COUNTS)
    full = draw.plan(recs, seed=5)
    used = {full["orders"]["A"][0], full["orders"]["A"][3], full["orders"]["B"][1]}
    p = draw.plan(recs, seed=5, exclude=used)
    for d in COUNTS:
        assert p["orders"][d] == [i for i in full["orders"][d] if i not in used]
    assert {k: v for k, v in p.items() if k != "orders"} == {k: v for k, v in full.items() if k != "orders"}


def test_real_draw_never_reuses_rqa50_questions():
    import json
    from rqa100.data import CONFIG, load_test
    seed = json.loads((CONFIG / "seed.json").read_text())["seed"]
    excluded = set(json.loads((CONFIG / "excluded_rqa50.json").read_text())["ids"])
    assert len(excluded) == 58
    p = draw.plan(load_test(), seed, exclude=excluded)
    assert not excluded & {i for o in p["orders"].values() for i in o}


def test_walk_skips_named_questions_without_tagging():
    seen = []
    def nc(q):
        seen.append(q)
        return 9
    w = draw.walk_domain(["a", "b", "c", "d"], main_quota=2, pilot_quota=1, n_checkable=nc, skip={"b": "refused"})
    assert "b" not in seen
    assert [x["id"] for x in w["main"]] == ["a", "c"] and [x["id"] for x in w["pilot"]] == ["d"]
    assert w["rejected"] == [{"id": "b", "position": 1, "n_checkable": None, "skipped": "refused"}]
    assert w["walked"] == 4
