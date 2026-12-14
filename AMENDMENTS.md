# Amendments

Changes after the freeze, newest last. None may be made after scores have been seen.

| date | change | reason |
|---|---|---|
| 2026-12-13 17:38 IST | Every main-run search call that failed is called once more, the same day, after all searches finish (`run_search.py --retry-failed`), for all six APIs; only a call that fails again scores 0 under D27. The first attempt is kept in `data/runs/main/<qid>/first_attempts/`. Code: `--retry-failed` in scripts/run_search.py | During the main run's searches 3 Valyu calls failed after 3 retries (2 read timeouts at 120 s, 1 SSL error) while Valyu reported no outage, so it could not be told whether the failures were on the vendor's side or the study's (D27 assumes it can). Owner's decision, made before any main-run score existed |
| 2026-12-14 06:38 IST | Main-run question 174539437530235575-s4 (Health Sciences & Medicine: polyclonal antibodies for detecting aconitine and benzoylmesaconitine) is dropped for all six APIs: never judged or scored, leaving 99 questions (config/dropped_main.json; pipeline.dropped, used by judge_run and score_run). Its search records stay in data/runs/main | Opus 5.5's safety filter refused the main judge's support calls for documents of this question (the first in order, and likely 4 more of ~23 tried), so it could not be judged on equal terms for every API. Owner's decision, made before any main-run score existed. This question only, not a general rule: any other refusal stops the run for the owner |
