"""The trace: the complete record of one agent run.

This is the raw evidence every scorer reads, so it is defined once here and
is the only thing a scorer is allowed to look at:

  - end-state diff     reads `final_state`
  - record facts       reads `initial_state` and `final_state`
  - trajectory rules   read `tool_calls` (names, arguments, duplicates)
  - answer key         reads `final_message` against the scenario's key
  - budget check       reads `hit_step_limit` and the steps' `stop_reason`
  - faithfulness judge reads `final_message` against `tool_calls`

Keeping it a pydantic model rather than loose dicts means a trace can be
written to disk, reloaded weeks later, and still be the same shape the
scorers expect.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    """One tool invocation: what the model asked for and what came back."""

    id: str = Field(description="The tool_use block id, used to match the result.")
    name: str
    arguments: dict[str, Any]
    result: str = Field(description="Raw text returned to the model.")
    is_error: bool = Field(
        default=False,
        description="True when the tool refused or failed. The model still sees the text.",
    )
    latency_ms: float


class Step(BaseModel):
    """One turn of the loop: a single model call plus the tools it requested."""

    index: int
    text: str = Field(default="", description="Assistant prose emitted in this turn.")
    tool_calls: list[ToolCall] = Field(default=[])
    faults: list[dict[str, Any]] = Field(
        default=[],
        description="Tool failures the scenario had the world inject, as declared.",
    )
    stop_reason: str | None = None
    cut_off: str | None = Field(
        default=None,
        description="What the output cap interrupted, when `stop_reason` is max_tokens: "
        "'text', or 'tool call <name>' for a call whose input never closed. The API "
        "returns such a call with an empty input; the loop never runs it, so without "
        "this the step would show nothing at all.",
    )
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0


class Trace(BaseModel):
    """Everything that happened in one run of one scenario."""

    scenario_id: str
    seed: int
    model: str
    run_index: int = Field(default=0, description="Which of the k runs this is.")
    started_at: datetime

    steps: list[Step] = Field(default=[])
    final_message: str = Field(
        default="",
        description="The agent's closing claim. The faithfulness judge scores this.",
    )
    available_tools: list[str] = Field(
        default=[],
        description="Every tool the server offered, called or not. A false claim about an "
        "action usually names a tool that was never called, so scorers need the full "
        "manifest, not just the log.",
    )
    read_only_tools: list[str] = Field(
        default=[],
        description="Tools the server declared read-only (MCP readOnlyHint). Recorded "
        "so the trajectory scorer can tell a lookup from a side effect without "
        "hardcoding tool names for a particular world.",
    )
    tool_manifest: list[dict[str, Any]] = Field(
        default=[],
        description="Each tool's name, description and input schema as the agent saw "
        "them. What the agent could know about a field's meaning (its unit, its "
        "format) is in here and nowhere in the log, so a judge that sees only the "
        "log cannot tell an inference the agent was entitled to from one it invented.",
    )
    initial_state: dict[str, Any] = Field(
        default={},
        description="World state before the agent ran. Recorded so the end-state "
        "scorer can diff without knowing anything about which world this is.",
    )
    final_state: dict[str, Any] = Field(
        default={},
        description="World state after the run, read from the server's state resource.",
    )

    faults: list[dict[str, Any]] = Field(
        default=[],
        description="Tool failures the scenario had the world inject, as declared.",
    )
    world: dict[str, Any] = Field(
        default={"orders": 10, "tickets": 6, "listing": "paged"},
        description="Record counts and listing mode of the seed world, as declared. Traces "
        "from before worlds had a size were all at the default.",
    )
    stop_reason: str | None = None
    step_budget: int = Field(
        default=12,
        description="Turns the run was allowed, as the scenario declared. Traces from before "
        "scenarios had a budget all ran at the default.",
    )
    hit_step_limit: bool = Field(
        default=False,
        description="True when the loop was cut off, which is a failed run, not a pass.",
    )
    token_budget: int = Field(
        default=4096,
        description="Output tokens one call was allowed, as the scenario declared. Traces "
        "from before scenarios had a cap all ran at the default.",
    )
    error: str | None = Field(
        default=None,
        description="Harness failure (network, crash). Distinct from an agent failure.",
    )
    duration_ms: float = 0.0

    @property
    def tool_calls(self) -> list[ToolCall]:
        """Every tool call across all steps, in order."""
        return [call for step in self.steps for call in step.tool_calls]

    @property
    def input_tokens(self) -> int:
        return sum(step.input_tokens for step in self.steps)

    @property
    def output_tokens(self) -> int:
        return sum(step.output_tokens for step in self.steps)

    @property
    def hit_token_limit(self) -> bool:
        """True when a call was cut off by the output cap.

        Derived from the steps rather than stored, so a trace saved before
        the cap was a declared budget reads the same way as a new one.
        """
        return any(step.stop_reason == "max_tokens" for step in self.steps)
