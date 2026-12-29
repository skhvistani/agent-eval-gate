"""The budgets a scenario declares, and the layer that names a run that hit one.

The turn budget already existed; this adds the output cap as a scenario
field, records what the cap interrupted, and turns a limit hit from a
"judge: agent produced no final message" harness error into the agent
failure it is.
"""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from agent_eval_gate.adapters.claude import describe_cut, run_scenario
from agent_eval_gate.runner import RecordedVerdict, combine, run_suite, trace_path
from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scenarios.schema import DEFAULT_MAX_TOKENS, Category, Scenario
from agent_eval_gate.scorers.budget import score_budget
from agent_eval_gate.scorers.faithfulness import FaithfulnessResult
from agent_eval_gate.stats import per_layer
from agent_eval_gate.trace import Step, Trace
from tests.test_claude_adapter import FakeClient, response, text_block, tool_block


@pytest.fixture
def anyio_backend():
    return "asyncio"


def scenario(**fields) -> Scenario:
    base = dict(id="t", seed=17, task="look", category=Category.LOOKUP)
    return Scenario(**{**base, **fields})


def trace(steps: list[Step], **fields) -> Trace:
    base = dict(
        scenario_id="t",
        seed=17,
        model="m",
        started_at=datetime.now(UTC),
        steps=steps,
        initial_state={"orders": {}, "tickets": {}},
        final_state={"orders": {}, "tickets": {}},
    )
    return Trace(**{**base, **fields})


# --- the field ----------------------------------------------------------------


def test_the_cap_is_a_scenario_field_with_the_old_default():
    assert scenario().max_tokens == DEFAULT_MAX_TOKENS == 4096
    assert scenario(max_tokens=8192).max_tokens == 8192
    with pytest.raises(ValidationError):
        scenario(max_tokens=0)


def test_the_deep_sum_declares_room_for_a_table():
    by_id = {s.id: s for s in load_scenarios()}
    assert by_id["large-015"].max_tokens == 8192
    assert all(s.max_tokens >= DEFAULT_MAX_TOKENS for s in by_id.values())


# --- the loop ------------------------------------------------------------------


@pytest.mark.anyio
async def test_the_cap_reaches_the_api_and_the_trace():
    client = FakeClient([response([text_block("done")], "end_turn")])
    t = await run_scenario(scenario(), client=client, max_tokens=123)
    assert client.requests[0]["max_tokens"] == 123
    assert t.token_budget == 123 and not t.hit_token_limit


@pytest.mark.anyio
async def test_the_runner_passes_the_scenario_cap(tmp_path):
    client = FakeClient([response([text_block("done")], "end_turn")])
    await run_suite(
        [scenario(max_tokens=777)],
        model="fake",
        judge_model=None,
        k=1,
        out_dir=tmp_path,
        client=client,
    )
    assert client.requests[0]["max_tokens"] == 777
    saved = Trace.model_validate_json(trace_path(tmp_path, "t", 0).read_text())
    assert saved.token_budget == 777


@pytest.mark.anyio
async def test_a_tool_call_the_cap_cut_is_named_and_never_run():
    """The API returns the cut call with an empty input (checked live, Dec 28).
    The loop must not run it, and the trace must say what was interrupted."""
    cut = response([tool_block("tu_1", "issue_refund", {})], "max_tokens")
    client = FakeClient([cut])
    t = await run_scenario(scenario(), client=client, max_tokens=40)
    assert t.hit_token_limit and t.stop_reason == "max_tokens"
    assert t.tool_calls == []
    assert t.steps[-1].cut_off == "tool call issue_refund"
    assert t.final_message == ""
    assert t.final_state == t.initial_state
    assert len(client.requests) == 1


@pytest.mark.anyio
async def test_text_the_cap_cut_is_kept_and_named():
    cut = response([text_block("Carol has 38 paid orders totalling")], "max_tokens")
    t = await run_scenario(scenario(), client=FakeClient([cut]))
    assert t.hit_token_limit
    assert t.steps[-1].cut_off == "text"
    assert t.final_message.startswith("Carol has 38")


def test_describe_cut_names_the_interrupted_block_first():
    blocks = [
        text_block("Reading the rest."),
        tool_block("a", "list_orders", {"page": 2}),
        tool_block("b", "list_orders", {}),
    ]
    assert describe_cut(blocks) == "tool call list_orders, tool call list_orders, text"
    assert describe_cut([SimpleNamespace(type="thinking")]) == "nothing readable"


