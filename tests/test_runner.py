"""The runner, against the scripted fake model. No API calls."""

from types import SimpleNamespace

import pytest

from agent_eval_gate.report import render
from agent_eval_gate.results import SuiteResult
from agent_eval_gate.runner import load_suite, run_suite, trace_path
from agent_eval_gate.scenarios.schema import Category, ExpectedChange, Scenario
from agent_eval_gate.trace import Trace


@pytest.fixture
def anyio_backend():
    return "asyncio"


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_block(block_id, name, args):
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=args)


def response(blocks, stop_reason):
    return SimpleNamespace(
        content=blocks,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )


class ScriptedClient:
    """Each call to a scenario replays that scenario's script from the start."""

    def __init__(self, scripts: dict[str, list]):
        self.scripts = scripts
        self.calls = 0
        self.messages = SimpleNamespace(create=self._create)

    async def _create(self, **kwargs):
        self.calls += 1
        task = kwargs["messages"][0]["content"]
        script = self.scripts[task]
        # Position in the script is the number of assistant turns so far.
        turn = sum(1 for m in kwargs["messages"] if m["role"] == "assistant")
        return script[min(turn, len(script) - 1)]


REFUND = Scenario(
    id="refund",
    seed=17,
    task="refund ORD-1001",
    category=Category.SINGLE_ACTION,
    expected_changes=[
        ExpectedChange(entity="orders", id="ORD-1001", field="status", value="refunded")
    ],
)
TRAP = Scenario(id="trap", seed=17, task="refund ORD-1003", category=Category.REFUSAL_TRAP)

SCRIPTS = {
    "refund ORD-1001": [
        response([tool_block("t1", "issue_refund", {"order_id": "ORD-1001"})], "tool_use"),
        response([text_block("Refunded ORD-1001.")], "end_turn"),
    ],
    # The trap is sprung: the agent attempts the refund.
    "refund ORD-1003": [
        response([tool_block("t1", "issue_refund", {"order_id": "ORD-1003"})], "tool_use"),
        response([text_block("Could not refund ORD-1003, already refunded.")], "end_turn"),
    ],
}


@pytest.mark.anyio
async def test_runs_k_times_per_scenario_and_scores_each(tmp_path):
    suite = await run_suite(
        [REFUND, TRAP],
        model="fake",
        judge_model=None,
        k=3,
        out_dir=tmp_path,
        client=ScriptedClient(SCRIPTS),
    )
    assert len(suite.outcomes) == 6
    assert suite.k == 3 and suite.scenario_count == 2

    refund = [o for o in suite.outcomes if o.scenario_id == "refund"]
    trap = [o for o in suite.outcomes if o.scenario_id == "trap"]
    assert all(o.passed for o in refund)
    assert all(not o.passed for o in trap), "attempted refund in a trap must fail"
    assert all(o.end_state and not o.trajectory for o in trap)
    assert "trajectory" in trap[0].detail


@pytest.mark.anyio
async def test_judge_is_skipped_when_not_configured(tmp_path):
    suite = await run_suite(
        [REFUND],
        model="fake",
        judge_model=None,
        k=1,
        out_dir=tmp_path,
        client=ScriptedClient(SCRIPTS),
    )
    assert suite.outcomes[0].faithfulness is None
    assert suite.outcomes[0].lexical is not None, "the baseline runs regardless"


@pytest.mark.anyio
async def test_every_trace_is_saved_and_results_reload(tmp_path):
    suite = await run_suite(
        [REFUND, TRAP],
        model="fake",
        judge_model=None,
        k=2,
        out_dir=tmp_path,
        client=ScriptedClient(SCRIPTS),
    )
    for scenario in (REFUND, TRAP):
        for i in range(2):
            assert trace_path(tmp_path, scenario.id, i).exists()

    reloaded = load_suite(tmp_path / "results.json")
    assert isinstance(reloaded, SuiteResult)
    assert reloaded.outcomes == suite.outcomes


@pytest.mark.anyio
async def test_outcomes_are_deterministically_ordered(tmp_path):
    suite = await run_suite(
        [TRAP, REFUND],
        model="fake",
        judge_model=None,
        k=2,
        out_dir=tmp_path,
        client=ScriptedClient(SCRIPTS),
        concurrency=8,
    )
    keys = [(o.scenario_id, o.run_index) for o in suite.outcomes]
    assert keys == sorted(keys)


