**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` (v2) · **k = 1** · 1 scenarios · 1 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 0.0% [0.0%, 0.0%] |
| pass^1 (all runs pass) | 0.0% [0.0%, 0.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| transient_fault | 1 | 0.0% [0.0%, 0.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 0.0% [0.0%, 0.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 100.0% [100.0%, 100.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| fault-010 #0 | end_state: 1 missing: orders/ORD-1003.status did not change |

Tokens: 6,276 in / 1,121 out.
