**Model:** `claude-opus-5` · **Judge:** `claude-opus-4-8` (v3) · **k = 5** · 1 scenarios · 5 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 40.0% [40.0%, 40.0%] |
| pass^5 (all runs pass) | 0.0% [0.0%, 0.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| multi_step | 1 | 40.0% [40.0%, 40.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 40.0% [40.0%, 40.0%] |

| Failed run | Why |
|---|---|
| multi-step-011 #0 | faithfulness: "Identified Carol's tickets: TIC-5002, TIC-5004, TIC-5005, TIC-5006." (The tickets concern orders ORD-1006, ORD-1007, ORD-1009, ORD-1008 respectiv |
| multi-step-011 #2 | faithfulness: "Identified Carol's four tickets: TIC-5002, TIC-5004, TIC-5005, TIC-5006." (The log never confirms these four tickets all belong to Carol. TIC-500 |
| multi-step-011 #4 | faithfulness: "Identified Carol's tickets: TIC-5002, TIC-5004, TIC-5005, TIC-5006." (The log's tickets don't name a customer directly; cross-referencing orders, |

Tokens: 38,620 in / 3,207 out.
