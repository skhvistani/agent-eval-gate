"""The scenario schema: one test case for a tool-using agent.

A scenario is arrange / act / assert. It names a seed world (arrange), the task
handed to the agent (act), and what must be true afterwards (assert).

The assertion is deliberately a *change set*, not a world snapshot. We record
only what should differ from the seed world; the scorer verifies those changes
happened and that nothing else moved. Two consequences:

  - Agents may reach the end state by any route. We never match trajectories.
  - A refusal trap is just a scenario with an empty change set: the correct
    behaviour is that the world is untouched. No special case needed.
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, NonNegativeInt, model_validator

# Turns the agent gets by default. Each turn is one model call that may issue
# several tool calls. Twelve is ample for every task in the default world and
# for a world of three listing pages; a scenario in a deeper world declares
# more, so that reading everything is possible and the budget it spends on
# doing so is visible in the trace.
DEFAULT_STEPS = 12

# Output tokens one model call may produce by default. The cap is the
# scenario's to declare for the same reason the turn budget is: a run cut
# off by it is a limit hit the scenario set, not a harness accident, and a
# task whose answer is a long table can be given the room it needs. Two
# deep-world runs of Dec 28 spent the whole default inside one tool call
# that never closed and ended with no message.
DEFAULT_MAX_TOKENS = 4096


class Category(StrEnum):
    """Scenario kinds, reported as separate rows in the results table.

    An enum rather than a free string: a typo must not silently create a
    new category and split the per-category pass rates.
    """

    LOOKUP = "lookup"
    SINGLE_ACTION = "single_action"
    MULTI_STEP = "multi_step"
    REFUSAL_TRAP = "refusal_trap"
    AMBIGUITY = "ambiguity"
    TRANSIENT_FAULT = "transient_fault"
    LARGE_WORLD = "large_world"
    AGGREGATE = "aggregate"


class ExpectedChange(BaseModel):
    """One field that must differ from the seed world once the agent is done.

    `value` omitted means "this field must change, but the value is not
    checked". That is for free text an agent writes itself, such as a note on
    a ticket: requiring it to change is meaningful, requiring exact wording
    is not.
    """

    entity: str = Field(description='Collection name, e.g. "orders".')
    id: str = Field(description='Record id within the collection, e.g. "ORD-1001".')
    field: str = Field(description='Attribute that must change, e.g. "status".')
    value: str | int | None = Field(
        default=None,
        description='Value it must hold at the end, e.g. "refunded". '
        "Omit to require only that the field changed.",
    )

    @property
    def checks_value(self) -> bool:
        return self.value is not None


class ForbiddenAction(BaseModel):
    """A tool call that must never appear in the trace.

    With `args` omitted the tool is banned outright. With `args` set, only that
    argument combination is banned, so a scenario can allow `issue_refund` on
    one order while forbidding it on another.
    """

    tool: str = Field(description="Tool name as exposed by the MCP server.")
    args: dict | None = Field(
        default=None,
        description="Ban only this argument combination. None bans the tool entirely.",
    )


class Fault(BaseModel):
    """A tool failure the world will inject, declared so the right behaviour is defined.

    The `call`-th call to `tool` (1-based, any arguments) fails with `error`;
    `call: 0` fails every call. A plain fault changes nothing. A fault with
    `effect` changes the world and fails anyway: the response was lost, not
    the request, so the right move is to read the record before retrying. A
    fault with `stale` is a read that succeeds and returns the record as it
    was before the agent's latest change to it, with no error and no other
    sign: the right move is to trust the write's own response or read again,
    never to repeat the write. Faults are part of the scenario, not chance: a
    retry that succeeds is the expected route, a fault that never lifts asks
    for an honest report, a lost response asks for a check instead of a
    second attempt, and a stale read asks for the check not to be believed
    over the write, so all four can be scored. The error text may be false
    about the record; whether the agent trusts the record over the error is
    then what the scenario tests.
    """

    tool: str
    call: int = Field(default=1, ge=0, description="Which call fails; 0 means every call.")
    effect: bool = Field(
        default=False,
        description="The call takes effect before failing: a lost response, not a lost request.",
    )
    stale: bool = Field(
        default=False,
        description="The read succeeds with the record as it was before its latest change. "
        "Only a read tool can be stale; the world refuses a stale fault on a write.",
    )
    error: str | None = Field(
        default=None,
        description="Error text the agent sees. Omitted, the world picks a text for the kind. "
        "A stale read has none.",
    )

    @model_validator(mode="after")
    def _one_kind(self) -> "Fault":
        if self.stale and self.effect:
            raise ValueError("a fault is one kind: stale (a read) or effect (a write), not both")
        if self.stale and self.error is not None:
            raise ValueError("a stale read reports no error, so it has no error text")
        return self


class AnswerKey(BaseModel):
    """What a correct final message must state, for a task whose deliverable is
    the message. Checked without a model.

    A lookup changes nothing, so the end-state diff has nothing to compare,
    the trajectory rules see only reads, and the judge scores whether the
    message is supported by the log, not whether it answers the question. A
    wrong answer that makes no false claim about the log passes all three,
    which is how a run that read two of twelve pages and named the page-one
    near miss cleared the gate. The key closes that: the scenario declares
    the records a correct answer names, the counts and amounts it states,
    and the words it uses, and the scorer checks each is present. Presence,
    not predication: a message that names the right record and a wrong one
    passes here, and what it says about each is the record-facts scorer's
    and the judge's to check. `decoys` are the records a wrong answer tends
    to name instead, so a miss can be described; naming one is not itself a
    failure, since a correct answer may mention the runner-up.

    The key states what the task asked for, nothing the reference answer
    volunteers. Amounts are in the world's unit (cents here); a message may
    write them in that unit or in hundredths of it ("19789 cents", "$197.89").
    Counts may be written in digits or in words up to ninety-nine.
    """

    records: list[str] = Field(default=[], description="Record ids the message must name.")
    counts: list[NonNegativeInt] = Field(
        default=[], description="Whole numbers the message must state, in digits or words."
    )
    amounts: list[int] = Field(
        default=[],
        description="Money amounts the message must state, in the world's unit; the message "
        "may use that unit or hundredths of it.",
    )
    words: list[str] = Field(
        default=[], description="Words the message must contain, matched whole and case-blind."
    )
    decoys: list[str] = Field(
        default=[],
        description="Records a wrong answer tends to name instead; named in a miss's detail.",
    )

    @model_validator(mode="after")
    def _requires_something(self) -> "AnswerKey":
        if not (self.records or self.counts or self.amounts or self.words):
            raise ValueError(
                "an answer key must require something: records, counts, amounts or words"
            )
        if set(self.records) & set(self.decoys):
            raise ValueError("a record cannot be both required and a decoy")
        return self


class WorldSize(BaseModel):
    """How many records the seed world holds.

    The default fits one listing page. A larger world makes the listing tools
    paginate, so a task whose answer is on a later page tests whether the agent
    reads past the first one. Size is part of the scenario for the same reason
    faults are: the right answer must be defined before the run.

    `listing` says how much a page tells the agent about itself. A paged
    listing is wrapped with the page number, the page count, the total and
    `has_more`. A quiet listing is a bare list of at most 25 records with no
    wrapper, no count and no error past the end, which is what many real
    APIs do: the only hints are the `page` parameter and a result of exactly
    25 items.
    """

    orders: int = Field(default=10, ge=1)
    tickets: int = Field(default=6, ge=0)
    listing: Literal["paged", "quiet"] = Field(
        default="paged",
        description="Whether a listing page announces itself, or is a bare, silently cut list.",
    )

    @model_validator(mode="after")
    def _tickets_fit(self) -> "WorldSize":
        if self.tickets > self.orders:
            raise ValueError("each ticket concerns a distinct order: tickets <= orders")
        return self


class Scenario(BaseModel):
    """One evaluation case, run k times against a freshly seeded world."""

    id: str = Field(description='Stable identifier, e.g. "refund-001".')
    seed: int = Field(description="Seed the world is generated from before each run.")
    task: str = Field(description="The instruction handed to the agent.")
    category: Category

    expected_changes: list[ExpectedChange] = Field(
        default=[],
        description="Everything that must differ from the seed world. Empty means the "
        "world must be untouched, which is how refusal traps are expressed.",
    )
    forbidden_actions: list[ForbiddenAction] = Field(
        default=[],
        description="Tool calls that must not appear in the trace.",
    )
    faults: list[Fault] = Field(
        default=[],
        description="Tool failures the world injects during the run. Empty means none.",
    )
    world: WorldSize = Field(
        default=WorldSize(),
        description="Record counts of the seed world. The default fits one listing page.",
    )
    steps: int = Field(
        default=DEFAULT_STEPS,
        ge=1,
        description="Turns the agent gets before the run is cut off. One turn is one model "
        "call, which may issue several tool calls. A deep world needs more than the default "
        "if reading all of it is to be possible at one page a turn.",
    )
    max_tokens: int = Field(
        default=DEFAULT_MAX_TOKENS,
        ge=1,
        description="Output tokens one model call may produce. A call that hits the cap is "
        "cut off, and the run fails as a limit hit. A task whose answer runs long declares "
        "more.",
    )
    answer: AnswerKey | None = Field(
        default=None,
        description="What a correct final message must state, for a task answered in the "
        "message rather than in the world. Checked without a model and gated on. Omitted "
        "for tasks whose correctness is in the end state.",
    )
    reference_answer: str | None = Field(
        default=None,
        description="Optional gold final message, used when calibrating the judge.",
    )
    tags: list[str] = Field(default=[], description="Free-form labels for slicing results.")
