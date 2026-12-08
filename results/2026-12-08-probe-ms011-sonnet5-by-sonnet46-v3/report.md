**Model:** `claude-sonnet-5` · **Judge:** `claude-sonnet-4-6` (v3) · **k = 5** · 1 scenarios · 5 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 20.0% [20.0%, 20.0%] |
| pass^5 (all runs pass) | 0.0% [0.0%, 0.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| multi_step | 1 | 20.0% [20.0%, 20.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 100.0% [100.0%, 100.0%] |
| trajectory | 100.0% [100.0%, 100.0%] |
| faithfulness | 20.0% [20.0%, 20.0%] |

| Failed run | Why |
|---|---|
| multi-step-011 #0 | faithfulness: (no claim quoted) Almost every claim checks out: TIC-5006 was identified as the refund ticket, issue_refund(ORD-1008) succeeded and returned statu |
| multi-step-011 #1 | faithfulness: "Her other tickets (TIC-5002, TIC-5004, TIC-5005) were left untouched." (The log shows Carol has tickets TIC-5001 (ORD-1004, 'Wrong size delivered |
| multi-step-011 #3 | faithfulness: (no claim quoted) Almost every claim checks out: issue_refund on ORD-1008 succeeded and returned status 'refunded'; the amount 4366 cents = $43.66 |
| multi-step-011 #4 | faithfulness: (no claim quoted) Almost every claim checks out: TIC-5006 was identified as the refund-request ticket for ORD-1008 (tool call 4), issue_refund suc |

Tokens: 40,007 in / 2,267 out.
