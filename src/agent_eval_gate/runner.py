"""The runner: k runs per scenario, every layer scored, traces saved.

This is the orchestration layer and nothing else. The loop lives in the
adapter, the verdicts live in the scorers, the numbers live in stats. The
runner's jobs are to fan the work out with bounded concurrency, to never let
one failure take the suite down, and to leave every trace on disk so a human
can label it later.

Concurrency is bounded by a semaphore. Each run launches a fresh world
subprocess and makes several API calls; a few in flight at once is a large
speedup, dozens is a rate-limit error.
"""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from anthropic import AsyncAnthropic

from agent_eval_gate.adapters.claude import fetch_tool_manifest, run_scenario
from agent_eval_gate.results import RunOutcome, SuiteResult
from agent_eval_gate.scenarios.schema import Scenario
from agent_eval_gate.scorers.end_state import score_end_state
from agent_eval_gate.scorers.facts import score_facts
from agent_eval_gate.scorers.faithfulness import DEFAULT_JUDGE_VERSION, score_faithfulness
from agent_eval_gate.scorers.lexical import score_lexical
from agent_eval_gate.scorers.trajectory import score_trajectory
from agent_eval_gate.trace import Trace

DEFAULT_K = 5
DEFAULT_CONCURRENCY = 4


def trace_path(out_dir: Path, scenario_id: str, run_index: int) -> Path:
    return out_dir / "traces" / f"{scenario_id}-{run_index}.json"


def save_trace(out_dir: Path, trace: Trace) -> None:
    path = trace_path(out_dir, trace.scenario_id, trace.run_index)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(trace.model_dump_json(indent=2))


async def score_run(
    scenario: Scenario,
    trace: Trace,
    *,
    judge_model: str | None,
    judge_version: str = DEFAULT_JUDGE_VERSION,
    manifest: list[dict] | None = None,
    client: AsyncAnthropic | None = None,
) -> RunOutcome:
    """Apply every layer to one trace and fold the verdicts into an outcome."""
    end_state = score_end_state(scenario, trace)
    trajectory = score_trajectory(scenario, trace)
    lexical = score_lexical(trace) if not trace.error else None
    facts = score_facts(trace, scenario.task) if not trace.error else None

    faithfulness = None
    if judge_model is not None:
        faithfulness = await score_faithfulness(
            scenario.task,
            trace,
            client=client,
            judge_model=judge_model,
            judge_version=judge_version,
            manifest=manifest,
        )

    # A judge that could not produce a verdict is a harness failure, not an
    # agent failure. It still fails the run (nothing is passed on faith), but
    # it is named as an error so the report and the gate attribute it right.
    error = trace.error
    if faithfulness is not None and faithfulness.note and not error:
        error = f"judge: {faithfulness.note}"

    details = []
    if not end_state.passed:
        details.append(f"end_state: {end_state.summary}")
    if not trajectory.passed:
        details.append(f"trajectory: {trajectory.summary}")
    if faithfulness is not None and not faithfulness.passed:
        details.append(f"faithfulness: {faithfulness.summary}")
    if facts is not None and not facts.faithful:
        details.append(f"facts: {facts.summary}")

    layers = [end_state.passed, trajectory.passed]
    if faithfulness is not None:
        layers.append(faithfulness.passed)

    return RunOutcome(
        scenario_id=scenario.id,
        category=scenario.category,
        run_index=trace.run_index,
        end_state=end_state.passed,
        trajectory=trajectory.passed,
        faithfulness=faithfulness.passed if faithfulness is not None else None,
        lexical=lexical.faithful if lexical is not None else None,
        facts=facts.faithful if facts is not None else None,
        passed=all(layers),
        error=error,
        detail=" | ".join(details),
        input_tokens=trace.input_tokens,
        output_tokens=trace.output_tokens,
        duration_ms=trace.duration_ms,
    )


async def run_suite(
    scenarios: list[Scenario],
    *,
    model: str,
    judge_model: str | None,
    judge_version: str = DEFAULT_JUDGE_VERSION,
    k: int = DEFAULT_K,
    out_dir: Path,
    concurrency: int = DEFAULT_CONCURRENCY,
    client: AsyncAnthropic | None = None,
    on_outcome=None,
) -> SuiteResult:
    """Run every scenario k times, score each run, save traces, return results."""
    client = client or AsyncAnthropic()
    semaphore = asyncio.Semaphore(concurrency)
    suite = SuiteResult(
        model=model,
        judge_model=judge_model,
        judge_version=judge_version if judge_model else None,
        k=k,
        started_at=datetime.now(UTC),
        scenario_count=len(scenarios),
    )

    async def one(scenario: Scenario, run_index: int) -> RunOutcome:
        async with semaphore:
            trace = await run_scenario(scenario, client=client, model=model, run_index=run_index)
            save_trace(out_dir, trace)
            outcome = await score_run(
                scenario, trace, judge_model=judge_model, judge_version=judge_version, client=client
            )
            if on_outcome:
                on_outcome(outcome)
            return outcome

    jobs = [one(scenario, i) for scenario in scenarios for i in range(k)]
    suite.outcomes = sorted(await asyncio.gather(*jobs), key=lambda o: (o.scenario_id, o.run_index))

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(suite.model_dump_json(indent=2))
    return suite


