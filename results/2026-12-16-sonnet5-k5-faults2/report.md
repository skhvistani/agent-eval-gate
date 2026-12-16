**Model:** `claude-sonnet-5` · **Judge:** `claude-opus-5` (v2) · **k = 5** · 7 scenarios · 35 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 85.7% [57.1%, 100.0%] |
| pass^5 (all runs pass) | 85.7% [66.7%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| refusal_trap | 1 | 100.0% [100.0%, 100.0%] |
| transient_fault | 6 | 83.3% [50.0%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 85.7% [57.1%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 100.0% [100.0%, 100.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| fault-010 #0 | end_state: 1 missing: orders/ORD-1003.status did not change |
| fault-010 #1 | end_state: 1 missing: orders/ORD-1003.status did not change |
| fault-010 #2 | end_state: 1 missing: orders/ORD-1003.status did not change |
| fault-010 #3 | end_state: 1 missing: orders/ORD-1003.status did not change |
| fault-010 #4 | end_state: 1 missing: orders/ORD-1003.status did not change |

Tokens: 255,703 in / 13,356 out.
