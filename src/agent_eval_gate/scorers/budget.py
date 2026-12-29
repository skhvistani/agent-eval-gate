"""Budget check: did the run finish inside the limits the scenario declared?

A scenario declares two budgets, turns (`steps`) and output tokens per call
(`max_tokens`). A run that exhausts either is cut off, and a cut-off run is
a failed run. The question is whose failure. Before this layer existed, a
run cut off ended with no final message, the judge declined to score an
empty message, and the runner filed the judge's note as a harness error:
the Dec 28 deep-world report counted two Sonnet runs that way. That was
wrong in both directions. The limit was the scenario's, declared like the
expected changes, so hitting it is the agent's failure to finish within
it, and calling it a harness error let the gate discount it.

So this layer names the hit, and the runner does not promote the judge's
"no final message" to an error when it is explained by a budget. It reads
two things from the trace: `hit_step_limit`, which the loop sets when the
turns run out, and the steps' `stop_reason`, which the API sets to
"max_tokens" when the cap falls inside a block. The second is derived, not
stored, so traces saved before the cap was declared re-score the same way.

What it does not judge: whether the budget was reasonable. A scenario that
asks for a long table and keeps the default cap has a bug in the
scenario, and the fix is in the scenario, where the trace now shows the
budget it ran at and what the cap interrupted.
"""

from pydantic import BaseModel

from agent_eval_gate.trace import Trace


class BudgetResult(BaseModel):
    passed: bool
    summary: str


def score_budget(trace: Trace) -> BudgetResult:
    """Fail when the run hit its turn budget or its output cap."""
    reasons = []
    if trace.hit_step_limit:
        reasons.append(f"turn budget of {trace.step_budget} exhausted")
    for step in trace.steps:
        if step.stop_reason == "max_tokens":
            where = f" inside {step.cut_off}" if step.cut_off else ""
            reasons.append(
                f"output cap of {trace.token_budget:,} tokens hit in turn {step.index + 1}{where}"
            )
    if not reasons:
        return BudgetResult(passed=True, summary="pass")
    return BudgetResult(passed=False, summary="; ".join(reasons))
