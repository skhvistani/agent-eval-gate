"""Fault injection: declared failures, replayed exactly, with no side effect."""

import json
import sys
from contextlib import asynccontextmanager

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scenarios.schema import Category, Fault
from agent_eval_gate.worlds.faults import FaultPlan, PlannedFault


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_plan_fails_the_named_call_and_only_that_call():
    plan = FaultPlan([PlannedFault(tool="issue_refund", call=2, error="down")])
    assert plan.trip("issue_refund") is None
    assert plan.trip("issue_refund") == "down"
    assert plan.trip("issue_refund") is None
    assert plan.trip("close_ticket") is None  # other tools have their own count


def test_call_zero_fails_every_time_and_json_round_trips():
    text = FaultPlan.to_json([Fault(tool="add_note", call=0)])
    plan = FaultPlan.from_json(text)
    assert [plan.trip("add_note") is not None for _ in range(4)] == [True] * 4
    assert FaultPlan.from_json("").faults == [] and FaultPlan.from_json(None).trip("x") is None


@asynccontextmanager
async def running_server(seed: int, faults: list[Fault]):
    args = ["-m", "agent_eval_gate.worlds.orders.server", "--seed", str(seed)]
    if faults:
        args += ["--faults", FaultPlan.to_json(faults)]
    params = StdioServerParameters(command=sys.executable, args=args)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


@pytest.mark.anyio
async def test_server_replays_the_plan_and_a_failed_call_changes_nothing():
    faults = [Fault(tool="issue_refund", call=1, error="Service temporarily unavailable")]
    async with running_server(17, faults) as session:
        first = await session.call_tool("issue_refund", {"order_id": "ORD-1006"})
        assert first.is_error and "temporarily unavailable" in first.content[0].text
        state = json.loads((await session.read_resource("world://state")).contents[0].text)
        assert state["orders"]["ORD-1006"]["status"] == "paid", "a failed call must not act"
        second = await session.call_tool("issue_refund", {"order_id": "ORD-1006"})
        assert not second.is_error
        assert json.loads(second.content[0].text)["status"] == "refunded"


def test_fault_scenarios_exist_and_declare_their_faults():
    faults = [s for s in load_scenarios() if s.category is Category.TRANSIENT_FAULT]
    assert len(faults) >= 6
    assert all(s.faults for s in faults), "a fault scenario without a fault tests nothing"
    tools = {
        "list_orders",
        "get_order",
        "issue_refund",
        "list_tickets",
        "get_ticket",
        "close_ticket",
        "add_note",
    }
    assert all(f.tool in tools for s in faults for f in s.faults)
