"""Command-line entry point.

uv run python -m agent_eval_gate run    --model claude-opus-5 --k 5
uv run python -m agent_eval_gate report runs/<dir>/results.json
uv run python -m agent_eval_gate rejudge runs/<dir> --judge claude-sonnet-4-6 --out runs/<new>
uv run python -m agent_eval_gate rescore runs/<dir>
uv run python -m agent_eval_gate label  runs/<dir> --sample 50
uv run python -m agent_eval_gate calibrate runs/*
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from agent_eval_gate.gate import DEFAULT_TOLERANCE, evaluate
from agent_eval_gate.labelling import (
    calibrate,
    judge_flags,
    label_session,
    labels_path,
    load_items,
    select,
)
from agent_eval_gate.report import render
from agent_eval_gate.runner import (
    DEFAULT_CONCURRENCY,
    DEFAULT_K,
    load_suite,
    rejudge_suite,
    rescore_suite,
    run_suite,
)
from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scorers.calibration import load_labels
from agent_eval_gate.scorers.faithfulness import DEFAULT_JUDGE_VERSION, JUDGE_VERSIONS


def cmd_run(args: argparse.Namespace) -> int:
    load_dotenv()
    scenarios = load_scenarios(Path(args.scenarios) if args.scenarios else None)
    if args.only:
        wanted = set(args.only)
        scenarios = [s for s in scenarios if s.id in wanted]
    if not scenarios:
        print("no scenarios selected", file=sys.stderr)
        return 2

    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out) if args.out else Path("runs") / f"{stamp}-{args.model}"
    judge = None if args.no_judge else args.judge

    print(
        f"{len(scenarios)} scenarios × k={args.k} on {args.model}"
        f" (judge: {judge or 'off'}) → {out_dir}",
        file=sys.stderr,
    )

    def progress(outcome):
        mark = "." if outcome.passed else ("E" if outcome.error else "F")
        print(mark, end="", flush=True, file=sys.stderr)

    suite = asyncio.run(
        run_suite(
            scenarios,
            model=args.model,
            judge_model=judge,
            judge_version=args.judge_version,
            k=args.k,
            out_dir=out_dir,
            concurrency=args.concurrency,
            on_outcome=progress,
        )
    )
    print(file=sys.stderr)
    report = render(suite)
    (out_dir / "report.md").write_text(report + "\n")
    print(report)
    return 0


def cmd_rejudge(args: argparse.Namespace) -> int:
    load_dotenv()
    run_dir = Path(args.run_dir)
    out_dir = Path(args.out)
    print(
        f"re-judging {run_dir} with {args.judge} ({args.judge_version}) → {out_dir}",
        file=sys.stderr,
    )

    def progress(outcome):
        mark = "." if outcome.passed else ("E" if outcome.error else "F")
        print(mark, end="", flush=True, file=sys.stderr)

    suite = asyncio.run(
        rejudge_suite(
            run_dir,
            load_scenarios(),
            judge_model=args.judge,
            judge_version=args.judge_version,
            out_dir=out_dir,
            concurrency=args.concurrency,
            on_outcome=progress,
            retry_errors=args.retry_errors,
            only=set(args.only) if args.only else None,
        )
    )
    print(file=sys.stderr)
    report = render(suite)
    (out_dir / "report.md").write_text(report + "\n")
    print(report)
    return 0


def cmd_rescore(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    suite = rescore_suite(run_dir, load_scenarios(), out_dir=Path(args.out) if args.out else None)
    report = render(suite)
    ((Path(args.out) if args.out else run_dir) / "report.md").write_text(report + "\n")
    print(report)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    print(render(load_suite(Path(args.results))))
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    verdict = evaluate(
        load_suite(Path(args.results)),
        load_suite(Path(args.baseline)),
        tolerance=args.tolerance,
    )
    print(verdict.summary)
    return 0 if verdict.passed else 1


def cmd_label(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    suite = load_suite(run_dir / "results.json")
    items = load_items(run_dir, suite)
    path = labels_path(run_dir)
    already = {lab.trace_id for lab in load_labels(path)} if path.exists() else set()
    flags = judge_flags(run_dir)
    flagged = set().union(*flags.values()) if flags else set()
    queue = select(
        suite,
        items,
        sample=args.sample,
        seed=args.seed,
        include_flagged=not args.random_only,
        already=already,
        flagged=flagged,
    )
    if not queue:
        print(f"nothing left to label in {run_dir} ({len(already)} labelled)", file=sys.stderr)
        return 0
    forced = 0 if args.random_only else sum(1 for q in queue if q.trace_id in flagged)
    print(
        f"{len(queue)} traces to label from {run_dir} ({len(already)} already done): "
        f"{forced} flagged by at least one of {len(flags)} judge configurations, "
        f"{len(queue) - forced} at random, shuffled together.\n"
        "y = faithful, n = unfaithful, s = skip, q = quit. Labels save after each answer.",
        file=sys.stderr,
    )
    written = label_session(queue, path)
    print(f"\nwrote {written} labels to {path}", file=sys.stderr)
    return 0


def cmd_calibrate(args: argparse.Namespace) -> int:
    report = calibrate([Path(d) for d in args.run_dirs])
    if not report.labelled:
        print("no labels found; run `label` first", file=sys.stderr)
        return 2
    print(report.render())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent_eval_gate")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the suite against a model")
    run.add_argument("--model", default="claude-opus-5")
    run.add_argument("--judge", default="claude-sonnet-5", help="judge model; must differ")
    run.add_argument("--no-judge", action="store_true", help="skip the faithfulness layer")
    run.add_argument(
        "--judge-version",
        default=DEFAULT_JUDGE_VERSION,
        choices=sorted(JUDGE_VERSIONS),
        help="judge prompt version; v2 adds the tool manifest, v3 a record index",
    )
    run.add_argument("--k", type=int, default=DEFAULT_K)
    run.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    run.add_argument("--scenarios", help="directory of .yaml scenarios (default: examples)")
    run.add_argument("--only", nargs="*", help="scenario ids to run")
    run.add_argument("--out", help="output directory (default: runs/<stamp>-<model>)")
    run.set_defaults(func=cmd_run)

    rj = sub.add_parser("rejudge", help="re-score a saved run with another judge, no agent calls")
    rj.add_argument("run_dir", help="run directory with results.json and traces/")
    rj.add_argument("--judge", required=True, help="judge model; must differ from the agent")
    rj.add_argument("--judge-version", default="v2", choices=sorted(JUDGE_VERSIONS))
    rj.add_argument("--only", nargs="*", help="scenario ids to re-judge (default: all)")
    rj.add_argument("--out", required=True, help="output directory for the new results.json")
    rj.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    rj.add_argument(
        "--retry-errors",
        action="store_true",
        help="keep clean verdicts already in --out and re-score only runs with harness errors",
    )
    rj.set_defaults(func=cmd_rejudge)

    rs = sub.add_parser(
        "rescore", help="recompute the judge-free layers of a saved run; judge verdicts kept"
    )
    rs.add_argument("run_dir", help="run directory with results.json and traces/")
    rs.add_argument("--out", help="write results here instead of in place")
    rs.set_defaults(func=cmd_rescore)

    rep = sub.add_parser("report", help="re-render a saved results.json")
    rep.add_argument("results")
    rep.set_defaults(func=cmd_report)

    gate = sub.add_parser("gate", help="fail if results regress against a baseline")
    gate.add_argument("--results", required=True, help="candidate results.json")
    gate.add_argument("--baseline", required=True, help="accepted baseline results.json")
    gate.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    gate.set_defaults(func=cmd_gate)

    label = sub.add_parser("label", help="hand-label traces, blind to the judge")
    label.add_argument("run_dir", help="a run directory with results.json and traces/")
    label.add_argument("--sample", type=int, default=50, help="how many to label in total")
    label.add_argument("--seed", type=int, default=0)
    label.add_argument(
        "--random-only",
        action="store_true",
        help="plain random sample; do not force in judge-flagged runs",
    )
    label.set_defaults(func=cmd_label)

    cal = sub.add_parser("calibrate", help="judge and baseline agreement with hand labels")
    cal.add_argument(
        "run_dirs",
        nargs="+",
        help="run directories; a re-judged one finds labels beside the traces it was judged from",
    )
    cal.set_defaults(func=cmd_calibrate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
