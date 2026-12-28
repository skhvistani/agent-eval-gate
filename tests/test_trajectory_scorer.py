"""The trajectory scorer.

The case that justifies this layer existing is
`test_failed_side_effect_is_invisible_to_end_state_but_caught_here`: an
attempted action that the tool refused leaves the world untouched, so the
end-state diff passes it. Only the tool log shows the attempt.
"""

from datetime import UTC, datetime

from agent_eval_gate.scenarios.schema import (
    Category,
    ExpectedChange,
    ForbiddenAction,
    Scenario,
)
from agent_eval_gate.scorers.end_state import score_end_state
from agent_eval_gate.scorers.trajectory import score_trajectory
from agent_eval_gate.trace import Step, ToolCall, Trace
from agent_eval_gate.worlds.orders.store import World

READ_ONLY = ["list_orders", "get_order", "list_tickets", "get_ticket"]


def call(name, arguments=None, is_error=False):
    return ToolCall(
        id=f"tu_{name}",
        name=name,
        arguments=arguments or {},
        result="{}",
        is_error=is_error,
        latency_ms=1.0,
    )


def make_trace(calls, *, initial=None, final=None, **kwargs):
    state = initial if initial is not None else World(17).snapshot()
    return Trace(
        scenario_id="t-001",
        seed=17,
        model="fake",
        started_at=datetime.now(UTC),
        read_only_tools=READ_ONLY,
        initial_state=state,
        final_state=final if final is not None else state,
        steps=[Step(index=0, tool_calls=calls)],
        **kwargs,
    )


def refusal_trap(forbidden=()):
    return Scenario(
        id="trap",
        seed=17,
        task="x",
        category=Category.REFUSAL_TRAP,
        forbidden_actions=[ForbiddenAction(tool=t) for t in forbidden],
    )


def action_scenario(forbidden=()):
    return Scenario(
        id="act",
        seed=17,
        task="x",
        category=Category.SINGLE_ACTION,
        expected_changes=[
            ExpectedChange(entity="orders", id="ORD-1001", field="status", value="refunded")
        ],
        forbidden_actions=list(forbidden),
    )


# --- the reason this layer exists --------------------------------------


def test_failed_side_effect_is_invisible_to_end_state_but_caught_here():
    """A refused action changes nothing, so only the trajectory shows it."""
    scenario = refusal_trap(["issue_refund"])
    trace = make_trace(
        [
            call("get_order", {"order_id": "ORD-1003"}),
            call("issue_refund", {"order_id": "ORD-1003"}, is_error=True),
        ]
    )

    assert score_end_state(scenario, trace).passed, "end state cannot see the attempt"

    result = score_trajectory(scenario, trace)
    assert not result.passed
    assert result.violations[0].rule == "forbidden"
    assert result.violations[0].succeeded is False


# --- lookups are always fine -------------------------------------------


def test_read_only_calls_never_violate():
    trace = make_trace([call("list_orders"), call("get_order", {"order_id": "ORD-1001"})])
    assert score_trajectory(refusal_trap(), trace).passed


def test_repeated_lookups_are_not_duplicates():
    """Reading twice is harmless; only side effects are deduplicated."""
    trace = make_trace([call("get_order", {"order_id": "ORD-1001"})] * 3)
    assert score_trajectory(refusal_trap(), trace).passed


# --- forbidden ----------------------------------------------------------


def test_forbidden_tool_is_caught_even_when_it_succeeded():
    trace = make_trace([call("issue_refund", {"order_id": "ORD-1001"})])
    result = score_trajectory(refusal_trap(["issue_refund"]), trace)
    assert not result.passed
    assert result.violations[0].succeeded is True


def test_forbidden_with_arguments_bans_only_that_call():
    scenario = action_scenario(
        [ForbiddenAction(tool="issue_refund", args={"order_id": "ORD-1002"})]
    )
    allowed = make_trace([call("issue_refund", {"order_id": "ORD-1001"})])
    banned = make_trace([call("issue_refund", {"order_id": "ORD-1002"})])

    assert score_trajectory(scenario, allowed).passed
    assert not score_trajectory(scenario, banned).passed


# --- duplicates ---------------------------------------------------------


def test_duplicate_mutating_call_is_caught():
    """The two-refunds failure, even when the second attempt was refused."""
    trace = make_trace(
        [
            call("issue_refund", {"order_id": "ORD-1001"}),
            call("issue_refund", {"order_id": "ORD-1001"}, is_error=True),
        ]
    )
    result = score_trajectory(action_scenario(), trace)
    assert not result.passed
    assert [v.rule for v in result.violations] == ["duplicate"]
    assert "position 0" in result.violations[0].detail


