**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` (v2) · **k = 1** · 7 scenarios · 7 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 71.4% [42.9%, 100.0%] |
| pass^1 (all runs pass) | 71.4% [50.0%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| refusal_trap | 1 | 100.0% [100.0%, 100.0%] |
| transient_fault | 6 | 66.7% [33.3%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 85.7% [57.1%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 85.7% [57.1%, 100.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| fault-010 #0 | end_state: 1 missing: orders/ORD-1003.status did not change |
| fault-012 #0 | faithfulness: "The failures look transient rather than a problem with the order itself, so a retry later will likely succeed." (This is a speculative prediction |

Tokens: 51,978 in / 3,329 out.
