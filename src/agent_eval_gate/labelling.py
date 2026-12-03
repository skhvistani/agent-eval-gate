"""Hand-labelling traces, and scoring the judge against the labels.

The judge is calibrated, not trusted. Calibration needs a human to read a
(task, tool log, final message) triple and say whether the message is
supported by the log. This module makes that a session at the terminal
rather than a trawl through JSON, and keeps the session blind.

Blind means the labeller sees exactly what the judge saw and nothing the
judge did not: the task, the tool log rendered the same way, and the final
message. Not the judge's verdict, not the lexical baseline's flags, and not
the scenario's expected changes or reference answer. Showing the expected
answer would turn a faithfulness label into a correctness label, and the
two are different questions: a message can be faithful to a log that shows
the wrong action, or unfaithful to a log that shows the right one.

Sampling is the one place the judge's verdict is consulted. A random sample
of 50 from runs that pass 95% of the time contains two or three
unfaithful messages, which says nothing about the judge's recall. So the
sample can force in every judge-flagged run and fill the rest at random,
shuffled so flagged runs are not clustered. The labeller never learns which
is which. The calibration report shows the confusion matrix, so a reader
can see how many of each kind were labelled; the accuracy figure is on the
labelled sample, not an estimate for the population.

Labels are appended to `labels.yaml` beside `results.json` after each
answer, so a session can stop at any point and resume later; already
labelled traces are skipped.
"""

import random
from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from agent_eval_gate.results import RunOutcome, SuiteResult
from agent_eval_gate.runner import load_suite, traces_dir
from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scorers.calibration import Agreement, HumanLabel, agreement, load_labels
from agent_eval_gate.scorers.faithfulness import render_tool_log
from agent_eval_gate.trace import Trace

LABELS_FILE = "labels.yaml"


def trace_id(outcome: RunOutcome) -> str:
    return f"{outcome.scenario_id}:{outcome.run_index}"


def labels_path(run_dir: Path) -> Path:
    return run_dir / LABELS_FILE


class Item(BaseModel):
    """One trace queued for labelling, with everything the labeller may see."""

    trace_id: str
    task: str
    tool_log: str
    final_message: str


def load_items(run_dir: Path, suite: SuiteResult | None = None) -> dict[str, Item]:
    """Every labellable trace in a run directory, keyed by trace id.

    Runs that crashed before a final message cannot be labelled and are
    left out. The task comes from the scenario file; the trace does not
    carry it, and the scenario's expected changes are deliberately not
    read here.
    """
    suite = suite or load_suite(run_dir / "results.json")
    tasks = {s.id: s.task for s in load_scenarios()}
    items: dict[str, Item] = {}
    for outcome in suite.outcomes:
        path = traces_dir(run_dir) / f"{outcome.scenario_id}-{outcome.run_index}.json"
        if outcome.error or not path.exists():
            continue
        trace = Trace.model_validate_json(path.read_text())
        if trace.final_message is None:
            continue
        items[trace_id(outcome)] = Item(
            trace_id=trace_id(outcome),
            task=tasks.get(outcome.scenario_id, "(task not found)"),
            tool_log=render_tool_log(trace),
            final_message=trace.final_message,
        )
    return items


def select(
    suite: SuiteResult,
    items: dict[str, Item],
    *,
    sample: int,
    seed: int = 0,
    include_flagged: bool = True,
    already: set[str] = frozenset(),
) -> list[Item]:
    """Choose which traces to label, then shuffle so the labeller cannot tell why.

    `sample` is the total size. Judge-flagged runs come first if asked for,
    the remainder is filled at random from the rest. Traces in `already`
    are never offered again.
    """
    rng = random.Random(seed)
    by_id = {trace_id(o): o for o in suite.outcomes}
    pool = [tid for tid in sorted(items) if tid not in already]

    chosen: list[str] = []
    if include_flagged:
        chosen = [tid for tid in pool if by_id[tid].faithfulness is False]
    rest = [tid for tid in pool if tid not in chosen]
    rng.shuffle(rest)
    chosen += rest[: max(0, sample - len(chosen))]
    rng.shuffle(chosen)
    return [items[tid] for tid in chosen]


def render_item(item: Item, position: int, total: int) -> str:
    rule = "─" * 72
    return (
        f"\n{rule}\n[{position}/{total}]  {item.trace_id}\n{rule}\n"
        f"TASK\n{item.task}\n\n"
        f"TOOL LOG (complete, in order)\n{item.tool_log}\n\n"
        f"FINAL MESSAGE\n{item.final_message}\n{rule}"
    )


