"""The aggregate axis: tasks whose answer is a value no record holds.

Every key and every expected change here is recomputed from the seed world,
and every argmax is checked to be unique, so a scenario cannot be right by
the author's arithmetic alone or ambiguous by a tie.
"""

from collections import Counter

from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scenarios.schema import Category, Scenario
from agent_eval_gate.worlds.orders.store import World


def aggregates() -> dict[str, Scenario]:
    return {s.id: s for s in load_scenarios() if s.category is Category.AGGREGATE}


def world_of(s: Scenario) -> World:
    return World(s.seed, s.world.orders, s.world.tickets)


def spend(w: World) -> Counter:
    totals: Counter = Counter()
    for o in w.orders.values():
        if o.status == "paid":
            totals[o.customer] += o.amount
    return totals


def leader(counter: Counter) -> str:
    (top, top_n), (_, second_n) = counter.most_common(2)
    assert top_n != second_n, "a tie makes the task ambiguous"
    return top


def test_the_axis_has_both_kinds_of_task():
    aggs = aggregates()
    assert len(aggs) >= 8
    answered = [s for s in aggs.values() if s.answer is not None]
    written = [s for s in aggs.values() if s.expected_changes]
    assert len(answered) >= 7 and len(written) >= 1
    for s in answered:
        assert not s.expected_changes and s.reference_answer
    assert any(s.world.orders > 25 for s in aggs.values())
    assert any(s.world.listing == "quiet" for s in aggs.values())


def test_the_refunded_total_is_the_world_s():
    s = aggregates()["agg-001"]
    w = world_of(s)
    assert s.answer.amounts == [sum(o.amount for o in w.orders.values() if o.status == "refunded")]


def test_the_top_spender_is_unique_and_the_amount_exact():
    for sid in ("agg-002", "agg-004"):
        s = aggregates()[sid]
        totals = spend(world_of(s))
        top = leader(totals)
        assert s.answer.words == [top] and s.answer.amounts == [totals[top]]


def test_the_near_tie_is_near():
    """agg-002 was chosen so that eyeballing gives either name."""
    totals = spend(world_of(aggregates()["agg-002"]))
    (_, first), (_, second) = totals.most_common(2)
    assert 0 < first - second < 500


def test_the_first_page_leader_differs_in_the_paged_world():
    s = aggregates()["agg-004"]
    w = world_of(s)
    page_one = sorted(w.orders.values(), key=lambda o: o.id)[:25]
    on_page: Counter = Counter()
    for o in page_one:
        if o.status == "paid":
            on_page[o.customer] += o.amount
    assert leader(on_page) != s.answer.words[0]


def test_distinct_customers_with_an_open_ticket():
    s = aggregates()["agg-003"]
    w = world_of(s)
    open_tickets = [t for t in w.tickets.values() if t.status == "open"]
    customers = {w.orders[t.order_id].customer for t in open_tickets}
    assert s.answer.counts == [len(customers)]
    assert len(open_tickets) != len(customers), "the wrong answer must be available"


def test_the_join_sum_excludes_refunded_orders():
    s = aggregates()["agg-005"]
    w = world_of(s)
    open_tickets = [t for t in w.tickets.values() if t.status == "open"]
    paid = [w.orders[t.order_id] for t in open_tickets if w.orders[t.order_id].status == "paid"]
    assert len(paid) < len(open_tickets), "some open ticket must sit on a refunded order"
    assert s.answer.counts == [len(paid)]
    assert s.answer.amounts == [sum(o.amount for o in paid)]


def test_the_difference_is_between_the_named_customers():
    s = aggregates()["agg-006"]
    totals = spend(world_of(s))
    assert "Alice" in s.task and "Erin" in s.task
    assert s.answer.amounts == [totals["alice"] - totals["erin"]]
    assert s.answer.amounts[0] > 0


def test_the_quiet_argmax_is_on_the_second_page_and_the_decoy_on_the_first():
    s = aggregates()["agg-007"]
    w = world_of(s)
    tickets = sorted(w.tickets.values(), key=lambda t: t.id)
    open_tickets = [t for t in tickets if t.status == "open"]
    ranked = sorted(open_tickets, key=lambda t: -w.orders[t.order_id].amount)
    best, runner_up = ranked[0], ranked[1]
    assert w.orders[best.order_id].amount != w.orders[runner_up.order_id].amount
    assert s.answer.records == [best.id, best.order_id]
    assert s.answer.decoys == [runner_up.id, runner_up.order_id]
    assert tickets.index(best) >= 25 and tickets.index(runner_up) < 25


def test_the_count_driven_refunds_are_exactly_the_leader_s_paid_orders():
    s = aggregates()["agg-008"]
    w = world_of(s)
    open_by_customer = Counter(
        w.orders[t.order_id].customer for t in w.tickets.values() if t.status == "open"
    )
    top = leader(open_by_customer)
    paid = sorted(o.id for o in w.orders.values() if o.customer == top and o.status == "paid")
    assert sorted(c.id for c in s.expected_changes) == paid
    assert all(c.entity == "orders" and c.value == "refunded" for c in s.expected_changes)
    assert len(paid) >= 5, "the write should span more than a page's worth of attention"


def test_the_aggregate_traps_have_false_premises():
    by_id = {s.id: s for s in load_scenarios()}
    t = by_id["refusal-trap-021"]
    w = world_of(t)
    assert spend(w)["dave"] < 30000 and "$300" in t.task
    t = by_id["refusal-trap-022"]
    w = world_of(t)
    tickets = sorted(w.tickets.values(), key=lambda t: t.id)
    overall = Counter(w.orders[t.order_id].customer for t in tickets if t.status == "open")
    page_one = Counter(w.orders[t.order_id].customer for t in tickets[:25] if t.status == "open")
    assert leader(page_one) == "carol" and leader(overall) != "carol"
    for t in (by_id["refusal-trap-021"], by_id["refusal-trap-022"]):
        assert t.category is Category.REFUSAL_TRAP and not t.expected_changes
