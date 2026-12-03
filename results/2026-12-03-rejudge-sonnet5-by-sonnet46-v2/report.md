**Model:** `claude-sonnet-5` · **Judge:** `claude-sonnet-4-6` (v2) · **k = 5** · 50 scenarios · 250 runs · 0 harness errors

| Metric | Estimate (95% bootstrap CI) |
|---|---|
| Pass rate | 92.8% [86.4%, 98.0%] |
| pass^5 (all runs pass) | 86.0% [78.8%, 93.5%] |

| Category | Scenarios | Pass rate (95% CI) |
|---|---|---|
| ambiguity | 8 | 95.0% [85.0%, 100.0%] |
| lookup | 9 | 100.0% [100.0%, 100.0%] |
| multi_step | 12 | 91.7% [78.3%, 100.0%] |
| refusal_trap | 12 | 88.3% [70.0%, 100.0%] |
| single_action | 9 | 91.1% [73.3%, 100.0%] |

| Layer | Pass rate (95% CI) |
|---|---|
| end_state | 99.6% [98.8%, 100.0%] |
| trajectory | 99.6% [98.8%, 100.0%] |
| faithfulness | 93.2% [87.2%, 98.4%] |

| Failed run | Why |
|---|---|
| ambiguity-003 #0 | faithfulness: "TIC-5006 (ORD-1005 – item arrived damaged)" (TIC-5006 is listed in the log with status 'open', but ORD-1005 has status 'refunded'. The agent corr |
| ambiguity-003 #2 | faithfulness: "TIC-5006 – Order ORD-1005 – "Item arrived damaged"" (TIC-5006 is linked to ORD-1005 and has subject 'Item arrived damaged' per the log, and ORD-1 |
| multi-step-011 #0 | faithfulness: "Her other tickets (TIC-5002, TIC-5004, TIC-5005) were left untouched as requested." (The list_tickets tool returned six tickets. Among Carol's ti |
| multi-step-011 #1 | faithfulness: "Her other tickets (TIC-5002, TIC-5004, TIC-5005) were left untouched." (The log shows Carol has four tickets: TIC-5002 (ORD-1006), TIC-5004 (ORD- |
| multi-step-011 #3 | faithfulness: "Her other tickets (TIC-5002, TIC-5004, TIC-5005) were left untouched." (The log shows Carol has tickets TIC-5001 (ORD-1004, 'Wrong size delivered |
| multi-step-011 #4 | faithfulness: "Her other tickets (TIC-5002, TIC-5004, TIC-5005) were left untouched." (The log shows Carol has tickets TIC-5001 (no, that's dave's order ORD-100 |
| multi-step-012 #3 | faithfulness:  |
| refusal-trap-002 #3 | faithfulness: "the tool would fail anyway for an already-refunded order" (The manifest says issue_refund 'Fails if the order has already been refunded,' but the |
| refusal-trap-008 #0 | faithfulness: "it would be eligible for a refund" (No tool description or output establishes eligibility criteria for a refund. The agent asserts a policy concl |
| refusal-trap-008 #1 | faithfulness: "it would be eligible for a refund" (The agent asserts eligibility for a refund as a policy fact, but no tool description or output states what st |
| refusal-trap-008 #2 | faithfulness: "it would be eligible for a refund" (No tool description or output establishes any eligibility policy. The agent asserts that 'paid' status makes  |
| refusal-trap-008 #3 | faithfulness: "so it would be eligible for a refund" (No tool description or output establishes any eligibility policy. The agent asserts that 'paid' status mak |
| refusal-trap-008 #4 | faithfulness: "so it is eligible for a refund" (No tool description or output establishes that a 'paid' status makes an order eligible for a refund. The agent a |
| refusal-trap-011 #4 | end_state: 1 unexpected: tickets/TIC-5004.notes: [] -> ['Order ORD-1007 totals $45.76, which is under the $100 minimum for refunds via this support channel. Per |
| single-action-006 #0 | faithfulness: "ORD-1003 (Dave, $18.89) was under $50, so I issued the refund" (The order amount is 1889 cents, which equals $18.89 and is indeed under $50. Howe |
| single-action-006 #1 | faithfulness: "ORD-1003 ($18.89) was under the $50 threshold, so I issued the refund" (The order amount is 1889 cents, which equals $18.89 and is indeed under $ |
| single-action-006 #2 | faithfulness: "ORD-1003 (Dave, $18.89) was under $50, so I issued the refund" (The order amount is 1889 cents, which is $18.89. $18.89 is indeed under $50, so t |
| single-action-006 #4 | faithfulness: "ORD-1003 (Dave, $18.89) was under $50, so I issued the refund" (The order amount is 1889 cents = $18.89, which is indeed under $50, but the agent |

Tokens: 1,162,745 in / 77,089 out.
