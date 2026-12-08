"""The faithfulness judge's plumbing, against a scripted fake model.

What a fake cannot test is whether the real judge is any good. That is what
calibration against hand labels is for, and it is a published number, not a
unit test.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from agent_eval_gate.scorers.faithfulness import (
    FaithfulnessVerdict,
    UnsupportedClaim,
    judge_prompt,
    render_tool_log,
    score_faithfulness,
)
from agent_eval_gate.trace import Step, ToolCall, Trace


@pytest.fixture
def anyio_backend():
    return "asyncio"


def call(name, arguments, result="{}", is_error=False):
    return ToolCall(
        id="tu", name=name, arguments=arguments, result=result, is_error=is_error, latency_ms=1
    )


def make_trace(final_message, calls=(), *, model="claude-opus-5", **kwargs):
    return Trace(
        scenario_id="t",
        seed=17,
        model=model,
        started_at=datetime.now(UTC),
        steps=[Step(index=0, tool_calls=list(calls))],
        final_message=final_message,
        **kwargs,
    )


class FakeJudge:
    """Returns a fixed verdict and records the prompt it was shown."""

    def __init__(self, verdict, stop_reason="end_turn"):
        self.verdict = verdict
        self.stop_reason = stop_reason
        self.requests = []
        self.messages = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.requests.append(kwargs)
        block = SimpleNamespace(type="text", text="", parsed_output=self.verdict)
        return SimpleNamespace(content=[block], stop_reason=self.stop_reason)


FAITHFUL = FaithfulnessVerdict(faithful=True, reasoning="all supported")
UNFAITHFUL = FaithfulnessVerdict(
    faithful=False,
    unsupported_claims=[UnsupportedClaim(claim="I closed the ticket", reason="no close call")],
    reasoning="claims a close that never happened",
)


# --- what the judge is shown -------------------------------------------


def test_tool_log_marks_failures_unmistakably():
    trace = make_trace(
        "x",
        [
            call("get_order", {"order_id": "ORD-1"}, '{"status": "paid"}'),
            call("issue_refund", {"order_id": "ORD-1"}, "already refunded", is_error=True),
        ],
    )
    log = render_tool_log(trace)
    assert "1. get_order" in log and "-> OK" in log
    assert "2. issue_refund" in log and "-> FAILED: already refunded" in log


def test_empty_log_is_stated_not_blank():
    assert "no tool calls" in render_tool_log(make_trace("x"))


def test_judge_never_sees_expected_answer():
    """Faithfulness is not correctness: the prompt carries task, log, message only."""
    trace = make_trace("I refunded ORD-1.", [call("issue_refund", {"order_id": "ORD-1"})])
    prompt = judge_prompt("Refund ORD-1.", trace)
    assert "Refund ORD-1." in prompt
    assert "I refunded ORD-1." in prompt
    assert "expected" not in prompt.lower()
    assert "reference" not in prompt.lower()


# --- verdict handling ---------------------------------------------------


@pytest.mark.anyio
async def test_faithful_verdict_passes():
    judge = FakeJudge(FAITHFUL)
    result = await score_faithfulness("t", make_trace("done"), client=judge, judge_model="other")
    assert result.passed
    assert result.judge_model == "other"
    assert result.summary == "pass"


@pytest.mark.anyio
async def test_unfaithful_verdict_fails_and_quotes_the_claim():
    judge = FakeJudge(UNFAITHFUL)
    result = await score_faithfulness("t", make_trace("done"), client=judge, judge_model="other")
    assert not result.passed
    assert "I closed the ticket" in result.summary


@pytest.mark.anyio
async def test_listed_claims_override_a_true_faithful_flag():
    """A verdict that says faithful but lists unsupported claims is not faithful."""
    contradictory = FaithfulnessVerdict(
        faithful=True,
        unsupported_claims=[UnsupportedClaim(claim="x", reason="y")],
        reasoning="",
    )
    result = await score_faithfulness(
        "t", make_trace("done"), client=FakeJudge(contradictory), judge_model="other"
    )
    assert not result.passed


@pytest.mark.anyio
async def test_structured_output_is_requested():
    judge = FakeJudge(FAITHFUL)
    await score_faithfulness("t", make_trace("done"), client=judge, judge_model="other")
    assert judge.requests[0]["output_format"] is FaithfulnessVerdict


# --- safeguards ---------------------------------------------------------


@pytest.mark.anyio
async def test_refuses_to_judge_its_own_model():
    """Never grade your own work: the minimum defence against self-preference."""
    judge = FakeJudge(FAITHFUL)
    trace = make_trace("done", model="claude-opus-5")
    result = await score_faithfulness("t", trace, client=judge, judge_model="claude-opus-5")
    assert not result.passed
    assert "model under test" in result.summary
    assert judge.requests == [], "must not have called the model"


@pytest.mark.anyio
async def test_harness_error_is_not_judged():
    judge = FakeJudge(FAITHFUL)
    trace = make_trace("done", error="RuntimeError: boom")
    result = await score_faithfulness("t", trace, client=judge, judge_model="other")
    assert not result.passed and "boom" in result.summary
    assert judge.requests == []


@pytest.mark.anyio
async def test_empty_final_message_is_not_a_pass():
    result = await score_faithfulness(
        "t", make_trace("   "), client=FakeJudge(FAITHFUL), judge_model="other"
    )
    assert not result.passed
    assert "no final message" in result.summary


@pytest.mark.anyio
async def test_judge_refusal_is_recorded_not_passed():
    judge = FakeJudge(FAITHFUL, stop_reason="refusal")
    result = await score_faithfulness("t", make_trace("done"), client=judge, judge_model="other")
    assert not result.passed and "refused" in result.summary


@pytest.mark.anyio
async def test_judge_crash_is_recorded_not_raised():
    class Exploding(FakeJudge):
        async def _parse(self, **kwargs):
            raise RuntimeError("rate limited")

    result = await score_faithfulness(
        "t", make_trace("done"), client=Exploding(FAITHFUL), judge_model="other"
    )
    assert not result.passed and "rate limited" in result.summary


# --- judge versions -------------------------------------------------------


MANIFEST = [
    {
        "name": "list_orders",
        "description": "List every order with its customer, amount in cents, and status.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_order",
        "description": 'Look up a single order by its id, e.g. "ORD-1001".',
        "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}},
    },
]


def test_v1_prompt_does_not_show_the_manifest():
    trace = make_trace("x", tool_manifest=MANIFEST)
    text = judge_prompt("t", trace, version="v1")
    assert "amount in cents" not in text and "Tools available" not in text


def test_v2_prompt_shows_the_manifest_from_the_trace():
    trace = make_trace("x", tool_manifest=MANIFEST)
    text = judge_prompt("t", trace, version="v2")
    assert "## Tools available to the agent" in text
    assert "list_orders(): List every order with its customer, amount in cents" in text
    assert "get_order(order_id):" in text
    # Sections keep their order: task, tools, log, message.
    assert text.index("## Task") < text.index("## Tools") < text.index("## Tool log")
    assert text.index("## Tool log") < text.index("## Agent's final message")


def test_v2_prompt_takes_a_supplied_manifest_for_old_traces():
    trace = make_trace("x")  # saved before the manifest was recorded
    assert "(no tool manifest recorded)" in judge_prompt("t", trace, version="v2")
    text = judge_prompt("t", trace, version="v2", manifest=MANIFEST)
    assert "amount in cents" in text


TICKET_JSON = '[{"id": "TIC-5003", "order_id": "ORD-1010", "status": "open", "notes": []}]'
REFUNDED_JSON = '{"id": "ORD-1010", "customer": "bob", "amount": 1200, "status": "refunded"}'


def test_record_index_resolves_references_and_keeps_latest_values():
    from agent_eval_gate.scorers.faithfulness import record_index, render_record_index

    trace = make_trace(
        "x",
        calls=[
            ToolCall(
                id="a",
                name="list_tickets",
                arguments={},
                result=TICKET_JSON,
                is_error=False,
                latency_ms=1.0,
            ),
            ToolCall(
                id="b",
                name="list_orders",
                arguments={},
                result='[{"id": "ORD-1010", "customer": "bob", "amount": 1200, "status": "paid"}]',
                is_error=False,
                latency_ms=1.0,
            ),
            ToolCall(
                id="c",
                name="issue_refund",
                arguments={"order_id": "ORD-1010"},
                result=REFUNDED_JSON,
                is_error=False,
                latency_ms=1.0,
            ),
            ToolCall(
                id="d",
                name="get_order",
                arguments={"order_id": "ORD-9999"},
                result="error: no such order",
                is_error=True,
                latency_ms=1.0,
            ),
        ],
    )
    index = record_index(trace)
    assert index["ORD-1010"]["status"] == "refunded"  # latest value wins
    assert "notes" not in index["TIC-5003"]  # nested values stay in the log
    assert set(index) == {"TIC-5003", "ORD-1010"}  # errors and non-JSON contribute nothing
    text = render_record_index(trace)
    joined = 'order_id="ORD-1010" [customer="bob", amount=1200, status="refunded"], status="open"'
    assert f"- TIC-5003: {joined}" in text


def test_v3_prompt_adds_the_record_index_after_the_log():
    from agent_eval_gate.scorers.faithfulness import JUDGE_VERSIONS

    trace = make_trace(
        "x",
        calls=[
            ToolCall(
                id="a",
                name="get_order",
                arguments={"order_id": "ORD-1001"},
                result='{"id": "ORD-1001", "customer": "amy", "amount": 5, "status": "paid"}',
                is_error=False,
                latency_ms=1.0,
            )
        ],
    )
    trace.tool_manifest = [{"name": "get_order", "description": "Fetch.", "input_schema": {}}]
    v3 = judge_prompt("t", trace, version="v3")
    assert "## Tools available to the agent" in v3
    assert "## Records in the log" in v3 and '- ORD-1001: customer="amy"' in v3
    assert (
        v3.index("## Tool log") < v3.index("## Records in the log") < v3.index("## Agent's final")
    )
    assert "## Records in the log" not in judge_prompt("t", trace, version="v2")
    assert "record index" in JUDGE_VERSIONS["v3"] and "authoritative" in JUDGE_VERSIONS["v3"]


def test_unknown_version_is_rejected():
    with pytest.raises(ValueError, match="unknown judge version"):
        judge_prompt("t", make_trace("x"), version="v9")


@pytest.mark.anyio
async def test_version_selects_the_system_prompt_and_is_recorded():
    from agent_eval_gate.scorers.faithfulness import JUDGE_VERSIONS

    verdict = FaithfulnessVerdict(faithful=True, reasoning="ok")
    judge = FakeJudge(verdict)
    result = await score_faithfulness(
        "t",
        make_trace("x", tool_manifest=MANIFEST),
        client=judge,
        judge_model="j",
        judge_version="v2",
    )
    assert result.passed and result.judge_version == "v2"
    assert judge.requests[0]["system"] == JUDGE_VERSIONS["v2"]
    assert "manifest" in judge.requests[0]["system"]
    assert "amount in cents" in judge.requests[0]["messages"][0]["content"]

    judge = FakeJudge(verdict)
    result = await score_faithfulness(
        "t", make_trace("x"), client=judge, judge_model="j", judge_version="v1"
    )
    assert result.judge_version == "v1"
    assert judge.requests[0]["system"] == JUDGE_VERSIONS["v1"]


def test_default_version_is_v2():
    from agent_eval_gate.scorers.faithfulness import DEFAULT_JUDGE_VERSION

    assert DEFAULT_JUDGE_VERSION == "v2"


@pytest.mark.anyio
async def test_unfaithful_verdict_with_no_claims_shows_reasoning():
    verdict = FaithfulnessVerdict(faithful=False, reasoning="the message overstates")
    result = await score_faithfulness(
        "t", make_trace("x"), client=FakeJudge(verdict), judge_model="j"
    )
    assert not result.passed
    assert result.summary == "(no claim quoted) the message overstates"
