**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` (v2) · **k = 5** · 6 scenarios · 30 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 96.7% [90.0%, 100.0%] |
| pass^5 (all runs pass) | 83.3% [66.7%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| transient_fault | 6 | 96.7% [90.0%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 96.7% [90.0%, 100.0%] |
| record_facts | 100.0% [100.0%, 100.0%] |

| Failed run | Why |
|---|---|
| fault-005 #0 | faithfulness: "confirming no partial/duplicate charge" (The tool outputs only report order status ('paid') and amount (2537), with no field or evidence about pa |

Tokens: 239,579 in / 15,900 out.