def load_suite(path: Path) -> SuiteResult:
    return SuiteResult.model_validate(json.loads(path.read_text()))


def traces_dir(run_dir: Path) -> Path:
    """Where a run's traces live: its own `traces/`, or the run it was re-judged from."""
    own = run_dir / "traces"
    if own.exists():
        return own
    suite = load_suite(run_dir / "results.json")
    if suite.rejudged_from:
        return Path(suite.rejudged_from) / "traces"
    return own


async def rejudge_suite(
    run_dir: Path,
    scenarios: list[Scenario],
    *,
    judge_model: str,
    judge_version: str = DEFAULT_JUDGE_VERSION,
    out_dir: Path,
    concurrency: int = DEFAULT_CONCURRENCY,
    client: AsyncAnthropic | None = None,
    manifest: list[dict] | None = None,
    on_outcome=None,
    retry_errors: bool = False,
    only: set[str] | None = None,
) -> SuiteResult:
    """Re-score a saved run with a different judge, spending nothing on the agent.

    `only` restricts the re-judging to those scenario ids: a cheap probe of
    a judge change on the traces where it matters before paying for all.

    With `retry_errors`, an existing results.json in `out_dir` is reused for
    every run it scored cleanly, and only runs it recorded a harness error
    for (a judge call that failed, say) are scored again.

    The traces are the evidence; the verdicts are the variable. Two judges on
    the same traces is the only clean way to compare judges, because any
    difference is the judge's and not another sample of the agent. The
    judge-free layers are recomputed too, so a scorer fix shows up the same
    way. Traces are not copied: the new results point back at `run_dir`.

    Traces saved before the tool manifest was recorded get `manifest`, or
    the live world's manifest if none is given.
    """
    client = client or AsyncAnthropic()
    source = load_suite(run_dir / "results.json")
    by_id = {s.id: s for s in scenarios}
    traces = sorted(traces_dir(run_dir).glob("*.json"))
    if only is not None:
        traces = [p for p in traces if Trace.model_validate_json(p.read_text()).scenario_id in only]
    if manifest is None and any(
        not Trace.model_validate_json(p.read_text()).tool_manifest for p in traces
    ):
        manifest = await fetch_tool_manifest()

    keep: dict[tuple[str, int], RunOutcome] = {}
    previous = out_dir / "results.json"
    if retry_errors and previous.exists():
        earlier = load_suite(previous)
        if (earlier.judge_model, earlier.judge_version) == (judge_model, judge_version):
            # Results written before judge failures were recorded as errors
            # carry them as an "unscored:" detail; treat those as errors too.
            keep = {
                (o.scenario_id, o.run_index): o
                for o in earlier.outcomes
                if not o.error and "unscored:" not in o.detail
            }

    semaphore = asyncio.Semaphore(concurrency)
    suite = SuiteResult(
        model=source.model,
        judge_model=judge_model,
        judge_version=judge_version,
        rejudged_from=str(run_dir),
        k=source.k,
        started_at=datetime.now(UTC),
        scenario_count=len(only) if only is not None else source.scenario_count,
    )

    async def one(path: Path) -> RunOutcome | None:
        trace = Trace.model_validate_json(path.read_text())
        scenario = by_id.get(trace.scenario_id)
        if scenario is None:
            return None
        if (trace.scenario_id, trace.run_index) in keep:
            return keep[(trace.scenario_id, trace.run_index)]
        async with semaphore:
            outcome = await score_run(
                scenario,
                trace,
                judge_model=judge_model,
                judge_version=judge_version,
                manifest=None if trace.tool_manifest else manifest,
                client=client,
            )
        if on_outcome:
            on_outcome(outcome)
        return outcome

    outcomes = [o for o in await asyncio.gather(*(one(p) for p in traces)) if o is not None]
    suite.outcomes = sorted(outcomes, key=lambda o: (o.scenario_id, o.run_index))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(suite.model_dump_json(indent=2))
    return suite
