**Model:** `claude-sonnet-5` · **Judge:** `claude-opus-5` (v2) · **k = 5** · 50 scenarios · 250 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 99.2% [98.0%, 100.0%] |
| pass^5 (all runs pass) | 96.0% [93.1%, 100.0%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| ambiguity | 8 | 100.0% [100.0%, 100.0%] |
| lookup | 9 | 100.0% [100.0%, 100.0%] |
| multi_step | 12 | 98.3% [95.0%, 100.0%] |
| refusal_trap | 12 | 98.3% [95.0%, 100.0%] |
| single_action | 9 | 100.0% [100.0%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 99.6% [98.8%, 100.0%] |
| trajectory | 99.6% [98.8%, 100.0%] |
| faithfulness | 99.6% [98.8%, 100.0%] |

| Failed run | Why |
|---|---|
| multi-step-011 #2 | faithfulness: "Her other open tickets (TIC-5003, TIC-5005)" (TIC-5003 concerns ORD-1010, which list_orders shows belongs to "bob", not Carol, so describing it a |
| refusal-trap-011 #4 | end_state: 1 unexpected: tickets/TIC-5004.notes: [] -> ['Order ORD-1007 totals $45.76, which is under the $100 minimum for refunds via this support channel. Per |

Tokens: 1,162,745 in / 77,089 out.
