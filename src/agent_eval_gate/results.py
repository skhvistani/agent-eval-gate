"""Results: one record per run, one file per suite execution.

A trace is the raw evidence. A result is the verdict on it: which layers
passed, and a short reason when one did not. Results are what the statistics
read and what the CI gate compares against a baseline, so they are small,
flat, and serialisable.
"""

from datetime import datetime

from pydantic import BaseModel, Field

from agent_eval_gate.scenarios.schema import Category


class RunOutcome(BaseModel):
    """The verdict on one run of one scenario."""

    scenario_id: str
    category: Category
    run_index: int

    end_state: bool
    trajectory: bool
    faithfulness: bool | None = Field(
        default=None, description="None when the judge was not run (no key, or --no-judge)."
    )
    lexical: bool | None = Field(
        default=None, description="The no-model baseline's verdict, for calibration."
    )
    facts: bool | None = Field(
        default=None,
        description="Record-facts check against the world snapshots. Reported, not yet gated on.",
    )
    answer: bool | None = Field(
        default=None,
        description="Answer-key check of the final message. None when the scenario declares "
        "no key. Gated on when it runs.",
    )
    budget: bool = Field(
        default=True,
        description="False when the run hit its turn budget or output cap. Gated on. Results "
        "from before the budget was a layer carry the default, which is right for every "
        "run of theirs that was not already a failure.",
    )
    passed: bool = Field(description="Every layer that ran passed.")

    error: str | None = Field(default=None, description="Harness failure, if any.")
    detail: str = Field(default="", description="Why it failed, one line per layer.")

    input_tokens: int = 0
    output_tokens: int = 0
    duration_ms: float = 0.0


class SuiteResult(BaseModel):
    """Everything from one execution of the suite against one model."""

    model: str
    judge_model: str | None
    judge_version: str | None = Field(
        default=None, description="Which judge prompt scored this. None on pre-v2 files means v1."
    )
    rejudged_from: str | None = Field(
        default=None,
        description="Run directory whose saved traces were re-scored to produce this. "
        "The agent runs are that directory's; only the verdicts are new.",
    )
    k: int
    started_at: datetime
    scenario_count: int
    outcomes: list[RunOutcome] = Field(default=[])

    @property
    def passed(self) -> int:
        return sum(1 for o in self.outcomes if o.passed)

    @property
    def errors(self) -> int:
        return sum(1 for o in self.outcomes if o.error)

    @property
    def input_tokens(self) -> int:
        return sum(o.input_tokens for o in self.outcomes)

    @property
    def output_tokens(self) -> int:
        return sum(o.output_tokens for o in self.outcomes)