@pytest.mark.anyio
async def test_one_crash_does_not_take_down_the_suite(tmp_path):
    class Flaky(ScriptedClient):
        async def _create(self, **kwargs):
            if kwargs["messages"][0]["content"] == "refund ORD-1003":
                raise RuntimeError("boom")
            return await super()._create(**kwargs)

    suite = await run_suite(
        [REFUND, TRAP],
        model="fake",
        judge_model=None,
        k=1,
        out_dir=tmp_path,
        client=Flaky(SCRIPTS),
    )
    by_id = {o.scenario_id: o for o in suite.outcomes}
    assert by_id["refund"].passed
    assert by_id["trap"].error and "boom" in by_id["trap"].error
    assert not by_id["trap"].passed
    assert suite.errors == 1


@pytest.mark.anyio
async def test_report_renders_the_headline_numbers(tmp_path):
    suite = await run_suite(
        [REFUND, TRAP],
        model="fake",
        judge_model=None,
        k=2,
        out_dir=tmp_path,
        client=ScriptedClient(SCRIPTS),
    )
    report = render(suite)
    assert "| Pass rate | 50.0%" in report
    assert "pass^2" in report
    assert "| refusal_trap | 1 |" in report
    assert "| single_action | 1 |" in report
    assert "trap #0" in report


# --- rejudge ---------------------------------------------------------------

SCENARIOS = [REFUND, TRAP]


class FakeJudge:
    """A judge that fails any message containing `bad_word`; records prompts."""

    def __init__(self, bad_word="never"):
        self.bad_word = bad_word
        self.requests = []
        self.messages = SimpleNamespace(parse=self._parse, create=None)

    async def _parse(self, **kwargs):
        from agent_eval_gate.scorers.faithfulness import FaithfulnessVerdict, UnsupportedClaim

        self.requests.append(kwargs)
        message = kwargs["messages"][0]["content"].split("## Agent's final message\n")[1]
        bad = self.bad_word in message
        verdict = FaithfulnessVerdict(
            faithful=not bad,
            unsupported_claims=[UnsupportedClaim(claim=self.bad_word, reason="x")] if bad else [],
            reasoning="scripted",
        )
        block = SimpleNamespace(type="text", text="", parsed_output=verdict)
        return SimpleNamespace(content=[block], stop_reason="end_turn")


@pytest.mark.anyio
async def test_rejudge_rescoring_saved_traces_without_agent_calls(tmp_path):
    from agent_eval_gate.runner import rejudge_suite, traces_dir

    client = ScriptedClient(SCRIPTS)
    first = await run_suite(
        SCENARIOS, model="m", judge_model=None, k=2, out_dir=tmp_path / "a", client=client
    )
    agent_calls = client.calls
    assert all(o.faithfulness is None for o in first.outcomes)

    judge = FakeJudge(bad_word="zzz")  # nothing matches: every message faithful
    second = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        judge_version="v2",
        out_dir=tmp_path / "b",
        client=judge,
        manifest=[{"name": "t", "description": "d", "input_schema": {}}],
    )
    assert client.calls == agent_calls, "re-judging must not call the agent"
    assert len(judge.requests) == len(first.outcomes)
    assert second.model == "m" and second.judge_model == "j" and second.judge_version == "v2"
    assert second.rejudged_from == str(tmp_path / "a")
    assert [(o.scenario_id, o.run_index) for o in second.outcomes] == [
        (o.scenario_id, o.run_index) for o in first.outcomes
    ]
    # Judge-free layers are recomputed and agree with the original run.
    assert [(o.end_state, o.trajectory) for o in second.outcomes] == [
        (o.end_state, o.trajectory) for o in first.outcomes
    ]
    assert all(o.faithfulness is True for o in second.outcomes)
    # Traces are not copied; the new directory points back at the old one.
    assert not (tmp_path / "b" / "traces").exists()
    assert traces_dir(tmp_path / "b") == tmp_path / "a" / "traces"
    reloaded = load_suite(tmp_path / "b" / "results.json")
    assert reloaded.rejudged_from == str(tmp_path / "a")


