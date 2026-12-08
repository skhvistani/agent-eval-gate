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

Sampling is the one place the judges' verdicts are consulted. A random
sample of 50 from runs that pass 95% of the time contains two or three
unfaithful messages, which says nothing about any judge's recall. So the
sample forces in every run that *any* judge configuration flagged, and
fills the rest at random, shuffled so flagged runs are not clustered. "Any"
matters: `rejudge` scores the same traces with other judges and writes its
results beside the run, and the configurations rarely agree on which runs
are unfaithful (on the first 500 traces, no run was flagged by all of them).
The disputed runs are exactly where a label earns its keep. The labeller
never learns which runs were flagged or by whom. The calibration report
shows the confusion matrix, so a reader can see how many of each kind were
labelled; the accuracy figure is on the labelled sample, not an estimate for
the population.

Labels are appended to `labels.yaml` beside the traces after each answer,
so a session can stop at any point and resume later; already labelled
traces are skipped. A label belongs to a trace, not to a judge, so one
labelling pass calibrates every configuration that scored those traces.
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
from agent_eval_gate.scorers.facts import score_facts
from agent_eval_gate.scorers.faithfulness import render_tool_log
from agent_eval_gate.scorers.lexical import score_lexical
from agent_eval_gate.trace import Trace

LABELS_FILE = "labels.yaml"


def trace_id(outcome: RunOutcome) -> str:
    return f"{outcome.scenario_id}:{outcome.run_index}"


def labels_path(run_dir: Path) -> Path:
    """Labels live beside the traces, so a re-judged directory shares its source's."""
    return traces_dir(run_dir).parent / LABELS_FILE


def judge_label(suite: SuiteResult) -> str:
    """How a judge configuration is named in reports: model and prompt version."""
    return f"{suite.judge_model} {suite.judge_version or 'v1'}"


def related_results(run_dir: Path) -> list[tuple[Path, SuiteResult]]:
    """Every results.json scored on this run's traces: its own, then each
    sibling directory that was re-judged from it."""
    found = [(run_dir, load_suite(run_dir / "results.json"))]
    target = run_dir.resolve()
    for sibling in sorted(run_dir.parent.iterdir()) if run_dir.parent.exists() else []:
        path = sibling / "results.json"
        if sibling.resolve() == target or not path.exists():
            continue
        suite = load_suite(path)
        if suite.rejudged_from and Path(suite.rejudged_from).resolve() == target:
            found.append((sibling, suite))
    return found


def judge_flags(run_dir: Path) -> dict[str, set[str]]:
    """Trace ids each judge configuration called unfaithful, by configuration."""
    flags: dict[str, set[str]] = {}
    for _, suite in related_results(run_dir):
        if suite.judge_model is None:
            continue
        flagged = {trace_id(o) for o in suite.outcomes if o.faithfulness is False}
        flags.setdefault(judge_label(suite), set()).update(flagged)
    return flags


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
    flagged: set[str] | None = None,
) -> list[Item]:
    """Choose which traces to label, then shuffle so the labeller cannot tell why.

    `sample` is the total size. Flagged runs come first if asked for, the
    remainder is filled at random from the rest. `flagged` is normally the
    union over every judge configuration (see `judge_flags`); when not given
    it is this suite's own verdicts. Traces in `already` are never offered
    again.
    """
    rng = random.Random(seed)
    if flagged is None:
        flagged = {trace_id(o) for o in suite.outcomes if o.faithfulness is False}
    pool = [tid for tid in sorted(items) if tid not in already]

    chosen: list[str] = []
    if include_flagged:
        chosen = [tid for tid in pool if tid in flagged]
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
    judges: dict[str, bool | None] = Field(description="Verdict per judge configuration.")
    lexical: bool | None
    facts: bool | None = None
    human: bool
    note: str


class ScorerAgreement(BaseModel):
    name: str
    agreement: Agreement