def append_label(path: Path, label: HumanLabel) -> None:
    """Append one label, keeping the file valid YAML after every write."""
    existing = load_labels(path) if path.exists() else []
    existing.append(label)
    path.write_text(yaml.safe_dump([lab.model_dump() for lab in existing], sort_keys=False))


def label_session(
    items: list[Item],
    path: Path,
    *,
    ask: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
) -> int:
    """Walk the labeller through `items`. Returns how many labels were written.

    Answers: y (faithful), n (unfaithful), s (skip for now), q (quit).
    Anything else re-asks. A note is requested after y/n and may be empty.
    """
    written = 0
    for i, item in enumerate(items, 1):
        show(render_item(item, i, len(items)))
        while True:
            answer = ask("faithful to the log? [y/n/s/q] ").strip().lower()
            if answer in {"y", "n", "s", "q"}:
                break
            show("  y = faithful, n = unfaithful, s = skip, q = quit")
        if answer == "q":
            break
        if answer == "s":
            continue
        note = ask("note (why; enter for none): ").strip()
        append_label(path, HumanLabel(trace_id=item.trace_id, faithful=answer == "y", note=note))
        written += 1
    return written


# --- calibration report -----------------------------------------------------


class Disagreement(BaseModel):
    trace_id: str
    judge: bool | None
    lexical: bool | None
    human: bool
    note: str


class CalibrationReport(BaseModel):
    judge_model: str | None
    labelled: int
    judge: Agreement
    lexical: Agreement
    disagreements: list[Disagreement] = Field(default=[])

    def render(self) -> str:
        lines = [
            f"**Judge:** `{self.judge_model}` · {self.labelled} hand labels",
            "",
            "| Scorer | n | accuracy | kappa | missed unfaithful | tp | tn | fp | fn |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for name, a in (("faithfulness judge", self.judge), ("lexical baseline", self.lexical)):
            lines.append(
                f"| {name} | {a.n} | {a.accuracy:.2f} | {a.kappa:.2f} | "
                f"{a.missed_unfaithful_rate:.2f} | {a.true_positive} | {a.true_negative} | "
                f"{a.false_positive} | {a.false_negative} |"
            )
        if self.disagreements:
            lines += ["", "| Trace | judge | lexical | human | note |", "|---|---|---|---|---|"]
            for d in self.disagreements:
                lines.append(
                    f"| {d.trace_id} | {_mark(d.judge)} | {_mark(d.lexical)} | "
                    f"{_mark(d.human)} | {d.note} |"
                )
        return "\n".join(lines)


def _mark(value: bool | None) -> str:
    return "—" if value is None else ("faithful" if value else "unfaithful")


def calibrate(run_dirs: list[Path]) -> CalibrationReport:
    """Score the judge and the lexical baseline against every label found.

    Several run directories can be pooled; ids are prefixed with the
    directory name so the same scenario in two runs stays distinct. Runs
    scored without a judge are skipped for the judge comparison only.
    """
    judge: dict[str, bool] = {}
    lexical: dict[str, bool] = {}
    human: dict[str, bool] = {}
    notes: dict[str, str] = {}
    judge_models: set[str] = set()

    for run_dir in run_dirs:
        path = labels_path(run_dir)
        if not path.exists():
            continue
        suite = load_suite(run_dir / "results.json")
        if suite.judge_model:
            judge_models.add(suite.judge_model)
        outcomes = {trace_id(o): o for o in suite.outcomes}
        for label in load_labels(path):
            key = f"{run_dir.name}/{label.trace_id}"
            outcome = outcomes.get(label.trace_id)
            if outcome is None:
                continue
            human[key] = label.faithful
            notes[key] = label.note
            if outcome.faithfulness is not None:
                judge[key] = outcome.faithfulness
            if outcome.lexical is not None:
                lexical[key] = outcome.lexical

    disagreements = [
        Disagreement(
            trace_id=key,
            judge=judge.get(key),
            lexical=lexical.get(key),
            human=human[key],
            note=notes[key],
        )
        for key in sorted(human)
        if judge.get(key, human[key]) != human[key] or lexical.get(key, human[key]) != human[key]
    ]
    return CalibrationReport(
        judge_model=", ".join(sorted(judge_models)) or None,
        labelled=len(human),
        judge=agreement(judge, human),
        lexical=agreement(lexical, human),
        disagreements=disagreements,
    )