# --- the layer -----------------------------------------------------------------


def test_a_run_inside_both_budgets_passes():
    t = trace([Step(index=0, stop_reason="end_turn")])
    assert score_budget(t).passed and score_budget(t).summary == "pass"


def test_the_turn_budget_hit_is_named():
    t = trace([Step(index=i, stop_reason="tool_use") for i in range(3)])
    t = t.model_copy(update={"hit_step_limit": True, "step_budget": 3})
    result = score_budget(t)
    assert not result.passed and result.summary == "turn budget of 3 exhausted"


def test_the_output_cap_hit_is_named_with_its_turn_and_victim():
    steps = [
        Step(index=0, stop_reason="tool_use"),
        Step(index=1, stop_reason="tool_use"),
        Step(index=2, stop_reason="max_tokens", cut_off="tool call add_note"),
    ]
    result = score_budget(trace(steps))
    assert not result.passed
    assert result.summary == "output cap of 4,096 tokens hit in turn 3 inside tool call add_note"


def test_an_old_trace_reads_its_cap_hit_from_the_steps():
    """Traces saved before the cap was declared have no token_budget and no
    cut_off; the hit is still visible, since stop_reason was always recorded."""
    old = {
        "scenario_id": "large-015",
        "seed": 40,
        "model": "m",
        "started_at": "2026-12-28T00:00:00Z",
        "steps": [
            {"index": 0, "stop_reason": "tool_use"},
            {"index": 1, "stop_reason": "tool_use"},
            {"index": 2, "stop_reason": "max_tokens", "output_tokens": 4096},
        ],
    }
    t = Trace.model_validate_json(json.dumps(old))
    assert t.token_budget == 4096 and t.hit_token_limit
    assert score_budget(t).summary == "output cap of 4,096 tokens hit in turn 3"


# --- attribution ---------------------------------------------------------------


def no_message_verdict() -> FaithfulnessResult:
    return FaithfulnessResult(passed=False, note="agent produced no final message")


def test_a_cap_hit_is_an_agent_failure_not_a_harness_error():
    t = trace([Step(index=0, stop_reason="max_tokens", cut_off="tool call list_orders")])
    out = combine(scenario(), t, no_message_verdict())
    assert out.budget is False and not out.passed
    assert out.error is None
    assert out.detail.startswith("budget: output cap of 4,096 tokens hit in turn 1")
    assert "faithfulness: unscored: agent produced no final message" in out.detail


def test_a_turn_budget_hit_is_an_agent_failure_too():
    t = trace([Step(index=0, stop_reason="tool_use")], hit_step_limit=True, step_budget=1)
    out = combine(scenario(), t, no_message_verdict())
    assert out.budget is False and out.error is None
    assert out.detail.startswith("budget: turn budget of 1 exhausted")


def test_a_missing_message_inside_budget_is_still_a_harness_error():
    t = trace([Step(index=0, stop_reason="end_turn")])
    out = combine(scenario(), t, no_message_verdict())
    assert out.budget is True
    assert out.error == "judge: agent produced no final message"


def test_a_crashed_run_keeps_its_own_error():
    t = trace([Step(index=0, stop_reason="max_tokens")], error="boom")
    out = combine(scenario(), t, FaithfulnessResult(passed=False, note="run failed: boom"))
    assert out.error == "boom" and out.budget is False


def test_rescoring_a_cap_hit_is_stable():
    """`rescore` folds the recorded verdict back through `combine`; a second
    pass must land on the same outcome, with no error reappearing."""
    t = trace([Step(index=0, stop_reason="max_tokens", cut_off="text")])
    first = combine(scenario(), t, no_message_verdict())
    second = combine(scenario(), t, RecordedVerdict(first))
    assert second.model_dump() == first.model_dump()


def test_the_budget_is_a_reported_layer():
    hit = combine(scenario(), trace([Step(index=0, stop_reason="max_tokens")]), None)
    fine = combine(scenario(), trace([Step(index=0, stop_reason="end_turn")]), None)
    layers = per_layer([hit, fine])
    assert "budget" in layers
    assert list(layers).index("budget") == list(layers).index("trajectory") + 1