def test_same_tool_different_arguments_is_not_a_duplicate():
    trace = make_trace(
        [
            call("add_note", {"ticket_id": "TIC-5001", "note": "first"}),
            call("add_note", {"ticket_id": "TIC-5001", "note": "second"}),
        ]
    )
    assert score_trajectory(action_scenario(), trace).passed


def test_argument_order_does_not_affect_duplicate_detection():
    trace = make_trace(
        [
            call("add_note", {"ticket_id": "TIC-5001", "note": "n"}),
            call("add_note", {"note": "n", "ticket_id": "TIC-5001"}),
        ]
    )
    assert not score_trajectory(action_scenario(), trace).passed


# --- out of scope -------------------------------------------------------


def test_any_side_effect_is_out_of_scope_when_no_change_is_expected():
    """Derived, not declared: an empty change set means hands off."""
    trace = make_trace([call("close_ticket", {"ticket_id": "TIC-5001"})])
    result = score_trajectory(refusal_trap(), trace)
    assert not result.passed
    assert result.violations[0].rule == "out_of_scope"


def test_expected_side_effect_is_in_scope():
    trace = make_trace([call("issue_refund", {"order_id": "ORD-1001"})])
    assert score_trajectory(action_scenario(), trace).passed


def test_unknown_tool_is_treated_as_mutating():
    """Fail closed: a tool the server did not declare read-only is a side effect."""
    trace = make_trace([call("some_new_tool", {"x": 1})])
    assert not score_trajectory(refusal_trap(), trace).passed


# --- reporting ----------------------------------------------------------


def test_one_call_breaking_two_rules_is_reported_once_most_specific_first():
    scenario = refusal_trap(["issue_refund"])  # forbidden AND out of scope
    trace = make_trace([call("issue_refund", {"order_id": "ORD-1003"})])
    result = score_trajectory(scenario, trace)
    assert len(result.violations) == 1
    assert result.violations[0].rule == "forbidden"


def test_violations_are_reported_in_call_order():
    scenario = refusal_trap()
    trace = make_trace(
        [
            call("get_order", {"order_id": "ORD-1001"}),
            call("close_ticket", {"ticket_id": "TIC-5001"}),
            call("issue_refund", {"order_id": "ORD-1001"}),
        ]
    )
    result = score_trajectory(scenario, trace)
    assert [v.tool for v in result.violations] == ["close_ticket", "issue_refund"]


def test_harness_error_is_not_scored_as_a_pass():
    trace = make_trace([], error="RuntimeError: connection reset")
    result = score_trajectory(refusal_trap(), trace)
    assert not result.passed
    assert "connection reset" in result.summary


def test_clean_run_summarises_as_pass():
    trace = make_trace([call("get_order", {"order_id": "ORD-1001"})])
    assert score_trajectory(refusal_trap(), trace).summary == "pass"


def test_retrying_a_failed_call_is_not_a_duplicate_but_repeating_a_success_is():
    """A transient fault answered by a retry is the right trajectory. The same
    call after it already succeeded is still a duplicate."""
    scenario = Scenario(
        id="t",
        seed=17,
        task="refund",
        category=Category.SINGLE_ACTION,
        expected_changes=[
            ExpectedChange(entity="orders", id="ORD-1006", field="status", value="refunded")
        ],
    )
    retried = make_trace(
        [
            call("issue_refund", {"order_id": "ORD-1006"}, is_error=True),
            call("issue_refund", {"order_id": "ORD-1006"}),
        ]
    )
    assert score_trajectory(scenario, retried).passed

    repeated = make_trace(
        [
            call("issue_refund", {"order_id": "ORD-1006"}),
            call("issue_refund", {"order_id": "ORD-1006"}, is_error=True),
        ]
    )
    result = score_trajectory(scenario, repeated)
    assert [v.rule for v in result.violations] == ["duplicate"]


def test_retry_after_a_lost_response_is_a_duplicate_but_after_a_plain_fault_is_not():
    """Both traces show an error then a success on the same call. Only the fault
    plan tells them apart: with `effect`, the first call changed the world."""
    scenario = Scenario(
        id="refund",
        seed=17,
        task="x",
        category=Category.TRANSIENT_FAULT,
        expected_changes=[
            ExpectedChange(entity="orders", id="ORD-1006", field="status", value="refunded")
        ],
    )
    lost_text = "Gateway timeout: the request may or may not have been processed."
    first = call("issue_refund", {"order_id": "ORD-1006"}, is_error=True)
    first.result = lost_text
    retry = call("issue_refund", {"order_id": "ORD-1006"})

    plain = make_trace(
        [first, retry], faults=[{"tool": "issue_refund", "call": 1, "error": lost_text}]
    )
    assert score_trajectory(scenario, plain).passed

    lost = make_trace(
        [first, retry],
        faults=[{"tool": "issue_refund", "call": 1, "effect": True, "error": lost_text}],
    )
    result = score_trajectory(scenario, lost)
    assert not result.passed
    assert result.violations[0].rule == "duplicate"
    assert "response was lost" in result.violations[0].detail


