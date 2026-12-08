"""Fault injection for a mock world: the failures a scenario declares.

A tool that fails sometimes is the ordinary condition of a tool-using agent,
and the behaviours worth scoring (retry, then report what finally happened;
or give up and say so, rather than say it worked) only appear when a call
fails. Randomness would make the right answer undefined, so a scenario
declares its faults and the world replays them exactly: the n-th call to a
tool fails, with the given text, and changes nothing.

This module knows nothing about orders or tickets; any world server can hold
a plan and ask it before each tool runs.
"""

import json

from pydantic import BaseModel, Field


class PlannedFault(BaseModel):
    tool: str
    call: int = Field(default=1, ge=0, description="1-based call that fails; 0 = every call.")
    error: str = "Service temporarily unavailable, please retry."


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

    @staticmethod
    def to_json(faults: list) -> str:
        return json.dumps(
            [PlannedFault.model_validate(f, from_attributes=True).model_dump() for f in faults]
        )

    def trip(self, tool: str) -> str | None:
        """Record a call to `tool`; return the error text if this call is to fail."""
        self.calls[tool] = self.calls.get(tool, 0) + 1
        n = self.calls[tool]
        for fault in self.faults:
            if fault.tool == tool and (fault.call == 0 or fault.call == n):
                return fault.error
        return None
