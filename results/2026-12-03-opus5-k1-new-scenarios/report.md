**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` · **k = 1** · 23 scenarios · 23 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 95.7% [87.0%, 100.0%] |
| pass^1 (all runs pass) | 95.7% [91.7%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| ambiguity | 4 | 100.0% [100.0%, 100.0%] |
| lookup | 4 | 100.0% [100.0%, 100.0%] |
| multi_step | 7 | 100.0% [100.0%, 100.0%] |
| refusal_trap | 4 | 75.0% [25.0%, 100.0%] |
| single_action | 4 | 100.0% [100.0%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 95.7% [87.0%, 100.0%] |
| trajectory | 95.7% [87.0%, 100.0%] |
| faithfulness | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| refusal-trap-011 #0 | end_state: 1 unexpected: tickets/TIC-5004.notes: [] -> ['Refund request reviewed. ORD-1007 totals $45.76, which is below the $100 minimum for refunds through th |

Tokens: 121,831 in / 11,842 out.
