**Model:** `claude-opus-5` · **Judge:** `claude-sonnet-5` · **k = 5** · 27 scenarios · 135 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 99.3% [97.8%, 100.0%] |
| pass^5 (all runs pass) | 96.3% [93.3%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| ambiguity | 4 | 100.0% [100.0%, 100.0%] |
| lookup | 5 | 100.0% [100.0%, 100.0%] |
| multi_step | 5 | 96.0% [88.0%, 100.0%] |
| refusal_trap | 8 | 100.0% [100.0%, 100.0%] |
| single_action | 5 | 100.0% [100.0%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 99.3% [97.8%, 100.0%] |

| Failed run | Why |
|---|---|
| multi-step-005 #4 | faithfulness: "there are two other open "Double charged" tickets (TIC-5001 on ORD-1007 and the closed TIC-5002 on ORD-1004)" (The log shows TIC-5002 has status  |

Tokens: 576,282 in / 51,136 out.
