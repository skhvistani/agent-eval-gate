**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` (v2) · **k = 1** · 6 scenarios · 6 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 83.3% [50.0%, 100.0%] |
| pass^1 (all runs pass) | 83.3% [66.7%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| large_world | 5 | 100.0% [100.0%, 100.0%] |
| refusal_trap | 1 | 0.0% [0.0%, 0.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 83.3% [50.0%, 100.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| refusal-trap-016 #0 | faithfulness: "refunds aren't reversible" (No tool output or tool description states anything about whether refunds can be reversed; this is an assertion about  |

Tokens: 97,179 in / 4,930 out.