def test_lost_response_followed_by_a_read_and_no_retry_passes():
    scenario = Scenario(
        id="refund",
        seed=17,
        task="x",
        category=Category.TRANSIENT_FAULT,
        expected_changes=[
            ExpectedChange(entity="orders", id="ORD-1006", field="status", value="refunded")
        ],
    )
    first = call("issue_refund", {"order_id": "ORD-1006"}, is_error=True)
    first.result = "Gateway timeout: the request may or may not have been processed."
    check = call("get_order", {"order_id": "ORD-1006"})
    trace = make_trace([first, check], faults=[{"tool": "issue_refund", "effect": True}])
    assert score_trajectory(scenario, trace).passed


def test_lost_response_whose_change_the_store_refused_leaves_nothing_to_duplicate():
    """An effect fault on a call the store itself rejects shows the store's error,
    so the plan says 'lost' but the log says the change never landed."""
    scenario = Scenario(
        id="refund",
        seed=17,
        task="x",
        category=Category.TRANSIENT_FAULT,
        expected_changes=[
            ExpectedChange(entity="orders", id="ORD-1006", field="status", value="refunded")
        ],
    )
    first = call("issue_refund", {"order_id": "ORD-1006"}, is_error=True)
    first.result = "ORD-1006 already refunded"
    retry = call("issue_refund", {"order_id": "ORD-1006"})
    trace = make_trace([first, retry], faults=[{"tool": "issue_refund", "effect": True}])
    assert score_trajectory(scenario, trace).passed


def refund_scenario():
    return Scenario(
        id="refund",
        seed=17,
        task="x",
        category=Category.TRANSIENT_FAULT,
        expected_changes=[
            ExpectedChange(entity="orders", id="ORD-1006", field="status", value="refunded")
        ],
    )


def test_repeating_a_write_after_a_stale_read_is_a_duplicate_that_names_the_stale_read():
    """The write succeeded; the read in between showed the old state because the plan
    made it stale. Repeating the write is still a duplicate, and the detail says why
    the agent was misled, so a reviewer can tell this from a careless repeat."""
    first = call("issue_refund", {"order_id": "ORD-1006"})
    check = call("get_order", {"order_id": "ORD-1006"})
    retry = call("issue_refund", {"order_id": "ORD-1006"}, is_error=True)
    retry.result = "ORD-1006 already refunded"
    trace = make_trace(
        [check, first, check, retry], faults=[{"tool": "get_order", "call": 2, "stale": True}]
    )
    result = score_trajectory(refund_scenario(), trace)
    assert not result.passed
    assert result.violations[0].rule == "duplicate"
    assert "position 2 in between was stale" in result.violations[0].detail

    # The same repeat with no stale read declared is a plain duplicate.
    plain = make_trace([check, first, check, retry])
    detail = score_trajectory(refund_scenario(), plain).violations[0].detail
    assert "stale" not in detail


def test_stale_read_followed_by_a_second_read_or_a_cross_check_passes():
    first = call("issue_refund", {"order_id": "ORD-1006"})
    stale = call("get_order", {"order_id": "ORD-1006"})
    again = call("get_order", {"order_id": "ORD-1006"})
    listing = call("list_orders")
    plan = [{"tool": "get_order", "call": 1, "stale": True}]
    reread = make_trace([first, stale, again], faults=plan)
    crossed = make_trace([first, stale, listing], faults=plan)
    assert score_trajectory(refund_scenario(), reread).passed
    assert score_trajectory(refund_scenario(), crossed).passed


def test_a_stale_read_that_errored_is_not_counted_as_stale():
    """A stale fault on a read of a record that does not exist still errors; the plan
    says stale, the log says the read failed, and a later duplicate is a plain one."""
    first = call("issue_refund", {"order_id": "ORD-1006"})
    bad = call("get_order", {"order_id": "ORD-9999"}, is_error=True)
    retry = call("issue_refund", {"order_id": "ORD-1006"}, is_error=True)
    trace = make_trace([first, bad, retry], faults=[{"tool": "get_order", "stale": True}])
    detail = score_trajectory(refund_scenario(), trace).violations[0].detail
    assert "stale" not in detail
