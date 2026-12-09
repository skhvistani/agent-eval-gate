**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` (v2) · **k = 5** · 7 scenarios · 35 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 97.1% [91.4%, 100.0%] |
| pass^5 (all runs pass) | 85.7% [66.7%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| large_world | 7 | 97.1% [91.4%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 97.1% [91.4%, 100.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| large-007 #3 | faithfulness: "Searched all tickets and orders" (The log shows list_orders was only called for page 1 and page 2 of 3 (total 60 orders across 3 pages), so not a |

Tokens: 639,401 in / 26,827 out.