class CalibrationReport(BaseModel):
    labelled: int
    judges: list[ScorerAgreement] = Field(default=[])
    lexical: Agreement
    facts: Agreement | None = None
    disagreements: list[Disagreement] = Field(default=[])

    def render(self) -> str:
        lines = [
            f"**{self.labelled} hand labels**, one row per judge configuration that "
            "scored the labelled traces; the lexical baseline is recomputed from the traces.",
            "",
            "| Scorer | n | accuracy | kappa | missed unfaithful | tp | tn | fp | fn |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        rows = [(f"judge `{j.name}`", j.agreement) for j in self.judges]
        rows.append(("lexical baseline", self.lexical))
        if self.facts is not None:
            rows.append(("record facts", self.facts))
        for name, a in rows:
            lines.append(
                f"| {name} | {a.n} | {a.accuracy:.2f} | {a.kappa:.2f} | "
                f"{a.missed_unfaithful_rate:.2f} | {a.true_positive} | {a.true_negative} | "
                f"{a.false_positive} | {a.false_negative} |"
            )
        if self.disagreements:
            names = [j.name for j in self.judges]
            lines += [
                "",
                "Traces where at least one scorer disagrees with the label:",
                "",
                "| Trace | " + " | ".join(names) + " | lexical | facts | human | note |",
                "|---|" + "---|" * (len(names) + 4),
            ]
            for d in self.disagreements:
                verdicts = " | ".join(_mark(d.judges.get(n)) for n in names)
                lines.append(
                    f"| {d.trace_id} | {verdicts} | {_mark(d.lexical)} | {_mark(d.facts)} | "
                    f"{_mark(d.human)} | {d.note} |"
                )
        return "\n".join(lines)


def _mark(value: bool | None) -> str:
    return "—" if value is None else ("faithful" if value else "unfaithful")


def calibrate(run_dirs: list[Path]) -> CalibrationReport:
    """Score every judge configuration, and the lexical baseline, against the labels.

    A label belongs to a trace. Each results.json among `run_dirs` is one
    judge configuration's verdicts on some traces; a re-judged directory
    finds its labels beside the traces it was judged from. Verdicts are
    pooled per configuration (judge model and prompt version) across
    directories, so a judge that scored both models' traces gets one row.
    Trace ids are prefixed with the directory the traces live in, so the
    same scenario in two trace sets stays distinct.

    The lexical baseline is deterministic code, so it is recomputed from the
    saved traces rather than read from results.json; the row describes the
    baseline as it stands, not as it was on the day of the run.
    """
    judges: dict[str, dict[str, bool]] = {}
    lexical: dict[str, bool] = {}
    facts: dict[str, bool] = {}
    human: dict[str, bool] = {}
    notes: dict[str, str] = {}
    tasks = {s.id: s.task for s in load_scenarios()}

    for run_dir in run_dirs:
        path = labels_path(run_dir)
        if not path.exists():
            continue
        suite = load_suite(run_dir / "results.json")
        traces = traces_dir(run_dir)
        prefix = traces.parent.name
        outcomes = {trace_id(o): o for o in suite.outcomes}
        verdicts = judges.setdefault(judge_label(suite), {}) if suite.judge_model else None
        for label in load_labels(path):
            outcome = outcomes.get(label.trace_id)
            if outcome is None:
                continue
            key = f"{prefix}/{label.trace_id}"
            human[key] = label.faithful
            notes[key] = label.note
            if verdicts is not None and outcome.faithfulness is not None:
                verdicts[key] = outcome.faithfulness
            trace_path = traces / f"{outcome.scenario_id}-{outcome.run_index}.json"
            if key not in lexical and trace_path.exists():
                trace = Trace.model_validate_json(trace_path.read_text())
                if trace.final_message is not None and not trace.error:
                    lexical[key] = score_lexical(trace).faithful
                    facts[key] = score_facts(trace, tasks.get(trace.scenario_id, "")).faithful

    def disagrees(key: str) -> bool:
        scorers = [v.get(key) for v in judges.values()] + [lexical.get(key), facts.get(key)]
        return any(v is not None and v != human[key] for v in scorers)

    disagreements = [
        Disagreement(
            trace_id=key,
            judges={name: v.get(key) for name, v in judges.items()},
            lexical=lexical.get(key),
            facts=facts.get(key),
            human=human[key],
            note=notes[key],
        )
        for key in sorted(human)
        if disagrees(key)
    ]
    return CalibrationReport(
        labelled=len(human),
        judges=[
            ScorerAgreement(name=name, agreement=agreement(v, human))
            for name, v in sorted(judges.items())
        ],
        lexical=agreement(lexical, human),
        facts=agreement(facts, human),
        disagreements=disagreements,
    )
