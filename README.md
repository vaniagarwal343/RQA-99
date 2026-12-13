# RQA-100

A rerun of RQA-50 with 100 new ResearchQA questions (none of RQA-50's 58 main and pilot questions) and a sixth API, Firecrawl's search endpoint. The method is RQA-50's unless config/protocol.json (D31 on) or AMENDMENTS.md says otherwise.

TODO(user): what the study measures and why.

TODO(user): how to read the results.

TODO(user): disclosure statement (facts in config/disclosure.json).

## Files

- config/: seed, dataset pin, RQA-50 exclusions, question draw and rubric tags, API request templates, blocklist, judges, protocol decisions, disclosure facts
- prompts/: tagging, survey and support judge prompts
- rqa100/: clients, processing, fetcher, judges, scoring
- scripts/: check_clients, draw_questions, run_search, process_run, judge_run, score_run, judge_agreement, pilot_report, stop1_report
- results/: outputs of the main run
- data/runs/main/: raw search responses of the main run (one file per question and API) and run_meta.json
- AMENDMENTS.md: changes after the freeze
