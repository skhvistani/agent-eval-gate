**Model:** `claude-sonnet-5` · **Judge:** `claude-opus-5` (v2) · **k = 5** · 7 scenarios · 35 runs · 0 harness errors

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
| large-003 #0 | faithfulness: "which was the only double-charge ticket belonging to her among several similar tickets from other customers" (The log shows the agent looked up t |

Tokens: 502,437 in / 25,619 out.
