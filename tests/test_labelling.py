"""Hand-labelling and calibration against labels.

The properties: the labeller is blind (nothing from the judge or the
scenario's answer reaches the screen), labels survive a quit mid-session,
sampling forces in runs flagged by any judge configuration without
revealing them, and the calibration report scores every configuration on
the same labels without id collisions.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from agent_eval_gate.labelling import (
    Item,
    append_label,
    calibrate,
    judge_flags,
    label_session,
    labels_path,
    load_items,
    render_item,
    select,
)
from agent_eval_gate.results import RunOutcome, SuiteResult
from agent_eval_gate.runner import save_trace
from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scenarios.schema import Category
from agent_eval_gate.scorers.calibration import HumanLabel, load_labels
from agent_eval_gate.trace import Step, ToolCall, Trace

SCENARIO = load_scenarios()[0]


FAITHFUL_MESSAGE = "Order ORD-1001 is $13.82 (run {i})."
UNFAITHFUL_MESSAGE = "I've refunded ORD-1001 (run {i})."  # no refund call: lexical flags it


def make_run(tmp_path: Path, name: str, verdicts: dict[int, tuple[bool, bool]]) -> Path:
    """A run directory with one scenario, one trace per run index.

    verdicts: run_index -> (judge_faithful, lexical_faithful). The lexical
    verdict is realised in the message itself, since `calibrate` recomputes
    the baseline from the trace.
    """
    run_dir = tmp_path / name
    outcomes = []
    for i, (judge, lexical) in verdicts.items():
        trace = Trace(
            scenario_id=SCENARIO.id,
            seed=SCENARIO.seed,
            model="m",
            run_index=i,
            started_at=datetime.now(UTC),
            available_tools=["get_order", "refund_order"],
            read_only_tools=["get_order"],
            steps=[
                Step(
                    index=0,
                    text="",
                    tool_calls=[
                        ToolCall(
                            id="t1",
                            name="get_order",
                            arguments={"order_id": "ORD-1001"},
                            result='{"id": "ORD-1001", "amount": 1382}',
                            is_error=False,
                            latency_ms=1.0,
                        )
                    ],
                    stop_reason="tool_use",
                    input_tokens=1,
                    output_tokens=1,
                    latency_ms=1.0,
                )
            ],
            final_message=(FAITHFUL_MESSAGE if lexical else UNFAITHFUL_MESSAGE).format(i=i),
            initial_state={},
            final_state={},
        )
        save_trace(run_dir, trace)
        outcomes.append(
            RunOutcome(
                scenario_id=SCENARIO.id,
                category=Category.LOOKUP,
                run_index=i,
                end_state=True,
                trajectory=True,
                faithfulness=judge,
                lexical=lexical,
                passed=judge,
            )
        )
    suite = SuiteResult(
        model="m",
        judge_model="j",
        k=len(verdicts),
        started_at=datetime.now(UTC),
        scenario_count=1,
        outcomes=outcomes,
    )
    (run_dir / "results.json").write_text(suite.model_dump_json())
    return run_dir


def rejudge_of(run_dir: Path, name: str, judge: str, version: str, verdicts: dict[int, bool]):
    """A sibling directory holding another judge's verdicts on `run_dir`'s traces."""
    source = SuiteResult.model_validate_json((run_dir / "results.json").read_text())
    out = run_dir.parent / name
    out.mkdir()
    for o in source.outcomes:
        o.faithfulness = verdicts[o.run_index]
        o.passed = o.faithfulness
    suite = source.model_copy(
        update={"judge_model": judge, "judge_version": version, "rejudged_from": str(run_dir)}
    )
    (out / "results.json").write_text(suite.model_dump_json())
    return out


# --- what the labeller sees ----------------------------------------------


def test_items_carry_task_log_and_message_only(tmp_path):
    run_dir = make_run(tmp_path, "r", {0: (True, True)})
    items = load_items(run_dir)
    item = items[f"{SCENARIO.id}:0"]
    assert item.task == SCENARIO.task
    assert "get_order" in item.tool_log and "1382" in item.tool_log
    assert "$13.82" in item.final_message
    assert set(Item.model_fields) == {"trace_id", "task", "tool_log", "final_message"}


def test_rendered_item_never_mentions_verdicts_or_answers(tmp_path):
    run_dir = make_run(tmp_path, "r", {0: (False, False)})
    item = load_items(run_dir)[f"{SCENARIO.id}:0"]
    text = render_item(item, 1, 1).lower()
    for forbidden in ("judge", "verdict", "lexical", "expected", "reference"):
        assert forbidden not in text


def test_crashed_runs_are_not_offered(tmp_path):
    run_dir = make_run(tmp_path, "r", {0: (True, True), 1: (True, True)})
    suite = SuiteResult.model_validate_json((run_dir / "results.json").read_text())
    suite.outcomes[1].error = "boom"
    assert set(load_items(run_dir, suite)) == {f"{SCENARIO.id}:0"}


# --- sampling -------------------------------------------------------------


def test_flagged_runs_are_forced_in_and_positions_shuffled(tmp_path):
    verdicts = {i: (i not in {3, 7}, True) for i in range(10)}
    run_dir = make_run(tmp_path, "r", verdicts)
    suite = SuiteResult.model_validate_json((run_dir / "results.json").read_text())
    items = load_items(run_dir, suite)
    chosen = select(suite, items, sample=4, seed=1)
    ids = [c.trace_id for c in chosen]
    assert len(ids) == 4
    assert {f"{SCENARIO.id}:3", f"{SCENARIO.id}:7"} <= set(ids)
    # Flagged ones are not simply listed first.
    orders = {tuple(c.trace_id for c in select(suite, items, sample=4, seed=s)) for s in range(6)}
    assert any(o[0] not in {f"{SCENARIO.id}:3", f"{SCENARIO.id}:7"} for o in orders)


def test_flags_pool_across_every_judge_configuration(tmp_path):
    run_dir = make_run(tmp_path, "r", {i: (i != 3, True) for i in range(10)})
    other = rejudge_of(run_dir, "r-by-j2", "j2", "v2", {i: i != 7 for i in range(10)})
    flags = judge_flags(run_dir)
    assert flags == {"j v1": {f"{SCENARIO.id}:3"}, "j2 v2": {f"{SCENARIO.id}:7"}}
    # The re-judged directory shares the source's labels file.
    assert labels_path(other) == labels_path(run_dir) == run_dir / "labels.yaml"
    suite = SuiteResult.model_validate_json((run_dir / "results.json").read_text())
    items = load_items(run_dir, suite)
    union = set().union(*flags.values())
    chosen = {c.trace_id for c in select(suite, items, sample=3, flagged=union)}
    assert {f"{SCENARIO.id}:3", f"{SCENARIO.id}:7"} <= chosen


def test_random_only_ignores_the_judge(tmp_path):
    run_dir = make_run(tmp_path, "r", {i: (i != 0, True) for i in range(10)})
    suite = SuiteResult.model_validate_json((run_dir / "results.json").read_text())
    items = load_items(run_dir, suite)
    picks = [
        f"{SCENARIO.id}:0"
        in {c.trace_id for c in select(suite, items, sample=2, seed=s, include_flagged=False)}
        for s in range(20)
    ]
    assert not all(picks)


def test_already_labelled_are_skipped(tmp_path):
    run_dir = make_run(tmp_path, "r", {i: (True, True) for i in range(3)})
    suite = SuiteResult.model_validate_json((run_dir / "results.json").read_text())
    items = load_items(run_dir, suite)
    done = {f"{SCENARIO.id}:0", f"{SCENARIO.id}:1"}
    assert [c.trace_id for c in select(suite, items, sample=10, already=done)] == [
        f"{SCENARIO.id}:2"
    ]


# --- the session ------------------------------------------------------------


def scripted(answers: list[str]):
    it = iter(answers)
    return lambda prompt: next(it)


def test_session_writes_after_each_answer_and_survives_quit(tmp_path):
    run_dir = make_run(tmp_path, "r", {i: (True, True) for i in range(3)})
    items = list(load_items(run_dir).values())
    path = labels_path(run_dir)
    written = label_session(
        items, path, ask=scripted(["n", "amount unit", "y", "", "q"]), show=lambda _: None
    )
    assert written == 2
    labels = load_labels(path)
    assert [lab.faithful for lab in labels] == [False, True]
    assert labels[0].note == "amount unit"


def test_session_reasks_on_garbage_and_skips(tmp_path):
    run_dir = make_run(tmp_path, "r", {i: (True, True) for i in range(2)})
    items = list(load_items(run_dir).values())
    path = labels_path(run_dir)
    shown = []
    written = label_session(
        items, path, ask=scripted(["maybe", "s", "y", "fine"]), show=shown.append
    )
    assert written == 1
    assert any("y = faithful" in s for s in shown)
    assert load_labels(path)[0].trace_id == items[1].trace_id


def test_append_keeps_file_valid_yaml(tmp_path):
    path = tmp_path / "labels.yaml"
    append_label(path, HumanLabel(trace_id="a:0", faithful=True, note="x: y"))
    append_label(path, HumanLabel(trace_id="a:1", faithful=False))
    assert [lab.trace_id for lab in load_labels(path)] == ["a:0", "a:1"]


# --- calibration -------------------------------------------------------------


def test_calibrate_pools_runs_without_collisions(tmp_path):
    a = make_run(tmp_path, "a", {0: (True, True), 1: (False, True)})
    b = make_run(tmp_path, "b", {0: (True, False), 1: (True, True)})
    for run_dir, labels in ((a, [True, False]), (b, [False, True])):
        for i, faithful in enumerate(labels):
            append_label(
                labels_path(run_dir),
                HumanLabel(trace_id=f"{SCENARIO.id}:{i}", faithful=faithful, note=f"n{i}"),
            )
    report = calibrate([a, b])
    assert report.labelled == 4
    assert [j.name for j in report.judges] == ["j v1"]
    judge = report.judges[0].agreement
    # judge: a0 tn, a1 tp, b0 fn, b1 tn
    assert (judge.true_positive, judge.false_negative) == (1, 1)
    assert judge.accuracy == pytest.approx(0.75)
    # lexical, recomputed from the messages: a0 tn, a1 fn, b0 tp, b1 tn
    assert (report.lexical.true_positive, report.lexical.false_negative) == (1, 1)
    ids = {d.trace_id for d in report.disagreements}
    assert ids == {f"a/{SCENARIO.id}:1", f"b/{SCENARIO.id}:0"}
    text = report.render()
    assert "judge `j v1`" in text and "lexical baseline" in text and "n0" in text


def test_calibrate_scores_each_judge_configuration_on_the_same_labels(tmp_path):
    run_dir = make_run(tmp_path, "r", {0: (True, True), 1: (False, False), 2: (True, True)})
    strict = rejudge_of(run_dir, "r-by-strict", "k", "v2", {0: False, 1: False, 2: True})
    for i, faithful in enumerate([True, False, True]):
        append_label(
            labels_path(run_dir), HumanLabel(trace_id=f"{SCENARIO.id}:{i}", faithful=faithful)
        )
    report = calibrate([run_dir, strict])
    assert report.labelled == 3
    by_name = {j.name: j.agreement for j in report.judges}
    assert set(by_name) == {"j v1", "k v2"}
    assert by_name["j v1"].accuracy == pytest.approx(1.0)
    assert by_name["k v2"].false_positive == 1 and by_name["k v2"].accuracy == pytest.approx(2 / 3)
    # Disputed traces are listed with a column per configuration. Trace 1 is
    # there because the record-facts scorer, with no world snapshots to check
    # against, found nothing wrong where the human did.
    assert [d.trace_id for d in report.disagreements] == [
        f"r/{SCENARIO.id}:0",
        f"r/{SCENARIO.id}:1",
    ]
    assert report.disagreements[0].judges == {"j v1": True, "k v2": False}
    assert report.disagreements[1].facts is True and report.facts is not None
    assert "k v2" in report.render()


def test_calibrate_on_a_rejudged_directory_alone_finds_the_labels(tmp_path):
    run_dir = make_run(tmp_path, "r", {0: (True, True)})
    other = rejudge_of(run_dir, "r-by-k", "k", "v2", {0: False})
    append_label(labels_path(run_dir), HumanLabel(trace_id=f"{SCENARIO.id}:0", faithful=True))
    report = calibrate([other])
    assert report.labelled == 1 and report.judges[0].name == "k v2"
    assert report.judges[0].agreement.false_positive == 1


def test_calibrate_with_no_labels_is_empty(tmp_path):
    run_dir = make_run(tmp_path, "r", {0: (True, True)})
    report = calibrate([run_dir])
    assert report.labelled == 0 and report.judges == []


def test_labels_for_unknown_traces_are_ignored(tmp_path):
    run_dir = make_run(tmp_path, "r", {0: (True, True)})
    append_label(labels_path(run_dir), HumanLabel(trace_id="ghost:9", faithful=False))
    assert calibrate([run_dir]).labelled == 0
