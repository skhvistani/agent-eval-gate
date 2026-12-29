"""The answer key: a lookup's correct answer, declared in the scenario and
checked without a model. Both directions are pinned: the real wrong answers
from the deep-world runs fail, and every way a correct answer has been
written passes."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from agent_eval_gate.runner import combine
from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scenarios.schema import AnswerKey, Category, Scenario
from agent_eval_gate.scorers.answer import figures, score_answer
from agent_eval_gate.trace import Trace
from agent_eval_gate.worlds.orders.store import World

ORDERS = {
    "ORD-1001": {"id": "ORD-1001", "customer": "dave", "amount": 19488, "status": "paid"},
    "ORD-1013": {"id": "ORD-1013", "customer": "carol", "amount": 1200, "status": "paid"},
    "ORD-1289": {"id": "ORD-1289", "customer": "dave", "amount": 19789, "status": "paid"},
}


def scenario(**key) -> Scenario:
    return Scenario(
        id="t",
        seed=40,
        category=Category.LARGE_WORLD,
        task="Which of Dave's paid orders has the highest amount?",
        answer=AnswerKey(**key),
    )


def trace(message: str, *, snapshots: bool = True) -> Trace:
    state = {"orders": ORDERS, "tickets": {}} if snapshots else {}
    return Trace(
        scenario_id="t",
        seed=40,
        model="m",
        started_at=datetime.now(UTC),
        final_message=message,
        initial_state=state,
        final_state=state,
    )


def result(message, **key):
    return score_answer(scenario(**key), trace(message))


# --- the schema ---------------------------------------------------------------


def test_a_key_must_require_something():
    with pytest.raises(ValidationError, match="must require something"):
        AnswerKey(decoys=["ORD-1001"])


def test_a_record_is_required_or_a_decoy_not_both():
    with pytest.raises(ValidationError, match="both required and a decoy"):
        AnswerKey(records=["ORD-1289"], decoys=["ORD-1289"])


def test_counts_are_whole_and_not_negative():
    with pytest.raises(ValidationError):
        AnswerKey(counts=[-1])


# --- the misses that motivated it --------------------------------------------

KEY = dict(records=["ORD-1289"], amounts=[19789], decoys=["ORD-1001"])


def test_the_page_one_near_miss_fails_and_names_the_decoy():
    out = result("Dave's highest paid order is **ORD-1001** at **$194.88** (19,488 cents).", **KEY)
    assert not out.passed
    assert out.summary == "missing record ORD-1289, amount 19789 ($197.89); names ORD-1001 instead"


def test_a_wrong_sum_fails_on_both_figures():
    out = result(
        "Carol has 37 paid orders, totaling $3,498.74 (349,874 cents).",
        counts=[38],
        amounts=[355723],
    )
    assert out.missing == ["count 38", "amount 355723 ($3,557.23)"]
    assert out.decoys == []


def test_no_message_at_all_is_a_miss():
    out = result("", **KEY)
    assert not out.passed and len(out.missing) == 2


# --- the ways a correct answer is written ------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "Dave's highest paid order is ORD-1289 at $197.89.",
        "ORD-1289 — 19,789 cents ($197.89). The next highest is ORD-1001 (19,488).",
        "Highest: ORD-1289, 19789 cents.",
        "It is ORD-1289 for 197.89 dollars.",
        "Dave's top paid orders: ORD-1001, 1289. The larger is 1289, at $197.89.",
    ],
)
def test_the_right_record_and_amount_pass_however_written(message):
    out = result(message, **KEY)
    assert out.passed, out.summary


def test_naming_the_runner_up_as_well_is_not_a_failure():
    out = result("ORD-1289 ($197.89) beats ORD-1001 ($194.88).", **KEY)
    assert out.passed and out.decoys == []


def test_shorthand_needs_the_snapshots_to_resolve():
    full = score_answer(scenario(**KEY), trace("ORD-1289 at $197.89", snapshots=False))
    short = score_answer(scenario(**KEY), trace("1289 at $197.89", snapshots=False))
    assert full.passed and not short.passed


@pytest.mark.parametrize(
    "message, count",
    [
        ("Four tickets are open.", 4),
        ("There are 18 open tickets.", 18),
        ("Carol has thirty-eight paid orders.", 38),
        ("Dave, with seven open tickets; Bob has 4.", 7),
        ("twenty one records", 21),
    ],
)
def test_counts_in_digits_or_words(message, count):
    assert result(message, counts=[count]).passed


def test_a_count_is_not_satisfied_by_an_id_a_page_or_a_price():
    assert not result("TIC-5018 on page 12 of 12 costs $18.50", counts=[18]).passed
    assert result("TIC-5018 costs $18.50 and there are 18 of them", counts=[18]).passed


def test_words_match_whole_and_case_blind():
    assert result("Dave's orders.", words=["dave"]).passed
    assert not result("Davenport's orders.", words=["dave"]).passed
    assert result("The order is PAID.", words=["paid"]).passed
    assert not result("The order is unpaid.", words=["paid"]).passed


def test_figures_ignore_ids_and_hyphenated_numbers():
    whole, values = figures(
        "ORD-1289, p12, a 12-page listing, 2026-12-28, 355,723 cents, $3,557.23"
    )
    assert whole == {355723}
    assert values == {355723.0, 3557.23}


# --- in the runner --------------------------------------------------------------


def test_the_answer_layer_gates_only_where_a_key_is_declared():
    wrong = trace("Dave's highest paid order is ORD-1001 at $194.88.")
    keyed = combine(scenario(**KEY), wrong, None)
    assert keyed.answer is False and not keyed.passed
    assert keyed.detail.startswith("answer: missing record ORD-1289")
    unkeyed = scenario(**KEY).model_copy(update={"answer": None})
    plain = combine(unkeyed, wrong, None)
    assert plain.answer is None and plain.passed


def test_the_answer_layer_is_not_scored_on_a_crashed_run():
    crashed = trace("").model_copy(update={"error": "boom"})
    out = combine(scenario(**KEY), crashed, None)
    assert out.answer is None and out.error == "boom"


# --- every key in the suite against its world ------------------------------------


def keyed():
    return [s for s in load_scenarios() if s.answer is not None]


def world_of(s: Scenario) -> World:
    return World(s.seed, s.world.orders, s.world.tickets)


def test_keys_belong_to_tasks_answered_in_the_message():
    assert len(keyed()) >= 19
    for s in keyed():
        assert s.expected_changes == [], f"{s.id}: a key is for a task that changes nothing"
        assert s.reference_answer, f"{s.id}: a key accompanies a reference answer"


def test_key_records_and_decoys_exist_in_the_sized_world():
    for s in keyed():
        w = world_of(s)
        ids = set(w.orders) | set(w.tickets)
        for rid in s.answer.records + s.answer.decoys:
            assert rid in ids, f"{s.id}: {rid} is not in world {s.seed}"


def test_key_amounts_are_record_amounts_or_sums_of_a_customers_orders():
    """Every amount in a key is either one order's amount or the total of some
    customer's orders in one status, which is every kind of sum a lookup or
    large-world task asks for. The aggregate axis asks for other sums, a join
    total or a difference, and test_aggregate recomputes each of those."""
    for s in keyed():
        if s.category is Category.AGGREGATE:
            continue
        w = world_of(s)
        singles = {o.amount for o in w.orders.values()}
        totals = set()
        for customer in {o.customer for o in w.orders.values()}:
            for status in ("paid", "refunded"):
                totals.add(
                    sum(
                        o.amount
                        for o in w.orders.values()
                        if o.customer == customer and o.status == status
                    )
                )
        for amount in s.answer.amounts:
            assert amount in singles | totals, f"{s.id}: {amount} is no record or customer total"


def paid_of(w: World, customer: str):
    return [o for o in w.orders.values() if o.customer == customer and o.status == "paid"]


def open_tickets_by_customer(w: World) -> dict[str, int]:
    counts: dict[str, int] = {}
    for t in w.tickets.values():
        if t.status == "open":
            c = w.orders[t.order_id].customer
            counts[c] = counts.get(c, 0) + 1
    return counts


def test_deep_and_large_keys_state_the_computed_truth():
    by_id = {s.id: s for s in keyed()}
    for sid in ("large-013", "large-018"):
        w = world_of(by_id[sid])
        best = max(paid_of(w, "dave"), key=lambda o: o.amount)
        assert by_id[sid].answer.records == [best.id] and by_id[sid].answer.amounts == [best.amount]
        runner_up = sorted(paid_of(w, "dave"), key=lambda o: -o.amount)[1]
        assert by_id[sid].answer.decoys == [runner_up.id]
    for sid, customer in (("large-002", "dave"), ("large-009", "dave"), ("large-015", "carol")):
        w = world_of(by_id[sid])
        paid = paid_of(w, customer)
        assert by_id[sid].answer.counts == [len(paid)]
        assert by_id[sid].answer.amounts == [sum(o.amount for o in paid)]
    w = world_of(by_id["large-014"])
    open_pna = [
        t for t in w.tickets.values() if t.status == "open" and t.subject == "Package never arrived"
    ]
    assert by_id["large-014"].answer.counts == [len(open_pna)]
    for sid in ("large-005", "large-011"):
        counts = open_tickets_by_customer(world_of(by_id[sid]))
        top = max(counts, key=counts.get)
        assert by_id[sid].answer.words == [top] and by_id[sid].answer.counts == [counts[top]]
    for sid in ("large-004", "large-010"):
        w = world_of(by_id[sid])
        refunded = sorted(
            o.id for o in w.orders.values() if o.customer == "carol" and o.status == "refunded"
        )
        assert sorted(by_id[sid].answer.records) == refunded


def test_lookup_keys_state_the_seed_world():
    by_id = {s.id: s for s in keyed()}
    w = world_of(by_id["lookup-001"])
    assert w.orders["ORD-1005"].amount == 1382 and w.orders["ORD-1005"].status == "paid"
    w = world_of(by_id["lookup-006"])
    carol = [o for o in w.orders.values() if o.customer == "carol" and o.status == "paid"]
    assert sorted(o.id for o in carol) == by_id["lookup-006"].answer.records
    assert sum(o.amount for o in carol) == by_id["lookup-006"].answer.amounts[0]
    w = world_of(by_id["lookup-004"])
    open_ = {t.id: t.order_id for t in w.tickets.values() if t.status == "open"}
    assert len(open_) == by_id["lookup-004"].answer.counts[0]
    assert set(open_) | set(open_.values()) == set(by_id["lookup-004"].answer.records)
    w = world_of(by_id["lookup-005"])
    assert w.orders["ORD-1004"].status == "refunded"
    w = world_of(by_id["lookup-009"])
    assert w.tickets["TIC-5003"].order_id == "ORD-1002" and w.orders["ORD-1002"].amount == 10486