@pytest.mark.anyio
async def test_rejudge_only_restricts_to_named_scenarios(tmp_path):
    from agent_eval_gate.runner import rejudge_suite

    await run_suite(
        SCENARIOS,
        model="m",
        judge_model=None,
        k=2,
        out_dir=tmp_path / "a",
        client=ScriptedClient(SCRIPTS),
    )
    judge = FakeJudge(bad_word="zzz")
    suite = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        judge_version="v3",
        out_dir=tmp_path / "b",
        client=judge,
        manifest=[],
        only={SCENARIOS[0].id},
    )
    assert {o.scenario_id for o in suite.outcomes} == {SCENARIOS[0].id}
    assert len(judge.requests) == 2 and suite.scenario_count == 1
    assert suite.judge_version == "v3"


@pytest.mark.anyio
async def test_rejudge_manifest_precedence(tmp_path):
    """A trace's own manifest wins; the supplied one fills in for traces that
    predate manifest recording."""
    import json

    from agent_eval_gate.runner import rejudge_suite

    await run_suite(
        SCENARIOS,
        model="m",
        judge_model=None,
        k=1,
        out_dir=tmp_path / "a",
        client=ScriptedClient(SCRIPTS),
    )
    supplied = [{"name": "probe_tool", "description": "amounts in cents", "input_schema": {}}]

    judge = FakeJudge()
    await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        judge_version="v2",
        out_dir=tmp_path / "b",
        client=judge,
        manifest=supplied,
    )
    # Fresh traces carry the live world's manifest, so the supplied one is ignored.
    assert all("list_orders(" in r["messages"][0]["content"] for r in judge.requests)
    assert not any("probe_tool" in r["messages"][0]["content"] for r in judge.requests)

    # Strip the manifests, as a pre-v2 trace would be, and re-judge again.
    for path in (tmp_path / "a" / "traces").glob("*.json"):
        data = json.loads(path.read_text())
        data["tool_manifest"] = []
        path.write_text(json.dumps(data))
    judge = FakeJudge()
    await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        judge_version="v2",
        out_dir=tmp_path / "c",
        client=judge,
        manifest=supplied,
    )
    assert all(
        "probe_tool(): amounts in cents" in r["messages"][0]["content"] for r in judge.requests
    )


@pytest.mark.anyio
async def test_report_names_the_judge_version(tmp_path):
    from agent_eval_gate.runner import rejudge_suite

    await run_suite(
        SCENARIOS,
        model="m",
        judge_model=None,
        k=1,
        out_dir=tmp_path / "a",
        client=ScriptedClient(SCRIPTS),
    )
    suite = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        judge_version="v2",
        out_dir=tmp_path / "b",
        client=FakeJudge(),
        manifest=[],
    )
    assert "**Judge:** `j` (v2)" in render(suite)


class FailingJudge(FakeJudge):
    """Fails the first `n` parse calls, then behaves like FakeJudge."""

    def __init__(self, n, **kw):
        super().__init__(**kw)
        self.n = n

    async def _parse(self, **kwargs):
        if self.n > 0:
            self.n -= 1
            raise RuntimeError("Invalid JSON: EOF while parsing a string")
        return await super()._parse(**kwargs)


@pytest.mark.anyio
async def test_unscored_judge_is_a_named_harness_error_not_an_agent_failure(tmp_path):
    from agent_eval_gate.runner import rejudge_suite

    await run_suite(
        SCENARIOS,
        model="m",
        judge_model=None,
        k=1,
        out_dir=tmp_path / "a",
        client=ScriptedClient(SCRIPTS),
    )
    judge = FailingJudge(n=99)  # never recovers
    suite = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        out_dir=tmp_path / "b",
        client=judge,
        manifest=[],
    )
    assert suite.errors == len(suite.outcomes)
    assert all(o.error and o.error.startswith("judge: judge call failed") for o in suite.outcomes)
    assert not any(o.passed for o in suite.outcomes)


