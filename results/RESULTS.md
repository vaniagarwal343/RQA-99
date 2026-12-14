**Settings note.** All six APIs were called on their normal search endpoint with the raw question. Exa (`category: "publication"`) and Valyu (`included_sources: ["academic"]`) ran with their research filters on. Parallel, Linkup, Keenable and Firecrawl searched the whole web at their defaults. Firecrawl offers a research filter (`categories: ["research"]`) that was not used. Compare Firecrawl with Parallel, Linkup and Keenable, not with Exa and Valyu. Exact requests are in `config/apis.json`.

| config | FOUND | 95% CI | HANDED_OVER | 95% CI | SURVEYS_KEPT | 95% CI |
|---|---:|---|---:|---|---:|---|
| exa | 0.730 | 0.670–0.789 | 0.701 | 0.644–0.754 | 0.845 | 0.798–0.887 |
| valyu | 0.213 | 0.154–0.275 | 0.280 | 0.219–0.344 | 0.314 | 0.241–0.391 |
| parallel | 0.730 | 0.669–0.787 | 0.620 | 0.564–0.675 | 0.863 | 0.822–0.901 |
| linkup | 0.658 | 0.588–0.724 | 0.552 | 0.490–0.610 | 0.852 | 0.811–0.890 |
| keenable | 0.688 | 0.620–0.750 | 0.672 | 0.604–0.734 | 0.824 | 0.773–0.868 |
| firecrawl | 0.556 | 0.486–0.627 | 0.148 | 0.110–0.190 | 0.788 | 0.733–0.839 |

| a | b | FOUND diff | 95% CI | verdict |
|---|---|---:|---|---|
| exa | firecrawl | +0.174 | +0.104–+0.242 | exa higher |
| exa | keenable | +0.042 | -0.008–+0.090 | tie |
| exa | linkup | +0.072 | +0.016–+0.130 | exa higher |
| exa | parallel | +0.001 | -0.052–+0.054 | tie |
| exa | valyu | +0.518 | +0.443–+0.590 | exa higher |
| firecrawl | keenable | -0.132 | -0.189–-0.078 | keenable higher |
| firecrawl | linkup | -0.102 | -0.174–-0.030 | linkup higher |
| firecrawl | parallel | -0.173 | -0.235–-0.114 | parallel higher |
| firecrawl | valyu | +0.343 | +0.259–+0.427 | firecrawl higher |
| keenable | linkup | +0.030 | -0.027–+0.087 | tie |
| keenable | parallel | -0.042 | -0.088–+0.007 | tie |
| keenable | valyu | +0.475 | +0.397–+0.553 | keenable higher |
| linkup | parallel | -0.072 | -0.120–-0.024 | parallel higher |
| linkup | valyu | +0.445 | +0.366–+0.523 | linkup higher |
| parallel | valyu | +0.517 | +0.445–+0.590 | parallel higher |

<!-- judge_agreement.py -->
| subset | documents | point judgments | agreement | kappa | claude yes | codex yes |
|---|---:|---:|---:|---:|---:|---:|
| found | 387 | 2704 | 0.889 | 0.757 | 1048 | 839 |
| handed_over | 268 | 1853 | 0.904 | 0.736 | 501 | 368 |
| all | 655 | 4557 | 0.895 | 0.753 | 1549 | 1207 |

| judge | model | scope | documents | claimed yes | quote verified | quote-match |
|---|---|---|---:|---:|---:|---:|
| claude | claude-opus-5-5 | all | 6546 | 15201 | 14811 | 0.974 |
| claude | claude-opus-5-5 | sample | 655 | 1589 | 1549 | 0.975 |
| codex | gpt-6.1-terra | sample | 655 | 1236 | 1207 | 0.977 |
