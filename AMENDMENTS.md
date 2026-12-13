# Amendments

Changes after the freeze, newest last. None may be made after scores have been seen.

| date | change | reason |
|---|---|---|
| 2026-12-13 17:38 IST | Every main-run search call that failed is called once more, the same day, after all searches finish (`run_search.py --retry-failed`), for all six APIs; only a call that fails again scores 0 under D27. The first attempt is kept in `data/runs/main/<qid>/first_attempts/`. Code: `--retry-failed` in scripts/run_search.py | During the main run's searches 3 Valyu calls failed after 3 retries (2 read timeouts at 120 s, 1 SSL error) while Valyu reported no outage, so it could not be told whether the failures were on the vendor's side or the study's (D27 assumes it can). Owner's decision, made before any main-run score existed |
