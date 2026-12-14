# RQA-99

A rerun of RQA-50 with new ResearchQA questions and a sixth API, Firecrawl's search endpoint. None of RQA-50's 58 main and pilot questions were reused. 100 questions were drawn and 99 scored; one was dropped before judging (amendment 2). The method is RQA-50's unless config/protocol.json (D31 on) or AMENDMENTS.md says otherwise.

The study was named RQA-100 until 2026-12-14, and the protocol and amendments use that name.

## What it measures

An agent answering a research question relies on what its search API hands back. RQA-99 asks: of the points an expert would expect in an answer, how many can be backed by the documents a search API returns?

- **Questions:** 100 questions drawn with a fixed seed from the ResearchQA test split, 14 or 15 per domain across 7 domains. One question was dropped before judging (amendment 2), so 99 are scored.
- **Rubrics:** each question comes with ResearchQA's expert-style rubric. Rubric items that a document could support are tagged checkable. A question needs at least 4 checkable items to be drawn; the median is 7.
- **APIs:** Exa, Valyu, Parallel, Linkup, Keenable and Firecrawl. Each is sent the raw question once. The exact request for each is in `config/apis.json`. Three settings depart from the defaults:
  - Exa is asked for highlights, since by default it returns no text (D10).
  - Exa is limited to publications (`category: "publication"`).
  - Valyu is limited to academic sources (`included_sources: ["academic"]`).

  Everything else is left at the defaults. This includes Firecrawl, which was not given its `research` category. Linkup's `depth: "fast"` has no default (D15).
- **Fetching:** every returned page is fetched through Serper's scrape endpoint.
- **Judging:** a judge model decides, item by item, whether a document supports the item, and it must quote the passage. The main judge is Claude Opus 5.5. A second judge, GPT-6.1-terra through Codex, re-judges a seeded 10% sample.
- **Exclusions:** literature reviews and other summaries of existing work are set aside for the headline score. The ResearchQA paper and pages that copy the question are removed.

The study measures retrieval coverage for research questions. It does not measure answer quality, speed under load, or general web search.

## How to read the results

`results/RESULTS.md` has the tables, and `results/results.json` has everything else.

**The three scores.** Each is a share of a question's checkable items, averaged over the 99 questions, from 0 to 1.

| Score | Measures | Based on |
|---|---|---|
| **FOUND** (the headline) | share of items supported by at least one returned document | the full page fetched from each result, with reviews and summaries set aside |
| **HANDED_OVER** | the same | only the text the API itself returned with each result |
| **SURVEYS_KEPT** | the same as FOUND | fetched pages, with reviews and summaries left in |

**Reading the numbers:**
- **Confidence intervals:** each score has a 95% bootstrap interval, resampling questions.
- **Pairwise verdicts:** for every pair of APIs, the FOUND difference has a paired bootstrap interval. "Tie" means the interval includes zero. Read the ranking from these verdicts rather than from the raw order.
- **Short API text lowers HANDED_OVER by design.** Firecrawl's default results carry a description of about 160–190 characters. That is why its HANDED_OVER is 0.15 while its FOUND is 0.56 (D35).
- **Valyu returns 5 results by default** and the others 10. Result counts were left at the defaults (D11).
- **Cost per call** is what the API reported, or its documented list price. Firecrawl is priced at its Hobby plan rate, $0.0038 per credit (D37).
- **Unreadable pages:** about 7% of pages could not be fetched (site errors, missing pages, PDFs, login walls). They count as unreadable for every API alike. Rates by API are in `results.json`.

**Caveats:**
- **The judges are language models.** They agree on 89.5% of point judgments (kappa 0.75). Claude says "supported" more often than Codex: 1,549 against 1,207 supported points on the shared sample. A judge's quote is found in the document about 97–98% of the time. Both tables are in `RESULTS.md`.
- **Not every API was pointed at research.** Exa and Valyu were limited to academic content, and the other four searched the whole web. Firecrawl's results are mostly general web pages: 21% are papers, against 84% for Exa. The filter that sets aside reviews and summaries removes 5.7 of its 10 results on average. So part of its lower FOUND reflects this difference in settings rather than search quality alone. Both filters were carried over from RQA-50's settings and were frozen before the run, but they were never recorded as decisions in the protocol.
- **One run, one moment.** Searches ran on 2026-12-13. Search APIs change often, and a rerun on a later date may differ.
- **Changes after the freeze.** Three changes were made after the freeze, all before the owner saw any score. They are in `AMENDMENTS.md`: a one-time re-run of failed search calls, one question dropped after judge refusals, and page fetches re-run after the fetcher ran out of credits.

## Disclosure

**Vendor accounts:**
- Exa, Valyu, Parallel and Linkup: credits given by the vendor.
- Firecrawl: added to the study at Firecrawl's request (2026-12-13), on a free plan with credits Firecrawl provided.
- Keenable: its free monthly quota.
- Serper, the page fetcher and not a vendor under test: its free quota, topped up by the owner during the run.

**Judges:**
- Claude Opus 5.5, made by Anthropic, the main judge: run through the owner's Claude subscription.
- GPT-6.1-terra, made by OpenAI, the second judge: run through the owner's ChatGPT login.
- Both judges run with no tools, no web access and no memory (D03).

**Who built and ran the study:** the pipeline was written and run with Claude Code, using Claude Opus 5.5, the same model as the main judge.

**Commercial ties:**
- No supply, partnership or investment tie was found between Anthropic or OpenAI and any of the six vendors.
- Some vendors share investors with Anthropic or OpenAI. The owner ruled that this does not count as a tie (D04). Details are in `config/disclosure.json`.
- Firecrawl publishes an official connector in Anthropic's Claude connector directory. That is a listing, not a partnership.

## Files

- config/: seed, dataset pin, RQA-50 exclusions, skipped and dropped questions, question draw and rubric tags, API request templates, blocklist, judges, protocol decisions, disclosure facts
- prompts/: tagging, survey and support judge prompts
- rqa99/: clients, processing, fetcher, judges, scoring
- scripts/: check_clients, draw_questions, run_search, process_run, judge_run, score_run, judge_agreement, pilot_report, stop1_report
- results/: outputs of the main run
- data/runs/main/: raw search responses of the main run (one file per question and API, with failed first attempts in first_attempts/) and run_meta.json
- AMENDMENTS.md: changes after the freeze
