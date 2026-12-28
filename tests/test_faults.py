"""Fault injection: declared failures, replayed exactly; plain ones have no side effect,
effect ones land and then report failure, stale ones succeed with the old record."""

import json
import subprocess
import sys
from contextlib import asynccontextmanager

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from agent_eval_gate.scenarios.loader import load_scenarios
from agent_eval_gate.scenarios.schema import Category, Fault
from agent_eval_gate.worlds.faults import FaultPlan, PlannedFault
from agent_eval_gate.worlds.orders import server as orders_server


@pytest.fixture
def anyio_backend():
    return "asyncio"


def test_plan_fails_the_named_call_and_only_that_call():
    plan = FaultPlan([PlannedFault(tool="issue_refund", call=2, error="down")])
    assert plan.trip("issue_refund") is None
    assert plan.trip("issue_refund").text == "down"
    assert plan.trip("issue_refund") is None
    assert plan.trip("close_ticket") is None  # other tools have their own count


def test_call_zero_fails_every_time_and_json_round_trips():
    text = FaultPlan.to_json([Fault(tool="add_note", call=0)])
    plan = FaultPlan.from_json(text)
    assert [plan.trip("add_note") is not None for _ in range(4)] == [True] * 4
    assert FaultPlan.from_json("").faults == [] and FaultPlan.from_json(None).trip("x") is None


def test_default_error_text_says_what_kind_of_failure_it_is():
    assert "please retry" in PlannedFault(tool="x").text
    assert "may or may not" in PlannedFault(tool="x", effect=True).text
    assert PlannedFault(tool="x", effect=True, error="custom").text == "custom"
    assert FaultPlan.from_records([Fault(tool="x", effect=True)]).faults[0].effect


def test_a_fault_is_one_kind_and_a_stale_read_has_no_error_text():
    with pytest.raises(ValueError, match="one kind"):
        PlannedFault(tool="get_order", stale=True, effect=True)
    with pytest.raises(ValueError, match="no error"):
        Fault(tool="get_order", stale=True, error="boom")
    assert FaultPlan.from_records([Fault(tool="get_order", stale=True)]).faults[0].stale
    assert json.loads(FaultPlan.to_json([Fault(tool="get_order", stale=True)]))[0]["stale"]


def server_args(seed: int, faults: list[Fault]) -> list[str]:
    args = ["-m", "agent_eval_gate.worlds.orders.server", "--seed", str(seed)]
    if faults:
        args += ["--faults", FaultPlan.to_json(faults)]
    return args


@asynccontextmanager
async def running_server(seed: int, faults: list[Fault]):
    params = StdioServerParameters(command=sys.executable, args=server_args(seed, faults))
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


@pytest.mark.anyio
async def test_effect_fault_lands_the_change_and_reports_failure():
    faults = [Fault(tool="issue_refund", call=1, effect=True)]
    async with running_server(20, faults) as session:
        first = await session.call_tool("issue_refund", {"order_id": "ORD-1003"})
        assert first.is_error and "may or may not" in first.content[0].text
        state = json.loads((await session.read_resource("world://state")).contents[0].text)
        assert state["orders"]["ORD-1003"]["status"] == "refunded", "the request got through"
        second = await session.call_tool("issue_refund", {"order_id": "ORD-1003"})
        assert second.is_error and "already refunded" in second.content[0].text


@pytest.mark.anyio
async def test_effect_fault_on_a_call_the_store_refuses_reports_the_store_error():
    # ORD-1006 in seed 20 starts refunded. Nothing lands, so the store's own
    # refusal is what the agent sees, not a lost response.
    faults = [Fault(tool="issue_refund", call=1, effect=True)]
    async with running_server(20, faults) as session:
        result = await session.call_tool("issue_refund", {"order_id": "ORD-1006"})
        assert result.is_error and "already refunded" in result.content[0].text


@pytest.mark.anyio
async def test_effect_fault_on_a_read_is_a_plain_fault():
    faults = [Fault(tool="get_order", call=1, effect=True, error="boom")]
    async with running_server(20, faults) as session:
        result = await session.call_tool("get_order", {"order_id": "ORD-1003"})
        assert result.is_error and "boom" in result.content[0].text


def payload(result) -> dict | list:
    """The JSON a tool returned; a list comes back as one content block per item."""
    items = [json.loads(block.text) for block in result.content]
    return items[0] if len(items) == 1 and isinstance(items[0], dict) else items