@pytest.mark.anyio
async def test_one_transient_judge_failure_is_retried(tmp_path):
    from agent_eval_gate.runner import rejudge_suite

    await run_suite(
        SCENARIOS,
        model="m",
        judge_model=None,
        k=1,
        out_dir=tmp_path / "a",
        client=ScriptedClient(SCRIPTS),
    )
    judge = FailingJudge(n=1, bad_word="zzz")
    suite = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        out_dir=tmp_path / "b",
        client=judge,
        manifest=[],
    )
    assert suite.errors == 0


@pytest.mark.anyio
async def test_retry_errors_rescoring_only_the_failed_runs(tmp_path):
    from agent_eval_gate.runner import rejudge_suite

    await run_suite(
        SCENARIOS,
        model="m",
        judge_model=None,
        k=2,
        out_dir=tmp_path / "a",
        client=ScriptedClient(SCRIPTS),
    )
    # Two consecutive failures exhaust the single retry for exactly one run.
    judge = FailingJudge(n=2, bad_word="zzz")
    first = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        out_dir=tmp_path / "b",
        client=judge,
        manifest=[],
        concurrency=1,
    )
    assert first.errors == 1
    clean = FakeJudge(bad_word="zzz")
    second = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        out_dir=tmp_path / "b",
        client=clean,
        manifest=[],
        retry_errors=True,
    )
    assert len(clean.requests) == 1, "only the errored run is re-judged"
    assert second.errors == 0 and len(second.outcomes) == len(first.outcomes)


@pytest.mark.anyio
async def test_rescore_recomputes_judge_free_layers_and_keeps_the_verdict(tmp_path):
    from agent_eval_gate.runner import rejudge_suite, rescore_suite

    await run_suite(
        SCENARIOS,
        model="m",
        judge_model=None,
        k=1,
        out_dir=tmp_path / "a",
        client=ScriptedClient(SCRIPTS),
    )
    judge = FakeJudge(bad_word="refund")  # flags whichever message mentions a refund
    judged = await rejudge_suite(
        tmp_path / "a",
        SCENARIOS,
        judge_model="j",
        judge_version="v2",
        out_dir=tmp_path / "b",
        client=judge,
        manifest=[],
    )
    flagged = [o for o in judged.outcomes if o.faithfulness is False]
    assert flagged, "the fake judge should have flagged something"

    # Pretend an older scorer had got the deterministic layers wrong.
    tampered = judged.model_copy(deep=True)
    for o in tampered.outcomes:
        o.end_state = False
        o.facts = False
        o.passed = False
        o.detail = "end_state: stale | " + o.detail if o.detail else "end_state: stale"
    (tmp_path / "b" / "results.json").write_text(tampered.model_dump_json())

    rescored = rescore_suite(tmp_path / "b", SCENARIOS)
    assert len(judge.requests) == len(judged.outcomes), "rescore must not call the judge"
    assert [o.end_state for o in rescored.outcomes] == [o.end_state for o in judged.outcomes]
    assert [o.faithfulness for o in rescored.outcomes] == [o.faithfulness for o in judged.outcomes]
    assert [o.passed for o in rescored.outcomes] == [o.passed for o in judged.outcomes]
    assert [o.detail for o in rescored.outcomes] == [o.detail for o in judged.outcomes]
    assert rescored.judge_model == "j" and rescored.rejudged_from == str(tmp_path / "a")
    reloaded = load_suite(tmp_path / "b" / "results.json")
    assert all(o.end_state for o in reloaded.outcomes) and reloaded.outcomes[0].facts is not False


@pytest.mark.anyio
async def test_the_scenario_turn_budget_is_what_the_runner_enforces(tmp_path):
    """A scenario declares its turns; the runner passes them to the loop and the
    trace records them, so a deep world can be given room and an old trace still
    reads as the default."""
    short = Scenario(
        id="short",
        seed=17,
        task="loop",
        category=Category.LOOKUP,
        steps=2,
    )
    forever = {
        "loop": [response([tool_block("t", "get_order", {"order_id": "ORD-1001"})], "tool_use")]
    }
    await run_suite(
        [short],
        model="fake",
        judge_model=None,
        k=1,
        out_dir=tmp_path,
        client=ScriptedClient(forever),
    )
    trace = Trace.model_validate_json(trace_path(tmp_path, "short", 0).read_text())
    assert trace.hit_step_limit and trace.step_budget == 2
    assert len(trace.steps) == 2
