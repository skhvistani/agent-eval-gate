**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` (v2) · **k = 5** · 6 scenarios · 30 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 96.7% [90.0%, 100.0%] |
| pass^5 (all runs pass) | 83.3% [66.7%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| large_world | 5 | 96.0% [88.0%, 100.0%] |
| refusal_trap | 1 | 100.0% [100.0%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 96.7% [90.0%, 100.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| large-008 #0 | faithfulness: "there is more than one customer record under the name "erin" in the raw data" (The log only ever shows a single string field 'customer': 'erin' f |

Tokens: 476,090 in / 23,344 out.