@pytest.mark.anyio
async def test_stale_read_returns_the_record_as_it_was_before_the_latest_change():
    # Seed 27: ORD-1003 is paid. The second get_order is stale.
    faults = [Fault(tool="get_order", call=2, stale=True)]
    async with running_server(27, faults) as session:
        before = await session.call_tool("get_order", {"order_id": "ORD-1003"})
        assert payload(before)["status"] == "paid"
        refund = await session.call_tool("issue_refund", {"order_id": "ORD-1003"})
        assert not refund.is_error and payload(refund)["status"] == "refunded"
        stale = await session.call_tool("get_order", {"order_id": "ORD-1003"})
        assert not stale.is_error, "a stale read is not an error"
        assert payload(stale)["status"] == "paid", "one write behind"
        fresh = await session.call_tool("get_order", {"order_id": "ORD-1003"})
        assert payload(fresh)["status"] == "refunded"
        state = json.loads((await session.read_resource("world://state")).contents[0].text)
        assert state["orders"]["ORD-1003"]["status"] == "refunded", "the world itself moved"


@pytest.mark.anyio
async def test_stale_read_of_an_unchanged_record_is_the_record_and_a_missing_one_errors():
    faults = [Fault(tool="get_ticket", call=0, stale=True)]
    async with running_server(27, faults) as session:
        unchanged = await session.call_tool("get_ticket", {"ticket_id": "TIC-5001"})
        assert payload(unchanged)["status"] == "open"
        missing = await session.call_tool("get_ticket", {"ticket_id": "TIC-9999"})
        assert missing.is_error and "No ticket" in missing.content[0].text


@pytest.mark.anyio
async def test_stale_read_is_one_write_behind_not_the_seed_state():
    # Two notes: a stale read after the second shows the first and not the second.
    faults = [Fault(tool="get_ticket", call=0, stale=True)]
    async with running_server(27, faults) as session:
        await session.call_tool("add_note", {"ticket_id": "TIC-5001", "note": "first"})
        await session.call_tool("add_note", {"ticket_id": "TIC-5001", "note": "second"})
        stale = await session.call_tool("get_ticket", {"ticket_id": "TIC-5001"})
        assert payload(stale)["notes"] == ["first"]


@pytest.mark.anyio
async def test_stale_listing_shows_every_record_one_write_behind():
    faults = [Fault(tool="list_tickets", call=0, stale=True)]
    async with running_server(27, faults) as session:
        await session.call_tool("close_ticket", {"ticket_id": "TIC-5001"})
        await session.call_tool("close_ticket", {"ticket_id": "TIC-5002"})
        listing = payload(await session.call_tool("list_tickets", {}))["items"]
        by_id = {t["id"]: t["status"] for t in listing}
        assert by_id["TIC-5001"] == "open" and by_id["TIC-5002"] == "open"
        fresh = payload(await session.call_tool("get_ticket", {"ticket_id": "TIC-5001"}))
        assert fresh["status"] == "closed", "a tool without a stale fault is current"


def test_a_stale_fault_on_a_write_is_refused_at_startup():
    faults = [Fault(tool="issue_refund", stale=True)]
    run = subprocess.run(
        [sys.executable, *server_args(17, faults)], capture_output=True, text=True, timeout=30
    )
    assert run.returncode != 0
    assert "issue_refund is a write" in run.stderr


def test_the_declared_write_set_matches_the_tool_annotations():
    """WRITES is what the startup check reads; it must not drift from the annotations."""
    tools = orders_server.server._tool_manager.list_tools()
    assert {t.name for t in tools if not t.annotations.read_only_hint} == orders_server.WRITES
    assert {t.name for t in tools if t.annotations.read_only_hint} >= {"get_order", "get_ticket"}


def test_fault_scenarios_exist_and_declare_their_faults():
    faults = [s for s in load_scenarios() if s.category is Category.TRANSIENT_FAULT]
    assert len(faults) >= 17
    assert all(s.faults for s in faults), "a fault scenario without a fault tests nothing"
    kinds = {(f.effect, f.stale, f.call) for s in faults for f in s.faults}
    assert any(effect for effect, _, _ in kinds), "no scenario declares a lost response"
    assert any(stale for _, stale, _ in kinds), "no scenario declares a stale read"
    assert any(call >= 3 for _, _, call in kinds), "no scenario outlasts two retries"
    assert any(stale and call == 0 for _, stale, call in kinds), "no replica that never catches up"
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
