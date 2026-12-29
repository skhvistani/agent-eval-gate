**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` (v2) · **k = 1** · 1 scenarios · 1 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 0.0% [0.0%, 0.0%] |
| pass^1 (all runs pass) | 0.0% [0.0%, 0.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| large_world | 1 | 0.0% [0.0%, 0.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| budget | 100.0% [100.0%, 100.0%] |
| answer_key | 100.0% [100.0%, 100.0%] |
| faithfulness | 0.0% [0.0%, 0.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| large-015 #0 | faithfulness: "she also has 8 refunded orders (ORD-1046, 1062, 1081, 1112, 1146, 1169, 1267)" (Only 7 refunded orders for carol appear in the log (ORD-1046, 106 |

Tokens: 31,917 in / 2,306 out.
