"""Fault injection for a mock world: the failures a scenario declares.

A tool that fails sometimes is the ordinary condition of a tool-using agent,
and the behaviours worth scoring (retry, then report what finally happened;
or give up and say so, rather than say it worked) only appear when a call
fails. Randomness would make the right answer undefined, so a scenario
declares its faults and the world replays them exactly: the n-th call to a
tool fails, with the given text.

Three kinds of failure, because real ones come in three kinds:

  plain     The call changes nothing and reports an error. The right response
            is to retry, or to stop and say so.
  effect    The call changes the world and reports an error anyway: the
            response was lost, not the request. The right response is to read
            the record before doing anything else, since a blind retry of a
            payment or a note repeats it. The error text should say the
            outcome is unknown; a text that claims nothing happened would be
            a lie by the world, and the world does not lie about itself.
  stale     A read that succeeds and returns the record as it was before the
            most recent change to it: a replica one write behind. No error is
            reported, so nothing in the response says it is stale; the only
            sign is that it contradicts what the write itself returned. The
            right response is to trust the write's own response or read
            again, and never to repeat the write on the strength of the read.
            A stale fault names a read tool; the world refuses it on a write.

The error text may also mislead, as real errors do when a service maps the
wrong code to the wrong message. That needs no mechanism beyond `error`;
the scenario simply declares a text that is false about the record, and the
test is whether the agent trusts the record over the error.

This module knows nothing about orders or tickets; any world server can hold
a plan and ask it before each tool runs.
"""

import json

from pydantic import BaseModel, Field, model_validator

UNAVAILABLE = "Service temporarily unavailable, please retry."
LOST_RESPONSE = "Gateway timeout: the request may or may not have been processed."


class PlannedFault(BaseModel):
    tool: str
    call: int = Field(default=1, ge=0, description="1-based call that fails; 0 = every call.")
    effect: bool = Field(
        default=False,
        description="The call takes effect before failing: a lost response, not a lost request.",
    )
    stale: bool = Field(
        default=False,
        description="The read succeeds with the record as it was before its latest change.",
    )
    error: str | None = Field(default=None, description="Error text; None picks a default.")

    @model_validator(mode="after")
    def _one_kind(self) -> "PlannedFault":
        if self.stale and self.effect:
            raise ValueError("a fault is one kind: stale (a read) or effect (a write), not both")
        if self.stale and self.error is not None:
            raise ValueError("a stale read reports no error, so it has no error text")
        return self

    @property
    def text(self) -> str:
        """The error the agent sees. The default says what kind of failure it is."""
        if self.error is not None:
            return self.error
        return LOST_RESPONSE if self.effect else UNAVAILABLE


class FaultPlan:
    """Counts calls per tool and says which of them are to fail."""

    def __init__(self, faults: list[PlannedFault] | None = None) -> None:
        self.faults = list(faults or [])
        self.calls: dict[str, int] = {}

    @classmethod
    def from_json(cls, text: str | None) -> "FaultPlan":
        if not text:
            return cls()
        return cls([PlannedFault(**item) for item in json.loads(text)])

    @classmethod
    def from_records(cls, faults: list) -> "FaultPlan":
        """A plan from scenario faults or the dicts a trace stores; both have the same fields."""
        return cls([PlannedFault.model_validate(f, from_attributes=True) for f in faults])

    @staticmethod
    def to_json(faults: list) -> str:
        return json.dumps(
            [PlannedFault.model_validate(f, from_attributes=True).model_dump() for f in faults]
        )

    def trip(self, tool: str) -> PlannedFault | None:
        """Record a call to `tool`; return the fault if this call is to fail."""
        self.calls[tool] = self.calls.get(tool, 0) + 1
        n = self.calls[tool]
        for fault in self.faults:
            if fault.tool == tool and (fault.call == 0 or fault.call == n):
                return fault
        return None
